"""NYISO parsers: schemas, units and the sign convention, checked on real sample days."""
import numpy as np
import pandas as pd
import pytest

from ppf import config
from ppf.ingest import nyiso

PRICE_COLS = ["ts_utc", "zone", "ptid", "lbmp", "losses", "congestion", "interval_min", "off_grid"]


@pytest.mark.parametrize("fixture,kind,minutes", [
    ("20221101realtime_zone.csv", "rt5m", 5),
    ("20221101damlbmp_zone.csv", "da", 60),
    ("20221101rtlbmp_zone.csv", "rth", 60),
])
def test_price_schema(fixtures_dir, fixture, kind, minutes):
    df = nyiso.parse_prices(pd.read_csv(fixtures_dir / fixture), kind)
    assert list(df.columns) == PRICE_COLS
    assert str(df["ts_utc"].dtype) == "datetime64[ns, UTC]"
    for col in ("lbmp", "losses", "congestion"):
        assert df[col].dtype == np.float64
    assert set(df.loc[~df["off_grid"], "interval_min"]) == {minutes}


def test_price_files_hold_eleven_load_zones_and_four_proxy_buses(rt_normal_raw):
    df = nyiso.parse_prices(rt_normal_raw, "rt5m")
    names = set(df["zone"])
    assert set(config.NYISO_ZONES) <= names
    assert names - set(config.NYISO_ZONES) == set(config.NYISO_PROXIES)
    assert len(config.NYISO_ZONES) == 11


def test_congestion_is_stored_with_the_sign_flipped_so_positive_adds_to_price(rt_normal_raw):
    df = nyiso.parse_prices(rt_normal_raw, "rt5m")
    published = rt_normal_raw["Marginal Cost Congestion ($/MWHr)"].to_numpy()
    assert np.allclose(df["congestion"].to_numpy(), -published)


@pytest.mark.parametrize("fixture,kind", [
    ("20221101realtime_zone.csv", "rt5m"),
    ("20221106realtime_zone.csv", "rt5m"),
    ("20220313realtime_zone.csv", "rt5m"),
    ("20221106damlbmp_zone.csv", "da"),
    ("20221106rtlbmp_zone.csv", "rth"),
])
def test_price_equals_energy_plus_losses_plus_congestion_within_rounding(fixtures_dir, fixture, kind):
    df = nyiso.parse_prices(pd.read_csv(fixtures_dir / fixture), kind)
    df = nyiso.add_energy(df)
    rebuilt = df["energy"] + df["losses"] + df["congestion"]
    # Three published numbers each rounded to a cent, plus the median across zones.
    assert (rebuilt - df["lbmp"]).abs().max() <= 0.03


def test_the_opposite_sign_convention_does_not_reconstruct_the_price(rt_normal_raw):
    df = nyiso.parse_prices(rt_normal_raw, "rt5m")
    wrong = df.assign(congestion=-df["congestion"])
    wrong = nyiso.add_energy(wrong)
    rebuilt = wrong["energy"] + wrong["losses"] + wrong["congestion"]
    assert (rebuilt - wrong["lbmp"]).abs().max() > 1.0


def test_implied_energy_is_the_same_in_every_zone(rt_fallback_raw):
    df = nyiso.parse_prices(rt_fallback_raw, "rt5m")
    implied = df["lbmp"] - df["losses"] - df["congestion"]
    spread = implied.groupby(df["ts_utc"]).agg(lambda s: s.max() - s.min())
    assert spread.max() <= 0.03


def test_load_schema_and_units(fixtures_dir):
    df = nyiso.parse_load(pd.read_csv(fixtures_dir / "20221101palIntegrated.csv"))
    assert list(df.columns) == ["ts_utc", "zone", "load_mw"]
    assert set(df["zone"]) == set(config.NYISO_ZONES)
    assert (df["load_mw"] > 0).all()
    # New York City's hourly load is thousands of MW, not kW or GW.
    assert 2000 < df.loc[df["zone"] == "N.Y.C.", "load_mw"].mean() < 12000


def test_load_forecast_is_long_with_vintage_and_six_days(fixtures_dir):
    raw = pd.read_csv(fixtures_dir / "20221101isolf.csv")
    df = nyiso.parse_load_forecast(raw, file_date=pd.Timestamp("2022-11-01").date())
    assert list(df.columns) == ["file_date", "ts_utc", "zone", "forecast_mw"]
    assert set(df["zone"]) == set(config.NYISO_ZONES) | {"NYISO"}
    assert df["ts_utc"].nunique() == 145  # six days, one of them 25 hours long
    assert (df["forecast_mw"] > 0).all()


def test_load_forecast_keeps_both_one_am_hours_on_the_fallback_day(fixtures_dir):
    raw = pd.read_csv(fixtures_dir / "20221106isolf.csv")
    df = nyiso.parse_load_forecast(raw, file_date=pd.Timestamp("2022-11-06").date())
    first_day = df[(df["zone"] == "NYISO") & (df["ts_utc"] < pd.Timestamp("2022-11-07 05:00", tz="UTC"))]
    assert len(first_day) == 25
    assert first_day["ts_utc"].is_unique


def test_zone_forecasts_sum_to_the_statewide_forecast(fixtures_dir):
    raw = pd.read_csv(fixtures_dir / "20221101isolf.csv")
    df = nyiso.parse_load_forecast(raw, file_date=pd.Timestamp("2022-11-01").date())
    zones = df[df["zone"] != "NYISO"].groupby("ts_utc")["forecast_mw"].sum()
    total = df[df["zone"] == "NYISO"].set_index("ts_utc")["forecast_mw"]
    assert (zones - total).abs().max() <= 11  # each zone is rounded to a whole MW


def test_fuel_mix_schema_and_categories(fixtures_dir):
    df = nyiso.parse_fuel_mix(pd.read_csv(fixtures_dir / "20221106rtfuelmix.csv"))
    assert list(df.columns) == ["ts_utc", "fuel", "gen_mw", "off_grid"]
    assert set(df["fuel"]) == set(config.NYISO_FUELS)
    on_grid = df[~df["off_grid"]]
    assert on_grid.groupby("fuel")["ts_utc"].nunique().eq(300).all()


def test_five_minute_mean_matches_the_published_hourly_price_on_a_quiet_hour(fixtures_dir):
    rt = nyiso.parse_prices(pd.read_csv(fixtures_dir / "20221101realtime_zone.csv"), "rt5m")
    hourly = nyiso.parse_prices(pd.read_csv(fixtures_dir / "20221101rtlbmp_zone.csv"), "rth")
    rt = rt[(rt["zone"] == "N.Y.C.") & ~rt["off_grid"]]
    mine = rt.groupby(rt["ts_utc"].dt.floor("h"))["lbmp"].mean()
    theirs = hourly[hourly["zone"] == "N.Y.C."].set_index("ts_utc")["lbmp"]
    first_hour = pd.Timestamp("2022-11-01 04:00", tz="UTC")
    assert abs(mine[first_hour] - theirs[first_hour]) < 0.02


def test_month_urls_follow_the_public_file_layout():
    assert nyiso.month_url("rt5m", 2021, 1) == "https://mis.nyiso.com/public/csv/realtime/20210101realtime_zone_csv.zip"
    assert nyiso.month_url("da", 2025, 12) == "https://mis.nyiso.com/public/csv/damlbmp/20251201damlbmp_zone_csv.zip"
    assert nyiso.month_url("loadfc", 2022, 11) == "https://mis.nyiso.com/public/csv/isolf/20221101isolf_csv.zip"
