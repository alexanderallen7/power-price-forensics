"""A second way to read what each line at its limit added to a price (docs/plan.md, the log of December 29, 2026).

When one limit is the only one with a cost, a location's congestion charge over that cost is the limit's weight there, with
nothing to estimate. Weights are read that way on the days around an event. Their dollars are then taken out, which can leave the
next limit alone. What no other day shows is solved from every other interval of the event and tried on the intervals left out.

Added after the results, when a separate review found that the same files settle some of the events the main method leaves open.
It changes no planned verdict and no count. It needs 5-minute costs, so New York and California have it and SPP does not.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.optimize import lsq_linear

from . import causes, markets, weights

SMALL = 5.0             # dollars a limit has to cost in an interval for its weight to be read there
STEADY = 0.05           # how far apart the 5th and the 95th percentile of its readings may be
ON_DAYS = 3             # days its readings have to fall on
PER_WEIGHT = 4          # intervals the event needs for each weight that only the event shows
PULL = 0.1              # keeps the solution unique when two costs move together


def rows(panel: weights.Panel, days: list[int], zone: int, held: dict[int, np.ndarray] | None = None) -> tuple[pd.DataFrame, np.ndarray, np.ndarray]:
    """The usable intervals of some days: their costs as (interval, constraint, cost), and each interval's charge and day.
    `held` is how much each interval of a day counts, and one that counts for nothing is left out."""
    at, col, cost, charge, day, n = [], [], [], [], [], 0
    for i in days:
        d = panel.days[i]
        keep = np.ones(len(d.stamps), dtype=bool) if held is None else held[i] > 0
        x = d.X[keep]
        a, b = np.nonzero(x)
        at, col, cost = at + [a + n], col + [d.cols[b]], cost + [x[a, b]]
        charge, day, n = charge + [d.Y[keep, zone]], day + [np.full(keep.sum(), i)], n + int(keep.sum())
    whole = lambda parts, kind: np.concatenate(parts) if parts else np.empty(0, dtype=kind)        # noqa: E731
    return (pd.DataFrame({"interval": whole(at, int), "constraint": whole(col, int), "cost": whole(cost, float)}), whole(charge, float), whole(day, int))


def alone(costs: pd.DataFrame, charge: np.ndarray, day: np.ndarray) -> dict[int, float]:
    """The weight of every constraint that can be read from intervals in which it had the only cost left."""
    known, left = {}, charge.astype(float).copy()
    while True:
        single = costs[(costs.groupby("interval")["constraint"].transform("size") == 1) & (costs["cost"].abs() >= SMALL)]
        at = single["interval"].to_numpy()
        seen = pd.DataFrame({"constraint": single["constraint"].to_numpy(), "weight": left[at] / single["cost"].to_numpy(), "day": day[at]}).groupby("constraint")
        read = seen["weight"].quantile([0.05, 0.5, 0.95]).unstack()
        new = read.loc[(seen["day"].nunique() >= ON_DAYS) & (read[0.95] - read[0.05] <= STEADY), 0.5] if len(read) else pd.Series(dtype=float)
        if new.empty:
            return known
        known |= new.to_dict()
        gone = costs[costs["constraint"].isin(new.index)]
        np.subtract.at(left, gone["interval"].to_numpy(), (gone["cost"] * gone["constraint"].map(new)).to_numpy())
        costs = costs.drop(gone.index)


def _solve(X: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Weights between -1 and 1 that come closest to the charge."""
    k = X.shape[1]
    return lsq_linear(np.vstack([X, PULL * np.eye(k)]), np.concatenate([y, np.zeros(k)]), bounds=(-1.0, 1.0)).x


def read(fits: causes.Fits, zone: str, hours: pd.DatetimeIndex) -> dict | None:
    """The congestion of one location over an event's spike hours, by line. None when no interval of those hours can be used.

    `settled` asks for what the bar of Q14 asks for, on intervals the weights were not solved from, and three things more: both
    halves put the same line first, the event has enough intervals for the weights it has to show by itself, and the first line's
    weight was read on other days or the charge can't be matched without it."""
    panel, z, wanted = fits.panel, fits.panel.zones.index(zone), pd.DatetimeIndex(hours)
    days = wanted.tz_convert(markets.MARKETS[fits.market].tz).tz_localize(None).normalize().unique()
    own = [panel.where[d] for d in days if d in panel.where]
    held_in = {i: weights.counted(panel.days[i], wanted, fits.per_hour) for i in own}
    costs, charge, _ = rows(panel, own, z, held_in)
    if not len(charge):
        return None
    share = np.concatenate([h[h > 0] for h in held_in.values()])
    known = alone(*rows(panel, sorted(set().union(*(weights.days_used(panel, d) for d in days)) - set(own)), z))
    cols = np.unique(costs["constraint"])
    X = np.zeros((len(charge), len(cols)))
    X[costs["interval"], np.searchsorted(cols, costs["constraint"])] = costs["cost"]
    line = np.array([causes.split_name(panel.names[c])[0] for c in cols], dtype=object)
    elsewhere, given = np.array([c in known for c in cols], dtype=bool), np.array([known.get(c, 0.0) for c in cols])
    odd, total = np.arange(len(charge)) % 2 == 1, (X * share[:, None]).sum(axis=0) / fits.per_hour

    def solved(at: np.ndarray, use: np.ndarray) -> np.ndarray:
        w = np.where(use, given, 0.0)
        free = use & ~elsewhere
        if free.any():
            w[free] = _solve(X[at][:, free], charge[at] - X[at] @ w)
        return w

    def tried(use: np.ndarray) -> tuple[list[np.ndarray], dict]:
        """The weights from each half, and how well they give the other half's charge."""
        halves = [solved(odd, use), solved(~odd, use)]
        guess = np.where(odd, X @ halves[1], X @ halves[0])
        held = float((guess * share).sum()) / fits.per_hour
        return halves, {"held": held, "r2": weights.score(charge[:, None], guess[:, None])["r2"], "close": abs(held - paid) <= causes.WITHIN * abs(paid)}

    def by_line(w: np.ndarray) -> pd.Series:
        return pd.Series(w * total, index=line, dtype=float).groupby(level=0).sum().sort_values(ascending=False, kind="stable")

    paid, everything = float((charge * share).sum()) / fits.per_hour, np.ones(len(cols), dtype=bool)
    halves, got = tried(everything)
    dollars, off = by_line(solved(np.ones(len(charge), dtype=bool), everything)), {x: bool(elsewhere[line == x].all()) for x in set(line)}
    top = dollars.index[0] if len(dollars) else None
    _, less = tried(line != top)
    checks = {"fit": got["r2"] >= causes.MIN_R2, "close": got["close"], "top": top is not None and dollars.iloc[0] >= causes.TOP_SHARE * paid,
              "same": top is not None and all(by_line(w).index[0] == top for w in halves), "enough": len(charge) >= PER_WEIGHT * int((~elsewhere).sum()),
              "paired": share.sum() >= causes.MIN_PAIRED * len(wanted) * fits.per_hour,
              "needed": top is not None and (off[top] or not (less["r2"] >= causes.MIN_R2 and less["close"]))}
    return {"lines": [{"line": x, "dollars": float(v), "read": off[x]} for x, v in dollars.items()], "charge": paid, "held": got["held"], "r2": got["r2"],
            "n": len(charge), "unknown": int((~elsewhere).sum()), "fails": [k for k, ok in checks.items() if not ok], "settled": all(checks.values())}
