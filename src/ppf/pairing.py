"""Which line costs belong to which New York prices (docs/plan.md, Q14).

NYISO stamps the cost of a line to the minute of the dispatch run and a price to its interval. In a
normal hour the two agree. When NYISO runs extra dispatches between the regular ones they drift
apart, and pairing by the nearest time then gives a price the lines of another run.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

FIVE = np.timedelta64(5, "m")
NO_COST = 0.01              # congestion below a cent is none
USABLE = ("exact", "in order", "repeat", "nothing binding")


def on_grid(stamps: pd.DatetimeIndex) -> np.ndarray:
    return np.asarray((stamps.second == 0) & (stamps.minute % 5 == 0))


def _anchors(stamps: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """Stamps on the five-minute grid with no off-grid stamp less than five minutes away."""
    grid, off = stamps[on_grid(stamps)], stamps[~on_grid(stamps)]
    if not len(off):
        return grid
    pos = np.searchsorted(off.values, grid.values)
    before = np.where(pos > 0, grid.values - off.values[np.maximum(pos - 1, 0)] < FIVE, False)
    after = np.where(pos < len(off), off.values[np.minimum(pos, len(off) - 1)] - grid.values < FIVE, False)
    return grid[~(before | after)]


def pair(cost_stamps: pd.DatetimeIndex, price_stamps: pd.DatetimeIndex, same: pd.Series,
         most: pd.Series) -> pd.DataFrame:
    """The dispatch run behind each price stamp, by the five rules of the plan.

    `same` marks a price row that repeats the one before it in every zone and part. `most` is the
    largest congestion in any zone at that stamp. Returns, for each price stamp, `run` (the cost
    stamp, or none) and `how`: exact, in order, repeat, nothing binding, or why it is not used.
    """
    cs, ps = pd.DatetimeIndex(cost_stamps).unique().sort_values(), pd.DatetimeIndex(price_stamps)
    none = np.datetime64("NaT", "ns")
    runs, hows = np.full(len(ps), none), np.full(len(ps), "", dtype=object)
    stamps = ps.values.astype("datetime64[ns]")
    repeats, load = np.asarray(same, dtype=bool), np.asarray(most, dtype=float)
    shared = ps.isin(cs)
    runs[shared], hows[shared] = stamps[shared], "exact"

    every = cs.union(ps)
    off, anchors = every[~on_grid(every)], _anchors(every)
    first, last = np.datetime64("1900-01-01"), np.datetime64("2200-01-01")
    for slot in np.unique(np.searchsorted(anchors.values, off.values)):
        lo = anchors.values[slot - 1] if slot > 0 else first
        hi = anchors.values[slot] if slot < len(anchors) else last
        costs = cs.values[(cs.values > lo) & (cs.values < hi)]
        at = np.flatnonzero((stamps > lo) & (stamps < hi))
        if not len(at):
            continue
        number = np.cumsum(~repeats[at])
        number -= number[0]
        n_runs = number[-1] + 1
        busy = np.array([load[at][number == i].max() >= NO_COST for i in range(n_runs)])
        if n_runs == len(costs):
            match = dict(zip(range(n_runs), costs))
        elif busy.sum() == len(costs):
            match = dict(zip(np.flatnonzero(busy), costs))
        else:
            runs[at], hows[at] = none, "not clear"
            continue
        runs[at] = [match.get(i, none) for i in number]
        hows[at] = ["in order" if i in match else "nothing binding" for i in number]

    # What is left is on the grid with no cost row of its own.
    for i in np.flatnonzero(hows == ""):
        if load[i] < NO_COST:
            hows[i] = "nothing binding"
        elif i and repeats[i] and hows[i - 1] in ("exact", "in order", "repeat"):
            runs[i], hows[i] = runs[i - 1], "repeat"
        else:
            hows[i] = "no costs listed"
    run = pd.DatetimeIndex(runs)
    return pd.DataFrame({"run": run if ps.tz is None else run.tz_localize("UTC").tz_convert(ps.tz), "how": hows}, index=ps)


def double_runs(lines: pd.DataFrame, keys: list[str]) -> pd.DatetimeIndex:
    """Cost stamps that list the same constraint twice. They hold two runs and are not used."""
    return pd.DatetimeIndex(lines.loc[lines.duplicated(["run_utc"] + keys), "run_utc"].unique())
