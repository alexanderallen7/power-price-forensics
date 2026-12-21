"""Case studies (Q7): who was hit first, for how long, and what the day-ahead market had cleared."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from ppf import cases, clean

TZ = "America/Chicago"
CASE = cases.Case(key="test", title="Test storm", markets=("ercot",), start=date(2021, 2, 10), end=date(2021, 2, 11),
                  cap=8900.0, cities=())


def series(zone: str, prices: list[float], start: str = "2021-02-10 00:00", minutes: int = 15) -> pd.DataFrame:
    ts = pd.date_range(pd.Timestamp(start, tz=TZ), periods=len(prices), freq=f"{minutes}min").tz_convert("UTC")
    df = pd.DataFrame({"zone": zone, "ts_utc": ts, "lbmp": prices, "interval_min": minutes, "threshold": 200.0})
    return pd.concat([df, clean.local_parts(df["ts_utc"], TZ)], axis=1)


@pytest.fixture(scope="module")
def planted():
    n = 2 * 96  # two days of 15-minute prices
    a = np.full(n, 30.0)
    a[40:48] = 9000.0          # two hours at the cap from 10:00
    a[48:52] = 1500.0          # one more hour above $1,000
    b = np.full(n, 30.0)
    b[60:64] = 250.0           # one hour above the threshold from 15:00, never above $1,000
    c = np.full(n, 30.0)       # never hit
    return pd.concat([series("A", a.tolist()), series("B", b.tolist()), series("C", c.tolist())], ignore_index=True)


def test_first_hit_is_the_first_interval_at_or_above_the_threshold(planted):
    out = cases.location_summary(planted, CASE, TZ).set_index("zone")
    assert out.loc["A", "first_hit"] == pd.Timestamp("2021-02-10 10:00", tz=TZ).tz_convert("UTC")
    assert out.loc["B", "first_hit"] == pd.Timestamp("2021-02-10 15:00", tz=TZ).tz_convert("UTC")
    assert pd.isna(out.loc["C", "first_hit"])


def test_locations_are_ordered_by_first_hit_with_the_untouched_last(planted):
    out = cases.location_summary(planted, CASE, TZ)
    assert out["zone"].tolist() == ["A", "B", "C"]
    assert out["order"].tolist()[:2] == [1, 2] and pd.isna(out["order"].iloc[2])


def test_hours_at_each_level_count_interval_length(planted):
    out = cases.location_summary(planted, CASE, TZ).set_index("zone")
    assert out.loc["A", "hours_spike"] == pytest.approx(3.0)
    assert out.loc["A", "hours_1000"] == pytest.approx(3.0)
    assert out.loc["A", "hours_5000"] == pytest.approx(2.0)
    assert out.loc["A", "hours_cap"] == pytest.approx(2.0)
    assert out.loc["B", "hours_spike"] == pytest.approx(1.0)
    assert out.loc["B", "hours_1000"] == 0.0


def test_peak_and_mean_price(planted):
    out = cases.location_summary(planted, CASE, TZ).set_index("zone")
    assert out.loc["A", "peak"] == 9000.0
    assert out.loc["A", "peak_at"] == pd.Timestamp("2021-02-10 10:00", tz=TZ).tz_convert("UTC")
    expected = (8 * 9000 + 4 * 1500 + (192 - 12) * 30) / 192
    assert out.loc["A", "rt_mean"] == pytest.approx(expected)


def test_rows_outside_the_window_are_ignored():
    before = series("A", [9000.0] * 4, start="2021-02-09 23:00")
    inside = series("A", [30.0] * 96)
    out = cases.location_summary(pd.concat([before, inside]), CASE, TZ)
    assert out["peak"].iloc[0] == 30.0 and pd.isna(out["first_hit"].iloc[0])


def test_hourly_frames_are_one_value_per_location_and_hour(planted):
    hours, frames = cases.hourly_frames(planted, CASE, TZ)
    assert len(hours) == 48 and hours[0] == pd.Timestamp("2021-02-10 00:00", tz=TZ).tz_convert("UTC")
    assert set(frames) == {"A", "B", "C"}
    assert frames["A"][10] == 9000.0 and frames["A"][12] == 1500.0 and frames["A"][0] == 30.0
    assert all(len(v) == 48 for v in frames.values())


def test_hourly_frames_leave_a_missing_hour_empty(planted):
    cut = planted[~((planted["zone"] == "B") & (planted["local_hour"] == 5))]
    _, frames = cases.hourly_frames(cut, CASE, TZ)
    assert frames["B"][5] is None and frames["B"][29] is None and frames["B"][6] == 30.0


def test_day_ahead_summary_compares_the_same_hours(planted):
    hours, frames = cases.hourly_frames(planted, CASE, TZ)
    da = pd.DataFrame({"zone": "A", "ts_utc": hours, "da": 100.0})
    out = cases.day_ahead_summary(da, hours, {"A": frames["A"]}, thresholds={"A": 200.0})
    row = out.set_index("zone").loc["A"]
    assert row["da_mean"] == 100.0
    assert row["gap_mean"] == pytest.approx(100.0 - np.mean(frames["A"]))
    assert row["rt_spike_hours"] == 3 and row["da_spike_hours"] == 0
    assert row["da_caught"] == 0.0


def test_cases_match_the_plan():
    uri, elliott = cases.CASES["uri"], cases.CASES["elliott"]
    assert (uri.start, uri.end, uri.markets) == (date(2021, 2, 10), date(2021, 2, 20), ("ercot",))
    assert (elliott.start, elliott.end, elliott.markets) == (date(2022, 12, 22), date(2022, 12, 26), ("pjm", "nyiso"))
    assert uri.cap == 8900.0 and elliott.cap is None
    assert [c[0] for c in uri.cities] == ["Dallas", "Houston", "San Antonio", "Austin"]
    assert [c[0] for c in elliott.cities][:6] == ["Chicago", "Columbus", "Pittsburgh", "Philadelphia", "Washington", "Richmond"]


def test_longest_run_at_a_level_is_found_with_its_start_and_end(planted):
    a = planted[planted["zone"] == "A"]
    run = cases.longest_run(a, 8900.0)
    assert run["hours"] == pytest.approx(2.0)
    assert run["start"] == pd.Timestamp("2021-02-10 10:00", tz=TZ).tz_convert("UTC")
    assert run["end"] == pd.Timestamp("2021-02-10 12:00", tz=TZ).tz_convert("UTC")


def test_longest_run_picks_the_longer_of_two_and_a_missing_interval_breaks_a_run():
    prices = [30.0] * 4 + [9000.0] * 3 + [30.0] * 2 + [9000.0] * 6 + [30.0] * 4
    df = series("A", prices)
    run = cases.longest_run(df, 8900.0)
    assert run["hours"] == pytest.approx(1.5)
    assert run["start"] == df["ts_utc"].iloc[9]
    cut = df.drop(index=df.index[12])               # a hole in the middle of the six
    assert cases.longest_run(cut, 8900.0)["hours"] == pytest.approx(0.75)


def test_longest_run_is_empty_when_the_level_is_never_reached(planted):
    c = planted[planted["zone"] == "C"]
    assert cases.longest_run(c, 8900.0) == {"hours": 0.0, "start": None, "end": None}
