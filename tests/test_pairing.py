"""New York's line costs and prices, matched run by run (docs/plan.md, Q14)."""
import pandas as pd
import pytest

from ppf import config, pairing
from ppf.ingest import nyiso_causes as nc

KEYS = ["line", "ptid", "contingency"]


def utc(clock, day="2025-06-24"):
    return pd.Timestamp(f"{day} {clock}", tz=config.NYISO_TZ).tz_convert("UTC")


def wide(rows):
    """Price stamps as NYISO posts them, whether each repeats the one before, and its most congestion."""
    end = rows["ts_utc"] + pd.to_timedelta(rows["interval_min"], unit="min")
    parts = {c: rows.assign(end=end).pivot(index="end", columns="zone", values=c) for c in ("lbmp", "losses", "congestion")}
    same = pd.concat([(p == p.shift(1)).all(axis=1) for p in parts.values()], axis=1).all(axis=1)
    return parts["congestion"].index, same, parts["congestion"].abs().max(axis=1)


@pytest.fixture(scope="module")
def june24(fixtures_dir):
    lines = nc.parse_lines((fixtures_dir / "lines_20250624_evening.csv").read_text())
    stamps, same, most = wide(nc.parse_prices((fixtures_dir / "prices_20250624_evening.csv").read_text()))
    return pairing.pair(pd.DatetimeIndex(lines["run_utc"]), stamps, same, most)


@pytest.mark.parametrize("run,prices", [
    ("17:40:00", ["17:40:00"]),
    ("17:45:00", ["17:43:15"]),
    ("17:52:00", ["17:45:00", "17:49:09"]),
    ("17:58:00", ["17:50:00", "17:55:00"]),
    ("18:00:00", ["18:00:00"]),
])
def test_the_record_evening_pairs_run_by_run(june24, run, prices):
    for price in prices:
        assert june24.loc[utc(price), "run"] == utc(run), f"{price} belongs to the run stamped {run}"


def test_nearest_time_would_have_been_wrong(june24):
    """The price stamped 17:45 belongs to the run stamped 17:52, though a run is stamped 17:45 too."""
    assert june24.loc[utc("17:45:00"), "run"] != utc("17:45:00")
    assert june24.loc[utc("17:45:00"), "how"] == "in order"


def grid(*clocks):
    return pd.DatetimeIndex([utc(c) for c in clocks])


def flags(stamps, values):
    return pd.Series(values, index=stamps)


def test_a_price_with_nothing_congested_and_no_cost_row_counts_as_nothing_binding():
    ps = grid("10:00:00", "10:05:00")
    out = pairing.pair(grid("10:00:00"), ps, flags(ps, [False, False]), flags(ps, [5.0, 0.0]))
    assert out["how"].tolist() == ["exact", "nothing binding"]
    assert pd.isna(out["run"].iloc[1])


def test_a_congested_price_with_no_cost_row_is_a_gap():
    ps = grid("10:00:00", "10:05:00")
    out = pairing.pair(grid("10:00:00"), ps, flags(ps, [False, False]), flags(ps, [5.0, 7.0]))
    assert out["how"].tolist() == ["exact", "no costs listed"]
    assert out["how"].iloc[1] not in pairing.USABLE


def test_a_price_that_repeats_the_row_before_belongs_to_the_same_run():
    ps = grid("10:00:00", "10:05:00")
    out = pairing.pair(grid("10:00:00"), ps, flags(ps, [False, True]), flags(ps, [5.0, 5.0]))
    assert out["how"].tolist() == ["exact", "repeat"]
    assert out["run"].iloc[1] == utc("10:00:00")


def test_a_stretch_whose_counts_cannot_be_squared_is_not_used():
    cs = grid("10:00:00", "10:07:00", "10:15:00")
    ps = grid("10:00:00", "10:05:00", "10:07:30", "10:10:00", "10:15:00")
    out = pairing.pair(cs, ps, flags(ps, [False] * 5), flags(ps, [5.0, 6.0, 7.0, 8.0, 5.0]))
    assert out["how"].tolist() == ["exact", "not clear", "not clear", "not clear", "exact"]


def test_runs_with_nothing_congested_are_set_aside_when_counts_differ():
    cs = grid("10:00:00", "10:07:00", "10:15:00")
    ps = grid("10:00:00", "10:05:00", "10:07:30", "10:15:00")
    out = pairing.pair(cs, ps, flags(ps, [False] * 4), flags(ps, [5.0, 0.0, 7.0, 5.0]))
    assert out["how"].tolist() == ["exact", "nothing binding", "in order", "exact"]
    assert out["run"].iloc[2] == utc("10:07:00")


def test_a_stamp_that_lists_a_constraint_twice_holds_two_runs():
    rows = pd.DataFrame({"run_utc": grid("10:00:00", "10:00:00", "10:05:00"), "line": ["A", "A", "A"],
                         "ptid": 1, "contingency": "B", "cost": [1.0, 2.0, 3.0]})
    assert list(pairing.double_runs(rows, KEYS)) == [utc("10:00:00")]
