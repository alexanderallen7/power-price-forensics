"""The paper trading test (docs/plan.md, Q10).

One-hour virtual positions sized from the model's predicted premium (real-time minus day-ahead).
Every rule is in `Rules` and was fixed in the plan before anything here ran. The shuffle test
reassigns each location's daily signals to random days and runs the same rules, which keeps the
mix of buys and sells and removes only the timing.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import features, markets, model, store
from .results import Results, fmt_int, fmt_num, fmt_pct, fmt_usd

SHUFFLES = 1000
SHUFFLE_SEED = 20261221
SHUFFLE_CHUNK = 50
COST_CHECKS = (0.50, 2.50)
SORT = ["local_date", "market", "ts_utc", "zone"]


@dataclass(frozen=True)
class Rules:
    cost: float = 1.00            # $/MWh on every trade
    min_edge: float = 2.00        # predicted premium minus cost needed to trade
    kelly: float = 0.25
    cap_location: float = 25.0    # MWh per location-hour
    cap_market: float = 50.0      # MWh per market-hour across locations
    bankroll: float = 100_000.0
    sd_floor: float = 5.0
    var_days: int = 60
    var_min_days: int = 30
    lag_days: int = 2             # sizing sees the bankroll and the variance as of the end of D-2


def trailing_sd(market: str, hourly: pd.DataFrame, rules: Rules = Rules()) -> pd.DataFrame:
    """Standard deviation of each location's hourly premium over the `var_days` days ending
    `lag_days` back, floored. Missing when too few of those days have data."""
    hourly = hourly.reset_index(drop=True)
    grid = features.make_grid(market, hourly)
    prem = grid.cube(hourly["prem"], np.zeros(len(hourly)))
    sd = features.lag(features.pooled_sd(prem, rules.var_days, rules.var_min_days), rules.lag_days).v
    sd = np.where(np.isnan(sd), np.nan, np.maximum(sd, rules.sd_floor))
    zi, ti = np.meshgrid(np.arange(len(grid.zones)), np.arange(len(grid.days)), indexing="ij")
    return pd.DataFrame({"zone": np.asarray(grid.zones)[zi.ravel()], "local_date": grid.days[ti.ravel()],
                         "sd": sd.ravel()})


class Book:
    """Location-hours laid out for the simulation.

    Rows need market, zone, ts_utc, local_date, local_hour, prem (what happened), signal (the
    predicted premium) and sd (for sizing). They are sorted by day, market, hour and location so
    that a day, a market within a day and a market-hour are each one run of rows.
    """

    def __init__(self, rows: pd.DataFrame):
        rows = rows.sort_values(SORT, kind="stable").reset_index(drop=True)
        self.rows = rows
        self.prem = rows["prem"].to_numpy(dtype=float)
        self.signal = rows["signal"].to_numpy(dtype=float)
        self.var = rows["sd"].to_numpy(dtype=float) ** 2
        self.tradable = ~np.isnan(self.prem) & ~np.isnan(self.var) & (self.var > 0)

        dates = pd.DatetimeIndex(rows["local_date"])
        self.days = pd.date_range(dates.min(), dates.max(), freq="D")
        self.day_of_row = self.days.get_indexer(dates)
        self.day_lo = np.searchsorted(self.day_of_row, np.arange(len(self.days)), side="left")
        self.day_hi = np.searchsorted(self.day_of_row, np.arange(len(self.days)), side="right")

        self.markets = [m for m in markets.ORDER if m in set(rows["market"])] + sorted(
            set(rows["market"]) - set(markets.ORDER))
        self.market_of_row = pd.Index(self.markets).get_indexer(rows["market"])
        stamp = rows["ts_utc"].astype("int64").to_numpy()
        new_block = np.r_[True, (np.diff(self.day_of_row) != 0) | (np.diff(self.market_of_row) != 0)]
        new_group = new_block | np.r_[True, np.diff(stamp) != 0]
        self.block_start = np.flatnonzero(new_block)       # a market within a day
        self.group_start = np.flatnonzero(new_group)       # a market-hour

        # for the shuffle: every (location, day) is a cell holding that day's signal by local hour
        key = rows["market"].astype(str) + "|" + rows["zone"].astype(str)
        self.zones = list(pd.unique(key.sort_values(kind="stable")))
        zone_of_row = pd.Index(self.zones).get_indexer(key)
        pair = pd.MultiIndex.from_arrays([zone_of_row, self.day_of_row])
        cells = pair.unique().sort_values()
        self.cell_of_row = cells.get_indexer(pair)
        self.n_cells = len(cells)
        self.cell_start = np.searchsorted(cells.get_level_values(0), np.arange(len(self.zones) + 1))
        self.hour_of_row = rows["local_hour"].to_numpy()
        total, count = np.zeros((self.n_cells, 24)), np.zeros((self.n_cells, 24))
        ok = ~np.isnan(self.signal)
        np.add.at(total, (self.cell_of_row[ok], self.hour_of_row[ok]), self.signal[ok])
        np.add.at(count, (self.cell_of_row[ok], self.hour_of_row[ok]), 1.0)
        self.signal_cells = np.where(count > 0, total / np.maximum(count, 1), np.nan)

    def permutations(self, k: int, rng: np.random.Generator) -> np.ndarray:
        """`k` reassignments of days: each location's cells permuted among themselves."""
        out = np.empty((k, self.n_cells), dtype=np.int64)
        for z in range(len(self.zones)):
            block = np.arange(self.cell_start[z], self.cell_start[z + 1])
            out[:, block] = rng.permuted(np.tile(block, (k, 1)), axis=1)
        return out

    def shuffled_signal(self, perm: np.ndarray, lo: int, hi: int) -> np.ndarray:
        """Rows lo to hi under each permutation: hour h of a day gets hour h of its donor day."""
        return self.signal_cells[perm[:, self.cell_of_row[lo:hi]], self.hour_of_row[lo:hi][None, :]]


@dataclass
class Result:
    daily: np.ndarray            # (runs, days) profit
    day_trades: np.ndarray       # (runs, days) trades placed
    trades: np.ndarray           # (runs,)
    wins: np.ndarray
    mwh_total: np.ndarray
    market_profit: np.ndarray    # (runs, markets)
    stopped: np.ndarray          # the bankroll reached zero and trading ended
    mwh: np.ndarray | None = None            # (1, rows), kept for a single run only
    profit_rows: np.ndarray | None = None


def simulate(book: Book, rules: Rules = Rules(), perm: np.ndarray | None = None) -> Result:
    """Run the rules once on the book's own signal, or once per row of `perm` on shuffled ones."""
    k = 1 if perm is None else len(perm)
    n_days, n_rows = len(book.days), len(book.rows)
    daily, day_trades = np.zeros((k, n_days)), np.zeros((k, n_days), dtype=np.int64)
    trades, wins = np.zeros(k, dtype=np.int64), np.zeros(k, dtype=np.int64)
    mwh_total, market_profit = np.zeros(k), np.zeros((k, len(book.markets)))
    keep = perm is None
    mwh = np.zeros((1, n_rows)) if keep else None
    profit_rows = np.zeros((1, n_rows)) if keep else None
    banked, alive = np.zeros(k), np.ones(k, dtype=bool)

    for d in range(n_days):
        if d >= rules.lag_days:
            banked += daily[:, d - rules.lag_days]
        bank = rules.bankroll + banked
        alive &= bank > 0
        lo, hi = book.day_lo[d], book.day_hi[d]
        if lo == hi or not alive.any():
            continue
        signal = book.signal[None, lo:hi] if perm is None else book.shuffled_signal(perm, lo, hi)
        edge = np.abs(signal) - rules.cost
        with np.errstate(invalid="ignore"):
            go = (edge >= rules.min_edge) & book.tradable[None, lo:hi] & alive[:, None]
            size = rules.kelly * bank[:, None] * edge / book.var[None, lo:hi]
        size = np.where(go, np.minimum(size, rules.cap_location), 0.0)

        g_lo, g_hi = np.searchsorted(book.group_start, [lo, hi])
        starts = book.group_start[g_lo:g_hi] - lo
        totals = np.add.reduceat(size, starts, axis=1)
        scale = np.where(totals > rules.cap_market, rules.cap_market / np.where(totals > 0, totals, 1.0), 1.0)
        size = size * np.repeat(scale, np.diff(np.r_[starts, hi - lo]), axis=1)

        gain = np.where(size > 0, np.sign(signal) * book.prem[None, lo:hi] - rules.cost, 0.0)
        pnl = size * gain
        daily[:, d] = pnl.sum(axis=1)
        placed = size > 0
        day_trades[:, d] = placed.sum(axis=1)
        trades += day_trades[:, d]
        wins += (placed & (pnl > 0)).sum(axis=1)
        mwh_total += size.sum(axis=1)
        b_lo, b_hi = np.searchsorted(book.block_start, [lo, hi])
        blocks = book.block_start[b_lo:b_hi]
        market_profit[:, book.market_of_row[blocks]] += np.add.reduceat(pnl, blocks - lo, axis=1)
        if keep:
            mwh[0, lo:hi], profit_rows[0, lo:hi] = size[0], pnl[0]
    return Result(daily, day_trades, trades, wins, mwh_total, market_profit, ~alive, mwh, profit_rows)


def sharpe(daily: np.ndarray) -> float:
    """Mean daily profit over its standard deviation, times the square root of 365."""
    sd = daily.std(ddof=1) if len(daily) > 1 else 0.0
    return float(daily.mean() / sd * np.sqrt(365)) if sd > 0 else float("nan")


def drawdown(daily: np.ndarray, start: float) -> tuple[float, float]:
    """Worst fall from a peak, in dollars and as a share of that peak."""
    path = start + np.cumsum(daily)
    peak = np.maximum.accumulate(np.r_[start, path])[1:]
    fall = peak - path
    share = np.where(peak > 0, fall / np.where(peak > 0, peak, 1.0), 0.0)
    return float(fall.max(initial=0.0)), float(share.max(initial=0.0))


def summary(book: Book, res: Result, rules: Rules = Rules(), run: int = 0) -> dict:
    daily = res.daily[run]
    trades, mwh = int(res.trades[run]), float(res.mwh_total[run])
    fall, share = drawdown(daily, rules.bankroll)
    return {
        "profit": float(daily.sum()),
        "trades": trades,
        "mwh": mwh,
        "hit_rate": float(res.wins[run] / trades) if trades else float("nan"),
        "profit_per_mwh": float(daily.sum() / mwh) if mwh else float("nan"),
        "days": int(len(daily)),
        "days_traded": int((res.day_trades[run] > 0).sum()),
        "sharpe": sharpe(daily),
        "drawdown": fall,
        "drawdown_pct": share,
        "end_bankroll": float(rules.bankroll + daily.sum()),
        "stopped": bool(res.stopped[run]),
    }


def market_daily(book: Book, res: Result) -> pd.DataFrame:
    """Profit by market and day for a single run."""
    frame = pd.DataFrame({"market": book.rows["market"].to_numpy(), "local_date": book.rows["local_date"].to_numpy(),
                          "profit": res.profit_rows[0], "mwh": res.mwh[0]})
    frame["trades"] = (frame["mwh"] > 0).astype(int)
    frame["wins"] = ((frame["mwh"] > 0) & (frame["profit"] > 0)).astype(int)
    return frame.groupby(["market", "local_date"], as_index=False, sort=True)[["profit", "mwh", "trades", "wins"]].sum()


def summary_by_market(book: Book, res: Result) -> pd.DataFrame:
    by_day = market_daily(book, res)
    rows = []
    for market in book.markets:
        part = by_day[by_day["market"] == market]
        span = pd.date_range(part["local_date"].min(), part["local_date"].max(), freq="D")
        daily = part.set_index("local_date")["profit"].reindex(span, fill_value=0.0).to_numpy()
        trades, mwh = int(part["trades"].sum()), float(part["mwh"].sum())
        rows.append({"market": market, "profit": float(daily.sum()), "trades": trades, "mwh": mwh,
                     "hit_rate": float(part["wins"].sum() / trades) if trades else float("nan"),
                     "profit_per_mwh": float(daily.sum() / mwh) if mwh else float("nan"),
                     "sharpe": sharpe(daily), "drawdown": drawdown(daily, 0.0)[0], "days": int(len(span))})
    return pd.DataFrame(rows)


def shuffle_test(book: Book, rules: Rules = Rules(), n: int = SHUFFLES, seed: int = SHUFFLE_SEED,
                 chunk: int = SHUFFLE_CHUNK, real: Result | None = None) -> dict:
    """The same rules on `n` reassignments of each location's daily signals.

    The rule is called profitable only if its profit is positive and above the 95th percentile
    of the shuffled runs.
    """
    real = real or simulate(book, rules)
    rng = np.random.default_rng(seed)
    profits, by_market = [], []
    for start in range(0, n, chunk):
        res = simulate(book, rules, book.permutations(min(chunk, n - start), rng))
        profits.append(res.daily.sum(axis=1))
        by_market.append(res.market_profit)
    profits, by_market = np.concatenate(profits), np.vstack(by_market)
    profit = float(real.daily[0].sum())
    p95 = float(np.quantile(profits, 0.95))
    return {
        "profits": profits,
        "by_market": by_market,
        "profit": profit,
        "percentile": float((profits < profit).mean()),
        "market_percentile": (by_market < real.market_profit[0][None, :]).mean(axis=0),
        "p95": p95,
        "median": float(np.median(profits)),
        "profitable": bool(profit > 0 and profit > p95),
    }


def make_book(preds: dict[str, pd.DataFrame], hourly: dict[str, pd.DataFrame], rules: Rules = Rules()) -> Book:
    """Test-month forecasts for each market, joined to the variance the sizing rule uses."""
    frames = []
    for market, p in preds.items():
        sd = trailing_sd(market, hourly[market], rules)
        part = p[features.KEYS + ["prem", "prem_mean"]].merge(sd, on=["zone", "local_date"], how="left")
        part = part.rename(columns={"prem_mean": "signal"})
        part.insert(0, "market", market)
        frames.append(part)
    return Book(pd.concat(frames, ignore_index=True))
