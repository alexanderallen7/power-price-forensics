"""EIA wholesale market files: layout, time stamps and price parts, checked on real sample days."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ppf import clean
from ppf.ingest import eia

FIX = Path(__file__).parent / "fixtures" / "eia"
PRICE_COLS = ["ts_utc", "zone", "lbmp", "energy", "congestion", "losses", "interval_min"]


def text(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def spp_da():
    return eia.parse_prices(text("spp_lmp_da_hr_hubs_2022.csv"))


@pytest.fixture(scope="module")
def spp_rt5():
    return eia.parse_prices(text("spp_lmp_rt_5min_hubs_2022Q4.csv"))


def test_price_schema(spp_da):
    assert list(spp_da.columns) == PRICE_COLS
    assert str(spp_da["ts_utc"].dtype) == "datetime64[ns, UTC]"
    for col in ("lbmp", "energy", "congestion", "losses"):
        assert spp_da[col].dtype == np.float64
    assert set(spp_da["zone"]) == {"North Hub", "South Hub"}


def test_stamp_is_the_start_of_the_interval(spp_da):
    # the file's first row ends at 07:00 UTC, which is 1 a.m. Central on 2022-03-13
    assert spp_da["ts_utc"].min() == pd.Timestamp("2022-03-13 06:00", tz="UTC")
    assert set(spp_da["interval_min"]) == {60}


def test_clock_change_days_keep_23_and_25_hours(spp_da):
    parts = clean.local_parts(spp_da["ts_utc"], "America/Chicago")
    hours = spp_da.assign(day=parts["local_date"]).groupby(["zone", "day"])["ts_utc"].nunique()
    assert hours.loc[("South Hub", pd.Timestamp("2022-03-13"))] == 23
    assert hours.loc[("South Hub", pd.Timestamp("2022-11-06"))] == 25


def test_five_minute_file_is_read_as_five_minute_intervals(spp_rt5):
    assert set(spp_rt5["interval_min"]) == {5}
    # first row ends at 05:05 UTC
    assert spp_rt5["ts_utc"].min() == pd.Timestamp("2022-11-06 05:00", tz="UTC")


@pytest.mark.parametrize("name", ["spp_lmp_da_hr_hubs_2022.csv", "spp_lmp_rt_5min_hubs_2022Q4.csv",
                                  "caiso_lmp_da_hr_zones_2022.csv"])
def test_price_is_energy_plus_congestion_plus_loss(name):
    df = eia.parse_prices(text(name))
    parts = df["energy"] + df["congestion"] + df["losses"]
    assert len(df) > 40
    assert (df["lbmp"] - parts).abs().max() < 0.03


def test_miso_file_has_no_energy_column():
    df = eia.parse_prices(text("miso_lmp_rt_hr_hubs_2022.csv"))
    assert df["energy"].isna().all()
    assert df["congestion"].notna().all() and df["losses"].notna().all()
    assert df["zone"].nunique() == 8
    # what is left after congestion and loss is the same system price at every hub
    implied = (df["lbmp"] - df["congestion"] - df["losses"]).groupby(df["ts_utc"])
    assert (implied.max() - implied.min()).max() < 0.03


def test_ercot_file_has_the_price_only():
    df = eia.parse_prices(text("ercot_lmp_rt_15min_hubs_2021Q1.csv"))
    assert set(df["interval_min"]) == {15}
    assert df[["energy", "congestion", "losses"]].isna().all().all()
    assert set(df["zone"]) == {"Bus average", "Houston", "Hub average", "North", "Panhandle", "South", "West"}
    # 2021-03-14 lost an hour to the clock change: 23 hours of four intervals
    assert df.groupby("zone")["ts_utc"].nunique().eq(92).all()


def test_empty_cells_are_dropped_not_read_as_zero():
    raw = text("spp_lmp_da_hr_hubs_2022.csv").splitlines()
    cells = raw[4].split(",")
    cells[5] = ""  # North Hub price in the first data row
    raw[4] = ",".join(cells)
    df = eia.parse_prices("\n".join(raw))
    north = df[df["zone"] == "North Hub"]
    south = df[df["zone"] == "South Hub"]
    assert len(north) == len(south) - 1
    assert north["ts_utc"].min() == pd.Timestamp("2022-03-13 07:00", tz="UTC")


def test_load_schema_and_units():
    df = eia.parse_load(text("pjm_load_act_hr_2022.csv"))
    assert list(df.columns) == ["ts_utc", "zone", "load_mw"]
    total = df[df["zone"] == "PJM Total"]
    assert len(total) == 24
    assert total["ts_utc"].min() == pd.Timestamp("2022-12-24 05:00", tz="UTC")
    # megawatts for the whole of PJM on a cold day
    assert 90_000 < total["load_mw"].max() < 160_000


def test_file_names_and_addresses():
    assert eia.file_name("pjm", "lmp_da_hr_hubs", 2022) == "pjm_lmp_da_hr_hubs_2022.csv"
    assert eia.file_name("spp", "lmp_rt_5min_hubs", 2022, 4) == "spp_lmp_rt_5min_hubs_2022Q4.csv"
    assert eia.url("x.csv") == "https://www.eia.gov/electricity/wholesalemarkets/csv/x.csv"


def test_unknown_layout_is_refused():
    with pytest.raises(ValueError):
        eia.parse_prices("a title\nmore\nsource\nTime,Value\n2022-01-01 00:00:00,1\n")
