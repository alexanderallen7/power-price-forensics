"""Time handling: everything becomes UTC interval starts, and clock-change days keep every hour."""
from datetime import date

import pandas as pd
import pytest

from ppf import clean
from ppf.ingest import nyiso

TZ = "America/New_York"


def nyc(df):
    return df[df["zone"] == "N.Y.C."]


def test_fallback_day_has_300_distinct_five_minute_intervals(rt_fallback_raw):
    df = nyc(nyiso.parse_prices(rt_fallback_raw, "rt5m"))
    on_grid = df[~df["off_grid"]]
    assert on_grid["ts_utc"].nunique() == 300
    assert len(on_grid) == 300


def test_spring_forward_day_has_276_distinct_five_minute_intervals(rt_spring_raw):
    df = nyc(nyiso.parse_prices(rt_spring_raw, "rt5m"))
    assert df.loc[~df["off_grid"], "ts_utc"].nunique() == 276


def test_first_repeated_one_am_hour_is_daylight_time(rt_fallback_raw):
    df = nyc(nyiso.parse_prices(rt_fallback_raw, "rt5m"))
    on_grid = df[~df["off_grid"]].reset_index(drop=True)
    # Rows 12 and 24 are both stamped 01:05 in the file. The first is EDT (UTC-4), the second EST (UTC-5).
    assert on_grid.loc[12, "ts_utc"] == pd.Timestamp("2022-11-06 05:00", tz="UTC")
    assert on_grid.loc[24, "ts_utc"] == pd.Timestamp("2022-11-06 06:00", tz="UTC")


def test_five_minute_stamp_is_converted_from_interval_end_to_interval_start(rt_normal_raw):
    df = nyc(nyiso.parse_prices(rt_normal_raw, "rt5m"))
    first = df[~df["off_grid"]]["ts_utc"].min()
    # File's first stamp is 11/01/2022 00:05 EDT, the end of the 00:00 to 00:05 interval.
    assert first == pd.Timestamp("2022-11-01 04:00", tz="UTC")


def test_five_minute_intervals_are_evenly_spaced_across_the_fallback_repeat(rt_fallback_raw):
    df = nyc(nyiso.parse_prices(rt_fallback_raw, "rt5m"))
    steps = df.loc[~df["off_grid"], "ts_utc"].sort_values().diff().dropna().unique()
    assert list(steps) == [pd.Timedelta(minutes=5)]


def test_off_grid_rows_are_flagged_and_kept(rt_normal_raw):
    df = nyc(nyiso.parse_prices(rt_normal_raw, "rt5m"))
    assert df["off_grid"].sum() == 2
    assert len(df) == 290


def test_day_ahead_fallback_day_has_25_distinct_hours(da_fallback_raw):
    df = nyc(nyiso.parse_prices(da_fallback_raw, "da"))
    assert df["ts_utc"].nunique() == 25
    assert df["ts_utc"].min() == pd.Timestamp("2022-11-06 04:00", tz="UTC")
    assert df["ts_utc"].max() == pd.Timestamp("2022-11-07 04:00", tz="UTC")


def test_day_ahead_spring_forward_day_has_23_distinct_hours(da_spring_raw):
    df = nyc(nyiso.parse_prices(da_spring_raw, "da"))
    assert df["ts_utc"].nunique() == 23


def test_hourly_stamp_is_already_the_interval_start(da_fallback_raw):
    df = nyc(nyiso.parse_prices(da_fallback_raw, "da"))
    assert (df["interval_min"] == 60).all()
    assert df["ts_utc"].sort_values().diff().dropna().eq(pd.Timedelta(hours=1)).all()


def test_time_zone_column_decides_the_repeated_hour_when_present(fixtures_dir):
    raw = pd.read_csv(fixtures_dir / "20221106palIntegrated.csv")
    df = nyiso.parse_load(raw)
    one = df[df["zone"] == "N.Y.C."]
    assert one["ts_utc"].nunique() == 25
    assert len(one) == 25


def test_localize_rejects_a_wall_time_that_never_happened():
    stamps = pd.Series(pd.to_datetime(["2022-03-13 02:30:00"]))
    with pytest.raises(Exception):
        clean.localize(stamps, pd.Series(["a"]), TZ)


def test_localize_uses_order_of_appearance_within_each_group():
    stamps = pd.Series(pd.to_datetime(
        ["2022-11-06 01:00", "2022-11-06 01:00", "2022-11-06 01:00", "2022-11-06 01:00"]))
    groups = pd.Series(["a", "b", "a", "b"])
    out = clean.localize(stamps, groups, TZ)
    assert list(out.dt.hour) == [5, 5, 6, 6]


@pytest.mark.parametrize("year", [2021, 2022, 2023, 2024, 2025])
def test_each_year_has_one_23_hour_and_one_25_hour_day(year):
    days = pd.date_range(f"{year}-01-01", f"{year}-12-31", freq="D")
    hours = [clean.hours_in_day(d.date(), TZ) for d in days]
    assert hours.count(23) == 1
    assert hours.count(25) == 1
    assert hours.count(24) == len(days) - 2


def test_expected_interval_counts_follow_day_length():
    assert clean.hours_in_day(date(2022, 11, 6), TZ) == 25
    assert clean.hours_in_day(date(2022, 3, 13), TZ) == 23
    assert clean.expected_intervals(date(2022, 11, 6), TZ, 5) == 300
    assert clean.expected_intervals(date(2022, 3, 13), TZ, 5) == 276
    assert clean.expected_intervals(date(2022, 7, 1), TZ, 5) == 288


def test_local_parts_give_operating_day_and_hour_in_market_time():
    ts = pd.Series(pd.to_datetime(["2022-07-02 03:30", "2022-01-02 04:30"], utc=True))
    parts = clean.local_parts(ts, TZ)
    # 03:30 UTC in July is 23:30 EDT the day before. 04:30 UTC in January is 23:30 EST the day before.
    assert list(parts["local_date"]) == [pd.Timestamp("2022-07-01"), pd.Timestamp("2022-01-01")]
    assert list(parts["local_hour"]) == [23, 23]


def test_stamps_are_read_in_every_style_the_operators_use():
    got = clean.read_stamps(pd.Series(["06/01/2021 00:05:00", "6/1/2021 0:10", " 12/31/2026 23:55:00", "2022-03-04 06:05:00", "2022-03-04 06:10"]))
    assert got.tolist() == [pd.Timestamp(s) for s in ("2021-06-01 00:05", "2021-06-01 00:10", "2026-12-31 23:55", "2022-03-04 06:05", "2022-03-04 06:10")]
