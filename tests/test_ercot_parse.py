"""ERCOT yearly settlement point price files, checked on the two clock-change days of 2021."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ppf import clean
from ppf.ingest import ercot

FIX = Path(__file__).parent / "fixtures" / "ercot"
TZ = "America/Chicago"
COLS = ["ts_utc", "zone", "lbmp", "energy", "congestion", "losses", "interval_min"]


@pytest.fixture(scope="module")
def da():
    return ercot.parse_year((FIX / "DAMLZHBSPP_2021.zip").read_bytes(), "da")


@pytest.fixture(scope="module")
def rt():
    return ercot.parse_year((FIX / "RTMLZHBSPP_2021.zip").read_bytes(), "rt15")


def test_one_frame_per_month_sheet(da, rt):
    assert sorted(da) == [3, 11]
    assert sorted(rt) == [3, 11]


def test_schema(da, rt):
    for frame, minutes in ((da[3], 60), (rt[3], 15)):
        assert list(frame.columns) == COLS
        assert str(frame["ts_utc"].dtype) == "datetime64[ns, UTC]"
        assert frame["lbmp"].dtype == np.float64
        assert set(frame["interval_min"]) == {minutes}
        assert frame[["energy", "congestion", "losses"]].isna().all().all()


def test_hour_ending_one_starts_at_midnight_central(da):
    first = da[3]["ts_utc"].min()
    assert first == pd.Timestamp("2021-03-14 00:00", tz=TZ).tz_convert("UTC")


def test_spring_day_has_23_hours_and_fall_day_has_25(da):
    assert da[3].groupby("zone")["ts_utc"].nunique().eq(23).all()
    assert da[11].groupby("zone")["ts_utc"].nunique().eq(25).all()


def test_repeated_hour_flag_puts_the_second_one_a_m_hour_in_standard_time(da):
    north = da[11][da[11]["zone"] == "HB_NORTH"].sort_values("ts_utc")
    assert not north["ts_utc"].duplicated().any()
    assert north["ts_utc"].diff().dropna().eq(pd.Timedelta(hours=1)).all()
    local = clean.local_parts(north["ts_utc"], TZ)
    assert (local["local_hour"] == 1).sum() == 2


def test_real_time_has_four_intervals_per_hour_through_both_clock_changes(rt):
    north_mar = rt[3][rt[3]["zone"] == "HB_NORTH"].sort_values("ts_utc")
    north_nov = rt[11][rt[11]["zone"] == "HB_NORTH"].sort_values("ts_utc")
    assert len(north_mar) == 23 * 4 and len(north_nov) == 25 * 4
    for frame in (north_mar, north_nov):
        assert frame["ts_utc"].diff().dropna().eq(pd.Timedelta(minutes=15)).all()


def test_energy_weighted_load_zone_rows_are_left_out(rt):
    # each load zone is published twice in real time: the load zone price and an energy-weighted
    # one. Only the first is a settlement point price in the sense the day-ahead file uses.
    counts = rt[11].groupby("zone").size()
    assert counts.nunique() == 1
    assert set(rt[11]["zone"]) == set(ercot.POINTS)


def test_points_are_five_hubs_eight_load_zones_and_two_averages(da):
    names = set(da[3]["zone"])
    assert names == set(ercot.POINTS)
    hubs = [p for p, kind in ercot.POINTS.items() if kind == "hub"]
    zones = [p for p, kind in ercot.POINTS.items() if kind == "zone"]
    averages = [p for p, kind in ercot.POINTS.items() if kind == "average"]
    assert (len(hubs), len(zones), len(averages)) == (5, 8, 2)


def test_months_argument_reads_only_those_sheets():
    only = ercot.parse_year((FIX / "DAMLZHBSPP_2021.zip").read_bytes(), "da", months=[11])
    assert sorted(only) == [11]


def test_document_list_is_read_by_year():
    payload = {"ListDocsByRptTypeRes": {"DocumentList": [
        {"Document": {"FriendlyName": "DAMLZHBSPP_2021", "DocID": "814918746"}},
        {"Document": {"FriendlyName": "DAMLZHBSPP_2020", "DocID": "751351545"}},
    ]}}
    assert ercot.documents(payload) == {2021: "814918746", 2020: "751351545"}
    assert ercot.download_url("814918746").endswith("doclookupId=814918746")


def test_stray_footer_row_is_ignored():
    # the October 2021 real-time sheet ends with a row holding only the time the file was made
    import datetime as dt
    raw = pd.DataFrame({
        "Delivery Date": ["10/31/2021", dt.datetime(2022, 1, 1)],
        "Delivery Hour": [24, None], "Delivery Interval": [4, None],
        "Repeated Hour Flag": ["N", 10],
        "Settlement Point Name": ["HB_NORTH", None],
        "Settlement Point Type": ["HU", dt.time(8, 3, 41)],
        "Settlement Point Price": [31.5, None],
    })
    out = ercot.parse_sheet(raw, "rt15")
    assert len(out) == 1
    assert out["ts_utc"].iloc[0] == pd.Timestamp("2021-10-31 23:45", tz=TZ).tz_convert("UTC")
