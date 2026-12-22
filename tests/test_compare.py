"""Seven-market comparison (Q6): hourly prices from intervals, the measures, the window, the tests."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ppf import clean, compare, config, markets, store
from ppf.ingest import eia
from ppf.panel import QualityLog
from ppf.results import Results

FIX = Path(__file__).parent / "fixtures" / "eia"


def intervals(start: str, prices: list[float], minutes: int = 5, zone: str = "A") -> pd.DataFrame:
    ts = pd.date_range(start, periods=len(prices), freq=f"{minutes}min", tz="UTC")
    return pd.DataFrame({"ts_utc": ts, "zone": zone, "lbmp": prices})


def hourly(zone: str, rt: list[float], da: list[float] | None = None, start: str = "2021-01-01 05:00",
           tz: str = "America/Chicago") -> pd.DataFrame:
    ts = pd.date_range(start, periods=len(rt), freq="h", tz="UTC")
    df = pd.DataFrame({"zone": zone, "ts_utc": ts, "rt": rt, "da": da if da is not None else rt})
    return pd.concat([df, clean.local_parts(df["ts_utc"], tz)], axis=1)


# ---------------------------------------------------------------------------------------------
# Hourly real-time price from settlement intervals
# ---------------------------------------------------------------------------------------------

def test_hourly_price_is_the_plain_mean_of_the_intervals():
    df = intervals("2022-01-01 00:00", [10.0] * 6 + [40.0] * 6)
    out, dropped = compare.hourly_from_intervals(df, 5)
    assert dropped == 0
    assert out["rt"].tolist() == [25.0]
    assert out["ts_utc"].tolist() == [pd.Timestamp("2022-01-01 00:00", tz="UTC")]


def test_hour_with_fewer_than_half_its_intervals_is_dropped_and_counted():
    full = intervals("2022-01-01 00:00", [10.0] * 12)
    half = intervals("2022-01-01 01:00", [20.0] * 6)
    thin = intervals("2022-01-01 02:00", [30.0] * 5)
    out, dropped = compare.hourly_from_intervals(pd.concat([full, half, thin]), 5)
    assert out["rt"].tolist() == [10.0, 20.0]
    assert dropped == 1


def test_fifteen_minute_prices_need_two_of_four():
    df = pd.concat([intervals("2022-01-01 00:00", [8.0, 12.0], 15), intervals("2022-01-01 01:00", [9.0], 15)])
    out, dropped = compare.hourly_from_intervals(df, 15)
    assert out["rt"].tolist() == [10.0] and dropped == 1


# ---------------------------------------------------------------------------------------------
# Measures
# ---------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def planted():
    """60 days of hourly prices at $30 with ten $400 hours on the last day, day-ahead $2 above."""
    n = 60 * 24
    rt = np.full(n, 30.0)
    rt[-10:] = 400.0
    return compare.flag(hourly("A", rt.tolist(), (np.full(n, 32.0)).tolist()))


def test_spike_rate_counts_planted_hours_per_thousand_hours_with_a_baseline(planted):
    m = compare.location_measures(planted, [])
    row = m.iloc[0]
    assert row["spike_hours"] == 10
    # no baseline for the first 15 days, so those hours are not in the denominator
    assert row["hours"] == planted["threshold"].notna().sum() < len(planted)
    assert row["spike_rate"] == pytest.approx(1000 * 10 / row["hours"])


def test_spread_is_day_ahead_minus_real_time_over_paired_hours(planted):
    row = compare.location_measures(planted, []).iloc[0]
    paired = planted
    assert row["spread_mean"] == pytest.approx((paired["da"] - paired["rt"]).mean())
    assert row["spread_mean_abs"] == pytest.approx((paired["da"] - paired["rt"]).abs().mean())
    assert row["da_mean"] - row["rt_mean"] == pytest.approx(row["spread_mean"])


def test_volatility_measures_on_a_known_series():
    df = compare.flag(hourly("A", [10.0, 20.0, 10.0, 20.0] * 12))
    row = compare.location_measures(df, []).iloc[0]
    assert row["abs_change"] == pytest.approx(10.0)
    assert row["rt_sd"] == pytest.approx(np.std([10.0, 20.0] * 24, ddof=1))
    assert row["tail"] == pytest.approx(np.percentile([10.0, 20.0] * 24, 99) - 15.0)


def test_hour_to_hour_change_does_not_bridge_a_gap():
    df = hourly("A", [10.0, 20.0, 500.0, 30.0])
    df = df[df["rt"] != 500.0]  # the third hour is missing
    row = compare.location_measures(compare.flag(df), []).iloc[0]
    assert row["abs_change"] == pytest.approx(10.0)  # only 10 -> 20 is a consecutive pair


def test_hours_missing_one_price_stay_out_of_the_spread():
    df = hourly("A", [10.0, 20.0, 30.0], [12.0, np.nan, 33.0])
    row = compare.location_measures(compare.flag(df), []).iloc[0]
    assert row["paired_hours"] == 2
    assert row["spread_mean"] == pytest.approx(2.5)


def test_measures_can_be_split_by_year():
    df = compare.flag(hourly("A", [10.0] * 48, start="2021-12-31 06:00"))
    out = compare.location_measures(df, ["local_year"])
    assert sorted(out["local_year"]) == [2021, 2022]


def test_market_number_is_the_equal_weighted_mean_of_its_locations():
    loc = pd.DataFrame({"zone": ["South Hub", "North Hub"], "spike_rate": [10.0, 30.0], "rt_mean": [20.0, 40.0],
                        "hours": [100, 300]})
    out = compare.market_measures(loc, markets.MARKETS["spp"], [])
    row = out.iloc[0]
    assert row["spike_rate"] == 20.0 and row["rt_mean"] == 30.0
    assert row["ref_spike_rate"] == 10.0 and row["ref_rt_mean"] == 20.0
    assert row["locations"] == 2


# ---------------------------------------------------------------------------------------------
# Window and tests
# ---------------------------------------------------------------------------------------------

def test_window_ends_on_the_last_day_every_market_has_a_full_day_of_both_prices():
    a = hourly("South Hub", [30.0] * 24 * 5).assign(market="spp")
    b = hourly("SP-15", [30.0] * (24 * 3 + 10), tz="America/Los_Angeles", start="2021-01-01 08:00").assign(market="caiso")
    end = compare.window_end(pd.concat([a, b]), {"spp": "South Hub", "caiso": "SP-15"})
    assert end == pd.Timestamp("2021-01-03")  # caiso's fourth day has only 10 hours


def test_spread_tests_are_two_per_market_with_false_discovery_control():
    rng = np.random.default_rng(7)
    frames = []
    for key, shift in (("spp", 0.0), ("caiso", 5.0)):
        m = markets.MARKETS[key]
        for loc in m.keys:
            n = 24 * 120
            rt = 30 + rng.normal(0, 4, n)
            frames.append(hourly(loc, rt.tolist(), (rt + shift + rng.normal(0, 4, n)).tolist(), tz=m.tz).assign(market=key))
    out = compare.spread_tests(pd.concat(frames))
    assert len(out) == 4
    assert set(out["series"]) == {"reference", "all locations"}
    assert out.loc[out["market"] == "caiso", "significant"].all()
    assert not out.loc[out["market"] == "spp", "significant"].any()


def test_second_source_check_reports_share_within_a_cent_and_the_largest_gap():
    mine = pd.DataFrame({"zone": "A", "ts_utc": pd.date_range("2022-01-01", periods=4, freq="h", tz="UTC"),
                         "price": [10.0, 20.0, 30.0, 40.0]})
    theirs = mine.assign(price=[10.0, 20.004, 30.5, 40.0]).iloc[:4]
    theirs = pd.concat([theirs, theirs.iloc[[0]].assign(ts_utc=pd.Timestamp("2023-01-01", tz="UTC"))])
    out = compare.second_source(mine, theirs)
    assert out["n"] == 4  # the hour only one side has is not compared
    assert out["share_within"] == 0.75
    assert out["max_gap"] == pytest.approx(0.5)


# ---------------------------------------------------------------------------------------------
# Reading a market from the store
# ---------------------------------------------------------------------------------------------

def test_spp_hourly_table_from_eia_files_in_the_store(tmp_path):
    da = eia.parse_prices((FIX / "spp_lmp_da_hr_hubs_2022.csv").read_text(encoding="utf-8"))
    rt5 = eia.parse_prices((FIX / "spp_lmp_rt_5min_hubs_2022Q4.csv").read_text(encoding="utf-8"))
    store.write_partition("spp", "eia_da_hr_hubs", 2022, 1, da, tmp_path)
    store.write_partition("spp", "eia_rt_5min_hubs", 2022, 10, rt5, tmp_path)
    log = QualityLog()
    out = compare.market_hourly("spp", log, lake=tmp_path)
    assert list(out.columns) == ["zone", "ts_utc", "da", "rt"]
    south = out[out["zone"] == "South Hub"].set_index("ts_utc")
    first = pd.Timestamp("2022-11-06 05:00", tz="UTC")
    expected = rt5[(rt5["zone"] == "South Hub") & (rt5["ts_utc"] < first + pd.Timedelta(hours=1))]["lbmp"].mean()
    assert south.loc[first, "rt"] == pytest.approx(expected)
    assert south.loc[first, "da"] == pytest.approx(da[(da["zone"] == "South Hub") & (da["ts_utc"] == first)]["lbmp"].iloc[0])
    # the sample has one interval of the 07:00 UTC hour, so that hour has no real-time price
    assert np.isnan(south.loc[pd.Timestamp("2022-11-06 07:00", tz="UTC"), "rt"])
    dropped = log.frame().query("check == 'thin_hours'")
    assert dropped["n"].iloc[0] == 2  # one thin hour at each of the two hubs


# ---------------------------------------------------------------------------------------------
# The whole comparison on a made-up seven-market table where the answers are known in advance
# ---------------------------------------------------------------------------------------------

def planted_markets() -> pd.DataFrame:
    """Every market flat at $30 real-time, with a day-ahead price that averages $32, from December
    2020 through February 2021, with three changes. ERCOT has six hours at $900 on January 20 at
    every location. SPP has one hour at $400 on February 3 at South Hub only. PJM has no prices at
    all on January 10."""
    stamps = pd.date_range("2020-12-01 08:00", "2021-03-01 08:00", freq="h", tz="UTC", inclusive="left")
    rng = np.random.default_rng(11)
    frames = []
    for key in markets.ORDER:
        m = markets.MARKETS[key]
        n = len(stamps) * len(m.keys)
        raw = pd.DataFrame({"zone": np.repeat(m.keys, len(stamps)),
                            "ts_utc": pd.DatetimeIndex(np.tile(stamps.values, len(m.keys))).tz_localize("UTC"),
                            "da": 32.0 + rng.normal(0.0, 1.0, n), "rt": 30.0})
        raw = pd.concat([raw, clean.local_parts(raw["ts_utc"], m.tz)], axis=1)
        day, hour = raw["local_date"], raw["local_hour"]
        if key == "ercot":
            raw.loc[(day == "2021-01-20") & hour.between(12, 17), "rt"] = 900.0
        if key == "spp":
            raw.loc[(raw["zone"] == "South Hub") & (day == "2021-02-03") & (hour == 9), "rt"] = 400.0
        if key == "pjm":
            raw = raw[day != "2021-01-10"]
        flagged = compare.flag(raw.reset_index(drop=True))
        flagged.insert(0, "market", key)
        frames.append(flagged[flagged["local_date"] >= "2021-01-01"])
    return pd.concat(frames, ignore_index=True)


@pytest.fixture(scope="module")
def analyzed(tmp_path_factory):
    derived = tmp_path_factory.mktemp("derived")
    patch = pytest.MonkeyPatch()
    patch.setattr(config, "DERIVED", derived)
    try:
        store.write_table("markets_hourly", planted_markets())
        res = Results(derived / "results.json")
        tables = compare.analyze(res, log=lambda *_: None)
    finally:
        patch.undo()
    return res, tables


def value(res, key):
    return res.value(key)


def test_common_days_leave_out_a_day_one_market_lacks():
    panel = planted_markets()
    days = compare.common_days(panel, compare.references())
    assert pd.Timestamp("2021-01-10") not in days
    assert pd.Timestamp("2021-01-09") in days and pd.Timestamp("2021-01-11") in days


def test_window_and_common_days_are_registered(analyzed):
    res, _ = analyzed
    assert value(res, "markets.q6.window_start") == "2021-01-01"
    assert value(res, "markets.q6.window_end") == "2021-02-28"
    assert value(res, "markets.q6.window_days") == 59
    assert value(res, "markets.q6.common_days") == 58


def test_planted_spikes_come_back_as_rates(analyzed):
    res, _ = analyzed
    hours = 59 * 24
    assert value(res, "markets.q6.ercot.spike_rate") == pytest.approx(1000 * 6 / hours)
    assert value(res, "markets.q6.ercot.spike_hours") == 6 * 13
    assert value(res, "markets.q6.spp.ref_spike_rate") == pytest.approx(1000 * 1 / hours)
    assert value(res, "markets.q6.spp.spike_rate") == pytest.approx(1000 * 0.5 / hours)   # one of two hubs
    assert value(res, "markets.q6.nyiso.spike_rate") == 0.0
    assert value(res, "markets.q6.rank.most") == "ercot"
    assert value(res, "markets.q6.ercot.rt_max") == 900.0
    assert value(res, "markets.q6.ercot.top_month") == "2021-01"
    assert value(res, "markets.q6.ercot.top_month_share") == 1.0


def test_flat_markets_have_a_two_dollar_spread_and_no_volatility(analyzed):
    res, _ = analyzed
    assert value(res, "markets.q6.caiso.spread_mean") == pytest.approx(2.0, abs=0.1)
    assert value(res, "markets.q6.caiso.rt_sd") == pytest.approx(0.0)
    assert value(res, "markets.q6.caiso.abs_share") == pytest.approx(2.0 / 30.0, abs=0.005)
    assert value(res, "markets.q6.tests") == 14
    # a $2 premium every day is not noise, except in ERCOT where six hours at $900 swamp it
    assert value(res, "markets.q6.tests_significant") == 12
    assert value(res, "markets.q6.ercot.test_ref.p") > 0.05
    assert value(res, "markets.q6.caiso.test_ref.mean") == pytest.approx(2.0, abs=0.1)


def test_common_day_version_drops_the_day_pjm_lacks_from_every_market(analyzed):
    _, tables = analyzed
    common = tables["t_markets_common"].set_index("market")
    whole = tables["t_markets_market"].set_index("market")
    assert common.loc["nyiso", "hours"] == whole.loc["nyiso", "hours"] - 24
    assert common.loc["pjm", "hours"] == whole.loc["pjm", "hours"]


def test_year_and_season_rows_are_registered(analyzed):
    res, _ = analyzed
    assert value(res, "markets.q6.ercot.y2021.spike_rate") == value(res, "markets.q6.ercot.spike_rate")
    assert value(res, "markets.q6.ercot.winter.spike_rate") > 0


def test_ratio_of_highest_to_lowest_rate_is_left_out_when_the_lowest_is_zero(analyzed):
    res, _ = analyzed
    assert "markets.q6.rank.ratio" not in res.entries


def test_median_spread_is_per_location_over_paired_hours():
    f = compare.flag(hourly("A", rt=[30.0] * 9 + [530.0], da=[32.0] * 10))
    out = compare.location_measures(f, []).iloc[0]
    assert out["spread_median"] == pytest.approx(2.0)          # nine hours at +2 and one at -498
    assert out["spread_mean"] == pytest.approx((9 * 2 - 498) / 10)


def test_spread_without_the_heaviest_spike_month_is_registered(analyzed):
    res, _ = analyzed
    # ERCOT's planted spike is in January: without it only the flat $2 premium is left
    assert value(res, "markets.q6.ercot.spread_mean") < 0
    assert value(res, "markets.q6.ercot.spread_mean_ex_top_month") == pytest.approx(2.0, abs=0.1)
    assert value(res, "markets.q6.ercot.spread_median") == pytest.approx(2.0, abs=0.1)
    assert "markets.q6.nyiso.spread_mean_ex_top_month" not in res.entries      # no spikes, so no month to leave out


def test_markets_with_and_without_a_gap_add_up_to_seven(analyzed):
    res, _ = analyzed
    assert value(res, "markets.q6.markets") == 7
    assert value(res, "markets.q6.markets_with_gap") == 6            # every market but ERCOT, whose spike swamps it
    assert value(res, "markets.q6.markets_without_gap") == 1


def test_site_file_for_the_comparison_lists_every_location_and_year(tmp_path, monkeypatch):
    import json
    from ppf import sitedata
    derived = tmp_path / "derived"
    monkeypatch.setattr(config, "DERIVED", derived)
    store.write_table("markets_hourly", planted_markets())
    res = Results(derived / "results.json")
    compare.analyze(res, log=lambda *_: None)
    store.write_table("t_markets_coverage", pd.DataFrame([{"market": "pjm", "price": "da", "missing_share": 0.04}]))
    store.write_table("t_markets_quality", pd.DataFrame([{"check": "duplicates", "dataset": "pjm day-ahead", "found": "none",
                                                          "action": "", "n": 0, "detail": ""}]))
    sitedata.markets(tmp_path / "out", shapes=[], res=res)
    data = json.loads((tmp_path / "out" / "markets" / "markets.json").read_text(encoding="utf-8"))
    assert len(data["locations"]) == 79 and sum(1 for loc in data["locations"] if loc["ref"]) == 7
    assert data["window"] == {"start": "2021-01-01", "end": "2021-02-28"} and data["years"] == [2021]
    assert {(row["m"], row["year"]) for row in data["loc_year"]} == {(m, y) for m in markets.ORDER for y in (0, 2021)}
    ercot = next(row for row in data["market"] if row["market"] == "ercot")
    assert ercot["spike_rate"] == pytest.approx(1000 * 6 / (59 * 24), abs=1e-3)
    assert [m["key"] for m in data["markets"]] == markets.ORDER


def test_site_file_keeps_market_measures_unrounded_so_pages_round_like_the_registry(tmp_path, monkeypatch):
    import json
    from ppf import sitedata
    derived = tmp_path / "derived"
    monkeypatch.setattr(config, "DERIVED", derived)
    store.write_table("markets_hourly", planted_markets())
    res = Results(derived / "results.json")
    compare.analyze(res, log=lambda *_: None)
    store.write_table("t_markets_coverage", pd.DataFrame([{"market": "pjm", "price": "da", "missing_share": 0.04}]))
    store.write_table("t_markets_quality", pd.DataFrame([{"check": "x", "dataset": "y", "found": "", "action": "", "n": 0, "detail": ""}]))
    sitedata.markets(tmp_path / "out", shapes=[], res=res)
    data = json.loads((tmp_path / "out" / "markets" / "markets.json").read_text(encoding="utf-8"))
    for row in data["market"]:
        for measure in ("rt_sd", "rt_mean", "spread_mean", "spike_rate"):
            assert row[measure] == pytest.approx(res.value(f"markets.q6.{row['market']}.{measure}"), abs=1e-9)
    for row in data["market_season"]:
        assert row["spike_rate"] == pytest.approx(res.value(f"markets.q6.{row['market']}.{row['season']}.spike_rate"), abs=1e-9)


# Hours a copy repeats: every location's real-time price equal, to the cent, to its own price the hour before.

def _two_zones(a: list[float], b: list[float]) -> pd.DataFrame:
    return pd.concat([hourly("A", a), hourly("B", b)], ignore_index=True)


def test_an_hour_is_a_repeat_only_when_every_location_repeats_its_own_price():
    table = _two_zones([10.0, 11.0, 11.0, 12.0, 13.0, 13.0], [20.0, 21.0, 21.0, 22.0, 23.0, 24.0])
    found = compare.repeated_hours(table)
    assert list(found["ts_utc"]) == [table["ts_utc"].min() + pd.Timedelta(hours=2)]      # the last pair repeats in zone A only
    assert list(found["locations"]) == [2]


def test_a_repeat_does_not_bridge_a_missing_hour_or_a_missing_price():
    table = _two_zones([10.0, 10.0, 12.0, 12.0], [20.0, 20.0, 22.0, 22.0])
    gapped = table[table["ts_utc"] != table["ts_utc"].min() + pd.Timedelta(hours=2)]     # hour 2 has no row, so hour 3 has no hour before
    assert len(compare.repeated_hours(gapped)) == 1
    holed = table.copy()
    holed.loc[(holed["zone"] == "B") & (holed["ts_utc"] == holed["ts_utc"].min() + pd.Timedelta(hours=1)), "rt"] = np.nan
    assert list(compare.repeated_hours(holed)["ts_utc"]) == [table["ts_utc"].min() + pd.Timedelta(hours=3)]


def test_a_table_with_no_repeats_gives_an_empty_frame():
    assert len(compare.repeated_hours(_two_zones([1.0, 2.0, 3.0], [4.0, 5.0, 6.0]))) == 0
