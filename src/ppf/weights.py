"""How much each line at its limit adds to a location's price (docs/plan.md, Q14).

A location's congestion charge is a sum over the lines at their limit: each line's cost times a
weight that belongs to the line and the location. Operators publish the charge and the costs. The
weights are estimated here by ridge regression with no intercept, on days other than the one being
explained.

Everything a fit needs from a day is a small matrix of sums, so a day can be hidden, added or
counted twice without going back to its intervals. That is what makes one fit per day, several
kinds of hiding and a thousand resamples affordable.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

PENALTIES = (1, 5, 10, 50, 100, 500, 1000, 5000)
MIN_INTERVALS = 6           # a constraint with a cost in fewer intervals of the window is too rare to weigh
WINDOW = 45                 # days on each side of the day explained
WEEK = 3                    # days on each side that are hidden as well, in the stricter fit
FORWARD = 90                # days before the day, in the fit that sees nothing later
TOGETHER = 0.95             # constraints whose costs correlate this closely are one entry
RESAMPLES = 1000
SEED = 20261228
HOUR = np.timedelta64(3600, "s")


@dataclass
class Day:
    """One operating day: congestion at every location and the lines at their limit, by interval."""
    day: pd.Timestamp
    stamps: pd.DatetimeIndex
    Y: np.ndarray                   # intervals x locations
    cols: np.ndarray                # which constraints had a cost that day
    X: np.ndarray                   # intervals x those constraints
    until: np.ndarray | None = None         # when each interval ended, in a market where they are not all as long
    G: np.ndarray = field(init=False)       # X'X
    C: np.ndarray = field(init=False)       # X'Y
    count: np.ndarray = field(init=False)   # intervals with a cost, by constraint
    total: np.ndarray = field(init=False)   # summed cost, by constraint

    def __post_init__(self):
        self.G, self.C = self.X.T @ self.X, self.X.T @ self.Y
        self.count, self.total = (self.X != 0).sum(axis=0), self.X.sum(axis=0)


@dataclass
class Panel:
    zones: list[str]
    names: pd.Index                 # one label per constraint
    days: list[Day]

    def __post_init__(self):
        self.where = {d.day: i for i, d in enumerate(self.days)}

    def between(self, first: pd.Timestamp, last: pd.Timestamp) -> list[int]:
        """Positions of the held days from `first` through `last`."""
        n = (last - first).days + 1
        return [self.where[d] for d in (first + pd.Timedelta(days=i) for i in range(n)) if d in self.where]


def one_spelling(names: pd.Series) -> pd.Series:
    """Constraints whose names differ only in spaces, punctuation or case are one. Each gets the spelling its operator used the most."""
    spelled = names.value_counts().index.to_series()
    key = spelled.str.upper().str.replace(r"[^A-Z0-9|]+", "", regex=True)
    if key.is_unique:
        return names
    return names.map(key.map(pd.Series(spelled.to_numpy(), index=key.to_numpy()).groupby(level=0, sort=False).first()))


def build_panel(congestion: pd.DataFrame, costs: pd.DataFrame, local_day: pd.Series) -> Panel:
    """`congestion`: interval by location, only intervals that can be used. `costs`: rows of
    (stamp, constraint, cost), nonzero only. `local_day`: the operating day of each interval. When the
    intervals are not all as long, `congestion` also has the end of each one, as `until_utc`."""
    until = None if "until_utc" not in congestion else pd.DatetimeIndex(congestion["until_utc"]).as_unit("ns").values
    congestion = congestion.drop(columns="until_utc", errors="ignore")
    costs = costs.assign(constraint=one_spelling(costs["constraint"]))
    names = pd.Index(sorted(costs["constraint"].unique()))
    pos = congestion.index.get_indexer(costs["stamp"])
    keep = pos >= 0
    rows = pd.DataFrame({"row": pos[keep], "col": names.get_indexer(costs["constraint"])[keep],
                         "cost": costs["cost"].to_numpy(dtype=np.float64)[keep]})
    values = congestion.to_numpy(dtype=np.float64)
    day_of = pd.DatetimeIndex(local_day)
    rows["day"] = day_of[rows["row"]]
    by_day = dict(tuple(rows.groupby("day", sort=True)))
    days = []
    for day, at in pd.Series(np.arange(len(values))).groupby(day_of, sort=True):
        at = at.to_numpy()
        mine = by_day.get(day)
        if mine is None:
            cols, X = np.empty(0, dtype=int), np.zeros((len(at), 0))
        else:
            cols, inverse = np.unique(mine["col"], return_inverse=True)
            X = np.zeros((len(at), len(cols)))
            np.add.at(X, (np.searchsorted(at, mine["row"]), inverse), mine["cost"])         # two spellings can share an interval
        days.append(Day(pd.Timestamp(day), congestion.index[at], values[at], cols, X, None if until is None else until[at]))
    return Panel(list(congestion.columns), names, days)


def counted(day: Day, hours: pd.DatetimeIndex, per_hour: float) -> np.ndarray:
    """How much each of a day's intervals counts in these hours, in intervals of the market's usual length. Where all are
    as long, one counts once in its own hour. One with an end of its own counts by how long it was in force in them."""
    if day.until is None:
        return np.isin(day.stamps.floor("h"), hours).astype(float)
    first = pd.DatetimeIndex(hours).as_unit("ns").values[None, :]
    inside = np.minimum(day.until[:, None], first + HOUR) - np.maximum(day.stamps.as_unit("ns").values[:, None], first)
    return np.clip(inside / HOUR, 0, None).sum(axis=1) * per_hour


@dataclass
class Fit:
    cols: np.ndarray                # constraints the fit weighs
    W: np.ndarray                   # constraints x locations
    used: list[int]                 # positions of the days it was fit on

    def on(self, day: Day) -> np.ndarray:
        """Weights of the day's constraints, zero for one the fit does not know."""
        out = np.zeros((len(day.cols), self.W.shape[1]))
        if len(self.cols) and len(day.cols):
            at = np.searchsorted(self.cols, day.cols)
            at = np.minimum(at, len(self.cols) - 1)
            known = self.cols[at] == day.cols
            out[known] = self.W[at[known]]
        return out

    def knows(self, day: Day) -> np.ndarray:
        return np.isin(day.cols, self.cols)

    def predict(self, day: Day) -> np.ndarray:
        return day.X @ self.on(day)


def _sums(panel: Panel, used: list[int], times: np.ndarray | None = None):
    """Summed matrices over the used days, on the constraints seen often enough."""
    days = [panel.days[i] for i in used]
    seen = np.zeros(len(panel.names), dtype=np.int64)
    for d in days:
        seen[d.cols] += d.count
    cols = np.flatnonzero(seen >= MIN_INTERVALS)
    place = np.full(len(panel.names), -1)
    place[cols] = np.arange(len(cols))
    G, C = np.zeros((len(cols), len(cols))), np.zeros((len(cols), len(panel.zones)))
    for n, d in enumerate(days):
        at = place[d.cols]
        ok = at >= 0
        if ok.any():
            k = 1.0 if times is None else times[n]
            G[np.ix_(at[ok], at[ok])] += k * d.G[np.ix_(ok, ok)]
            C[at[ok]] += k * d.C[ok]
    return cols, G, C


def fit(panel: Panel, used: list[int], penalty: float) -> Fit:
    cols, G, C = _sums(panel, used)
    W = np.linalg.solve(G + penalty * np.eye(len(cols)), C) if len(cols) else np.zeros((0, len(panel.zones)))
    return Fit(cols, W, list(used))


def days_used(panel: Panel, day: pd.Timestamp, kind: str = "main", window: int = WINDOW) -> list[int]:
    """The days one of the plan's three fits is allowed to see when it explains `day`."""
    day = pd.Timestamp(day)
    step = lambda n: day + pd.Timedelta(days=n)
    if kind == "main":
        return panel.between(step(-window), step(-1)) + panel.between(step(1), step(window))
    if kind == "week":
        return panel.between(step(-window), step(-WEEK - 1)) + panel.between(step(WEEK + 1), step(window))
    if kind == "forward":
        return panel.between(step(-FORWARD), step(-1))
    raise KeyError(kind)


def predictions(panel: Panel, penalty: float, kind: str = "main", window: int = WINDOW,
                first: pd.Timestamp | None = None, last: pd.Timestamp | None = None) -> list[np.ndarray | None]:
    """Every held day's congestion as predicted by its own fit, in the order of the days."""
    out = []
    for d in panel.days:
        if (first is not None and d.day < pd.Timestamp(first)) or (last is not None and d.day > pd.Timestamp(last)):
            out.append(None)
            continue
        used = days_used(panel, d.day, kind, window)
        out.append(fit(panel, used, penalty).predict(d) if used else np.zeros_like(d.Y))
    return out


def score(actual: np.ndarray, predicted: np.ndarray) -> dict:
    """R-squared, mean absolute error and the share of congestion dollars accounted for."""
    actual, predicted = np.asarray(actual, dtype=float), np.asarray(predicted, dtype=float)
    miss = actual - predicted
    spread = ((actual - actual.mean(axis=0)) ** 2).sum()
    dollars = np.abs(actual).sum()
    return {"n": int(len(actual)), "r2": float(1 - (miss ** 2).sum() / spread) if spread > 0 else float("nan"),
            "mae": float(np.abs(miss).mean()), "share": float(1 - np.abs(miss).sum() / dollars) if dollars > 0 else float("nan")}


def pick_penalty(panel: Panel, first: pd.Timestamp, last: pd.Timestamp,
                 choices: tuple[float, ...] = PENALTIES) -> tuple[float, pd.DataFrame]:
    """The penalty with the lowest mean absolute error in the main fit over the days given."""
    rows = []
    for penalty in choices:
        preds = predictions(panel, penalty, "main", first=first, last=last)
        held = [(d.Y, p) for d, p in zip(panel.days, preds) if p is not None]
        rows.append({"penalty": penalty, **score(np.vstack([y for y, _ in held]), np.vstack([p for _, p in held]))})
    table = pd.DataFrame(rows)
    return float(table.loc[table["mae"].idxmin(), "penalty"]), table


def together(panel: Panel, fitted: Fit, level: float = TOGETHER) -> list[np.ndarray]:
    """Groups of constraints whose costs move together over the fit's days, as positions in `fitted.cols`.
    A fit cannot tell the members of a group apart."""
    n = sum(len(panel.days[i].stamps) for i in fitted.used)
    k = len(fitted.cols)
    if not k:
        return []
    cols, G, _ = _sums(panel, fitted.used)
    total = np.zeros(len(panel.names))
    for i in fitted.used:
        total[panel.days[i].cols] += panel.days[i].total
    mean = total[cols] / n
    cov = G / n - np.outer(mean, mean)
    sd = np.sqrt(np.clip(np.diag(cov), 1e-12, None))
    close = np.abs(cov / np.outer(sd, sd)) >= level
    group = np.arange(k)
    for i, j in zip(*np.where(np.triu(close, 1))):
        a, b = group[i], group[j]
        if a != b:
            group[group == b] = a
    return [np.flatnonzero(group == g) for g in np.unique(group)]


def draws(m: int, n: int = RESAMPLES, seed: int = SEED) -> np.ndarray:
    """How often each of `m` days is picked when `m` days are drawn with replacement, `n` times."""
    if not m:
        return np.zeros((n, 0))
    return np.random.default_rng(seed).multinomial(m, np.full(m, 1 / m), size=n).astype(float)


def resampled(panel: Panel, fitted: Fit, zone: int, penalty: float, n: int = RESAMPLES, seed: int = SEED,
              only: np.ndarray | None = None, times: np.ndarray | None = None) -> np.ndarray:
    """Weights at one location with the fit's days drawn again, whole, `n` times. Draws x constraints.
    `times` gives the draws when several fits have to share them, one column for each of the fit's days."""
    k, m = len(fitted.cols), len(fitted.used)
    times = draws(m, n, seed) if times is None else times
    n = len(times)
    if not k:
        return np.zeros((n, 0))
    place = np.full(len(panel.names), -1)
    place[fitted.cols] = np.arange(k)
    G, C = np.zeros((m, k, k)), np.zeros((m, k))
    for row, i in enumerate(fitted.used):
        d = panel.days[i]
        at = place[d.cols]
        ok = at >= 0
        G[row][np.ix_(at[ok], at[ok])] = d.G[np.ix_(ok, ok)]
        C[row][at[ok]] = d.C[ok, zone]
    flat, ridge = G.reshape(m, k * k), penalty * np.eye(k)
    out = np.empty((n, k))
    for start in range(0, n, 100):
        block = times[start:start + 100]
        out[start:start + 100] = np.linalg.solve((block @ flat).reshape(-1, k, k) + ridge, (block @ C)[..., None])[..., 0]
    return out if only is None else out[:, only]
