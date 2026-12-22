"""The paper trading test (docs/plan.md, Q10).

One-hour virtual positions sized from the model's predicted premium (real-time minus day-ahead).
Every rule is in `Rules` and was fixed in the plan before anything here ran. The shuffle test
reassigns each location's daily signals to random days and runs the same rules, which keeps the
mix of buys and sells and removes only the timing.

`RUN2` is a second set of sizing rules, added after the planned run's result (docs/plan.md,
section 9): a fixed share of the bankroll at risk each day and a cap on the energy traded.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
import pandas as pd

from . import config, features, markets, model, spreads, store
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
    flat_mwh: float | None = None   # if set: this size on every trade, no bankroll, no caps, no stop
    risk_share: float | None = None     # if set: each day's positions risk this share of the bankroll in total
    exposure_cap: float | None = None   # with risk_share: day-ahead value traded in a day, as a share of the bankroll


RUN2 = Rules(risk_share=0.01, exposure_cap=1.0)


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
    predicted premium) and sd (for sizing). The second run also needs da, the day-ahead price.
    They are sorted by day, market, hour and location so
    that a day, a market within a day and a market-hour are each one run of rows.
    """

    def __init__(self, rows: pd.DataFrame):
        rows = rows.sort_values(SORT, kind="stable").reset_index(drop=True)
        self.rows = rows
        self.prem = rows["prem"].to_numpy(dtype=float)
        self.signal = rows["signal"].to_numpy(dtype=float)
        self.var = rows["sd"].to_numpy(dtype=float) ** 2
        self.sd = rows["sd"].to_numpy(dtype=float)
        self.da_size = np.abs(rows["da"].to_numpy(dtype=float))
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
        self.cell_day = np.asarray(cells.get_level_values(1))
        self.zone_market = np.array([name.split("|")[0] for name in self.zones])
        self.hour_of_row = rows["local_hour"].to_numpy()
        total, count = np.zeros((self.n_cells, 24)), np.zeros((self.n_cells, 24))
        ok = ~np.isnan(self.signal)
        np.add.at(total, (self.cell_of_row[ok], self.hour_of_row[ok]), self.signal[ok])
        np.add.at(count, (self.cell_of_row[ok], self.hour_of_row[ok]), 1.0)
        cells_signal = np.where(count > 0, total / np.maximum(count, 1), np.nan)
        self.signal_cells = np.vstack([cells_signal, np.full((1, 24), np.nan)])      # the last row is "no forecast"

    def permutations(self, k: int, rng: np.random.Generator, together: bool = False) -> np.ndarray:
        """`k` reassignments of days. Each location's days are permuted among themselves; with
        `together`, every location in a market is given the same donor day, which keeps the way a
        market's locations move with each other. A location with no forecast on its donor day
        sits that day out."""
        out = np.empty((k, self.n_cells), dtype=np.int64)
        if not together:
            for z in range(len(self.zones)):
                block = np.arange(self.cell_start[z], self.cell_start[z + 1])
                out[:, block] = rng.permuted(np.tile(block, (k, 1)), axis=1)
            return out
        for market in pd.unique(self.zone_market):
            zones = np.flatnonzero(self.zone_market == market)
            days = np.unique(np.concatenate([self.cell_day[self.cell_start[z]:self.cell_start[z + 1]] for z in zones]))
            donor = rng.permuted(np.tile(np.arange(len(days)), (k, 1)), axis=1)      # position of each day's donor day
            for z in zones:
                block = np.arange(self.cell_start[z], self.cell_start[z + 1])
                where = np.searchsorted(days, self.cell_day[block])
                cell_at = np.full(len(days), self.n_cells, dtype=np.int64)
                cell_at[where] = block
                out[:, block] = cell_at[donor[:, where]]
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

    flat = rules.flat_mwh is not None
    for d in range(n_days):
        if d >= rules.lag_days:
            banked += daily[:, d - rules.lag_days]
        bank = rules.bankroll + banked
        if not flat:
            alive &= bank > 0
        lo, hi = book.day_lo[d], book.day_hi[d]
        if lo == hi or not alive.any():
            continue
        signal = book.signal[None, lo:hi] if perm is None else book.shuffled_signal(perm, lo, hi)
        edge = np.abs(signal) - rules.cost
        with np.errstate(invalid="ignore"):
            go = (edge >= rules.min_edge) & book.tradable[None, lo:hi] & alive[:, None]
            size = rules.kelly * bank[:, None] * edge / book.var[None, lo:hi]
        if flat:
            size = np.where(go, rules.flat_mwh, 0.0)
        elif rules.risk_share is not None:
            size = _risk_sizes(book, rules, go, edge, bank, lo, hi)
        else:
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


def _risk_sizes(book: Book, rules: Rules, go: np.ndarray, edge: np.ndarray, bank: np.ndarray, lo: int, hi: int) -> np.ndarray:
    """The second run's sizes for one day. The day's risk, MWh times each location's standard
    deviation summed over its trades, is `risk_share` of the bankroll, split in proportion to edge
    over variance. The day-ahead value of the energy traded is held to `exposure_cap` of the
    bankroll by scaling every position down together."""
    with np.errstate(invalid="ignore", divide="ignore"):
        weight = np.where(go, edge / book.var[None, lo:hi], 0.0)
        risk = (weight * np.where(go, book.sd[None, lo:hi], 0.0)).sum(axis=1)
        size = weight * np.where(risk > 0, rules.risk_share * bank / np.where(risk > 0, risk, 1.0), 0.0)[:, None]
        if rules.exposure_cap is not None:
            value = (size * np.where(go, book.da_size[None, lo:hi], 0.0)).sum(axis=1)
            most = rules.exposure_cap * bank
            size = size * np.where(value > most, most / np.where(value > 0, value, 1.0), 1.0)[:, None]
    return size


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
    start = 0.0 if rules.flat_mwh is not None else rules.bankroll
    fall, share = drawdown(daily, start)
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
        "end_bankroll": float(start + daily.sum()),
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
                 chunk: int = SHUFFLE_CHUNK, real: Result | None = None, together: bool = False) -> dict:
    """The same rules on `n` reassignments of each location's daily signals, or with `together`
    of each market's.

    The rule is called profitable only if its profit is positive and above the 95th percentile
    of the shuffled runs.
    """
    real = real or simulate(book, rules)
    rng = np.random.default_rng(seed)
    paths, by_market, stopped = [], [], []
    for start in range(0, n, chunk):
        res = simulate(book, rules, book.permutations(min(chunk, n - start), rng, together=together))
        paths.append(np.cumsum(res.daily, axis=1))
        by_market.append(res.market_profit)
        stopped.extend(res.stopped.tolist())
    paths, by_market = np.vstack(paths), np.vstack(by_market)
    profits = paths[:, -1].copy()
    profit = float(real.daily[0].sum())
    band = np.quantile(paths, [1 - PASS_SHARE, 0.50, PASS_SHARE], axis=0)      # cumulative profit by day
    p95 = float(band[2, -1])
    return {
        "profits": profits,
        "stopped": float(np.mean(stopped)),
        "by_market": by_market,
        "band": band,
        "profit": profit,
        "percentile": float((profits < profit).mean()),
        "beaten_by": int((profits >= profit).sum()),
        "market_percentile": (by_market < real.market_profit[0][None, :]).mean(axis=0),
        "p05": float(band[0, -1]),
        "p95": p95,
        "median": float(band[1, -1]),
        "profitable": bool(profit > 0 and profit > p95),
        "lost_all": float((profits <= -rules.bankroll).mean()),
    }


def make_book(preds: dict[str, pd.DataFrame], hourly: dict[str, pd.DataFrame], rules: Rules = Rules()) -> Book:
    """Test-month forecasts for each market, joined to the variance the sizing rule uses."""
    frames = []
    for market, p in preds.items():
        sd = trailing_sd(market, hourly[market], rules)
        part = p[features.KEYS + ["da", "prem", "prem_mean"]].merge(sd, on=["zone", "local_date"], how="left")
        part = part.rename(columns={"prem_mean": "signal"})
        part.insert(0, "market", market)
        frames.append(part)
    return Book(pd.concat(frames, ignore_index=True))


# ---------------------------------------------------------------------------------------------
# The study: one run of the rules, the two cost checks and the shuffles
# ---------------------------------------------------------------------------------------------

TRIPWIRE_SHARPE = 3.0      # a Sharpe ratio above this is audited as a bug
PASS_SHARE = 0.95          # the real run must finish above this share of the shuffled runs
SIDES = {"long": "bought day-ahead and sold real time", "short": "sold day-ahead and bought back in real time"}


def side_summary(book: Book, res: Result) -> dict:
    size, pnl = res.mwh[0], res.profit_rows[0]
    out = {}
    for name, picked in (("long", (size > 0) & (book.signal > 0)), ("short", (size > 0) & (book.signal < 0))):
        trades = int(picked.sum())
        mwh, profit = float(size[picked].sum()), float(pnl[picked].sum())
        out[name] = {"trades": trades, "mwh": mwh, "profit": profit,
                     "hit_rate": float((pnl[picked] > 0).mean()) if trades else float("nan"),
                     "profit_per_mwh": profit / mwh if mwh else float("nan")}
    return out


def study(preds: dict[str, pd.DataFrame], hourly: dict[str, pd.DataFrame], rules: Rules = Rules(),
          shuffles: int = SHUFFLES, seed: int = SHUFFLE_SEED) -> dict:
    """Everything the trading page reports, from stored forecasts and prices."""
    hourly = {m: (h if "prem" in h else h.assign(prem=h["rt"] - h["da"])) for m, h in hourly.items()}
    return study_book(make_book(preds, hourly, rules), rules, shuffles, seed)


def study_book(book: Book, rules: Rules = Rules(), shuffles: int = SHUFFLES, seed: int = SHUFFLE_SEED) -> dict:
    """The study for location-hours that are already laid out."""
    res = simulate(book, rules)
    total = summary(book, res, rules)
    size = res.mwh[0]
    placed = size > 0
    edge = np.abs(book.signal) - rules.cost
    total.update({
        "expected_per_mwh": float((size[placed] * edge[placed]).sum() / size.sum()) if placed.any() else float("nan"),
        "cost_paid": float(rules.cost * size.sum()),
        "gross_profit": float(total["profit"] + rules.cost * size.sum()),
        "share_traded": float(placed.sum() / max(int(book.tradable.sum()), 1)),
        "return_pct": float(total["profit"] / rules.bankroll),
        "first": book.days[0], "last": book.days[-1],
    })

    by_market = summary_by_market(book, res)
    shuffle = shuffle_test(book, rules, n=shuffles, seed=seed, real=res)
    by_market["shuffle_percentile"] = shuffle["market_percentile"]
    # Added after the second run's result: the same test with a market's locations kept together.
    shuffle_market = shuffle_test(book, rules, n=shuffles, seed=seed, real=res, together=True)

    daily = pd.DataFrame({"local_date": book.days, "profit": res.daily[0], "trades": res.day_trades[0]})
    daily["cum"] = daily["profit"].cumsum()
    daily["bankroll"] = rules.bankroll + daily["cum"]
    daily["lo"], daily["mid"], daily["hi"] = shuffle["band"]
    day_mwh = market_daily(book, res).groupby("local_date")["mwh"].sum()
    traded = daily.loc[daily["trades"] > 0, "local_date"]
    total.update({
        "peak": float(daily["cum"].max()), "peak_day": daily.loc[daily["cum"].idxmax(), "local_date"],
        "worst_day": daily.loc[daily["profit"].idxmin(), "local_date"], "worst_day_profit": float(daily["profit"].min()),
        "best_day": daily.loc[daily["profit"].idxmax(), "local_date"], "best_day_profit": float(daily["profit"].max()),
        "last_trade_day": traded.max() if len(traded) else None,
        "max_day_mwh": float(day_mwh.max()) if len(day_mwh) else 0.0,
    })
    # which market the money went out through after the peak
    later = market_daily(book, res)
    later = later[later["local_date"] > total["peak_day"]].groupby("market")["profit"].sum()
    falls = len(later) > 0 and later.min() < 0
    total["fall_market"] = later.idxmin() if falls else None
    total["fall_market_profit"] = float(later.min()) if falls else None
    total["fall_pred"] = total["fall_prem"] = total["fall_long_share"] = None
    if falls:
        mine = ((book.rows["market"] == total["fall_market"]) & (book.rows["local_date"] > total["peak_day"])).to_numpy() & placed
        weight = size[mine]
        total["fall_pred"] = float(np.average(book.signal[mine], weights=weight))
        total["fall_prem"] = float(np.average(book.prem[mine], weights=weight))
        total["fall_long_share"] = float(weight[book.signal[mine] > 0].sum() / weight.sum())

    # The same signals at one megawatt-hour a trade, with no bankroll to lose. Added after the
    # first results: it separates what the forecasts were worth from how the planned rule sized them.
    flat_rules = replace(rules, flat_mwh=1.0)
    flat_res = simulate(book, flat_rules)
    flat_shuffle = shuffle_test(book, flat_rules, n=shuffles, seed=seed, real=flat_res)
    flat_markets = summary_by_market(book, flat_res)
    flat_markets["shuffle_percentile"] = flat_shuffle["market_percentile"]
    # selling day-ahead and buying back in real time in every hour: what the average premium alone pays
    short = pd.Series(-book.prem[book.tradable]).groupby(book.rows["market"].to_numpy()[book.tradable]).mean() - rules.cost
    flat_markets["always_short_per_mwh"] = flat_markets["market"].map(short).to_numpy()
    flat = {"total": summary(book, flat_res, flat_rules), "by_market": flat_markets, "sides": side_summary(book, flat_res),
            "shuffle": flat_shuffle, "test": spreads.hac_mean_test(flat_res.daily[0], config.HAC_LAGS),
            "shuffle_market": shuffle_test(book, flat_rules, n=shuffles, seed=seed, real=flat_res, together=True),
            "markets_above_95": int((flat_markets["shuffle_percentile"] > PASS_SHARE).sum())}
    daily["flat_cum"] = np.cumsum(flat_res.daily[0])
    daily["flat_lo"], daily["flat_mid"], daily["flat_hi"] = flat_shuffle["band"]
    per_market = market_daily(book, res).pivot(index="local_date", columns="market", values="profit")
    per_market = per_market.reindex(book.days).fillna(0.0).cumsum()
    for market in book.markets:
        daily[f"cum_{market}"] = per_market[market].to_numpy()

    second = second_run(book, shuffles=shuffles, seed=seed)
    daily["run2_cum"] = np.cumsum(second["result"].daily[0])
    daily["run2_bankroll"] = second["rules"].bankroll + daily["run2_cum"]
    daily["run2_lo"], daily["run2_mid"], daily["run2_hi"] = second["shuffle"]["band"]

    years = daily.assign(year=daily["local_date"].dt.year).groupby("year", as_index=False).agg(
        profit=("profit", "sum"), trades=("trades", "sum"), days=("profit", "size"))

    costs = {}
    for cost in COST_CHECKS:
        other = replace(rules, cost=cost)
        costs[cost] = summary(book, simulate(book, other), other)

    return {"rules": rules, "book": book, "result": res, "total": total, "by_market": by_market, "sides": side_summary(book, res),
            "daily": daily, "by_year": years, "costs": costs, "shuffle": shuffle, "shuffles": shuffles, "flat": flat,
            "second": second, "shuffle_market": shuffle_market}


def second_run(book: Book, rules: Rules = RUN2, shuffles: int = SHUFFLES, seed: int = SHUFFLE_SEED) -> dict:
    """The second run (docs/plan.md, section 9): the same signals and costs, with a fixed share of
    the bankroll at risk each day, a cap on the energy traded and a stop at zero. Added after the
    planned run's result."""
    res = simulate(book, rules)
    total = summary(book, res, rules)
    size, placed = res.mwh[0], res.mwh[0] > 0
    daily = res.daily[0]
    path = rules.bankroll + np.cumsum(daily)
    # what each day's sizing saw: the bankroll as of the end of the day `lag_days` back
    seen = np.r_[np.full(rules.lag_days, rules.bankroll), path[:-rules.lag_days]] if len(path) > rules.lag_days else np.full(len(path), rules.bankroll)
    day_risk = np.bincount(book.day_of_row, weights=size * np.where(placed, book.sd, 0.0), minlength=len(book.days))
    day_value = np.bincount(book.day_of_row, weights=size * np.where(placed, book.da_size, 0.0), minlength=len(book.days))
    day_mwh = np.bincount(book.day_of_row, weights=size, minlength=len(book.days))
    on = day_mwh > 0
    risk_share = np.where(on, day_risk / np.where(seen > 0, seen, 1.0), 0.0)
    value_share = np.where(on, day_value / np.where(seen > 0, seen, 1.0), 0.0)
    capped = on & (risk_share < rules.risk_share * (1 - 1e-9))
    low = int(np.argmin(path))
    peak = int(np.argmax(np.cumsum(daily)))
    traded = np.flatnonzero(on)
    total.update({
        "return_pct": float(total["profit"] / rules.bankroll),
        "low_bankroll": float(min(rules.bankroll, path.min())), "low_day": book.days[low],
        "peak": float(np.cumsum(daily).max()), "peak_day": book.days[peak],
        "worst_day": book.days[int(np.argmin(daily))], "worst_day_profit": float(daily.min()),
        "worst_day_share": float((daily / np.where(seen > 0, seen, 1.0)).min()),
        "max_day_mwh": float(day_mwh.max()), "median_day_mwh": float(np.median(day_mwh[on])) if on.any() else 0.0,
        "max_day_risk_share": float(risk_share.max()), "max_day_value_share": float(value_share.max()),
        "days_capped": int(capped.sum()),
        "last_trade_day": book.days[traded[-1]] if len(traded) else None,
    })
    by_market = summary_by_market(book, res)
    shuffle = shuffle_test(book, rules, n=shuffles, seed=seed, real=res)
    by_market["shuffle_percentile"] = shuffle["market_percentile"]
    # Checks added after seeing this run finish with a profit (docs/plan.md, amendment log).
    ranked = np.sort(daily)[::-1]
    best = int(np.argmax(daily))
    total.update({
        "best_day": book.days[best], "best_day_profit": float(daily[best]),
        "best10_profit": float(ranked[:10].sum()), "worst10_profit": float(ranked[-10:].sum()),
        "without_best10": float(daily.sum() - ranked[:10].sum()),
    })
    years = pd.DataFrame({"year": book.days.year, "profit": daily, "traded": on})
    by_year = years.groupby("year", as_index=False).agg(profit=("profit", "sum"), days=("traded", "sum"))
    return {"rules": rules, "result": res, "total": total, "by_market": by_market, "shuffle": shuffle,
            "by_year": by_year, "test": spreads.hac_mean_test(daily, config.HAC_LAGS),
            "shuffle_market": shuffle_test(book, rules, n=shuffles, seed=seed, real=res, together=True)}


def _date_text(day: pd.Timestamp) -> str:
    return f"{day:%B} {day.day}, {day.year}"


def _yes_no(flag: bool) -> str:
    return "yes" if flag else "no"


def register(res: Results, s: dict) -> None:
    src = "ppf.backtest.run"
    rules, total, shuffle = s["rules"], s["total"], s["shuffle"]

    def add(key, value, text, note):
        missing = isinstance(value, float) and np.isnan(value)
        res.add(f"trading.{key}", None if missing else value, "none" if missing else text, src, note)

    def add_run(prefix, label, run):
        add(f"{prefix}.profit", run["profit"], fmt_usd(run["profit"], 0), f"{label}: profit after costs")
        add(f"{prefix}.trades", run["trades"], fmt_int(run["trades"]), f"{label}: location-hours traded")
        add(f"{prefix}.mwh", run["mwh"], fmt_int(run["mwh"]), f"{label}: megawatt-hours traded")
        add(f"{prefix}.hit_rate", run["hit_rate"], fmt_pct(run["hit_rate"], 1), f"{label}: share of trades that made money after cost")
        add(f"{prefix}.profit_per_mwh", run["profit_per_mwh"], fmt_usd(run["profit_per_mwh"]), f"{label}: profit per megawatt-hour after cost")
        if "sharpe" in run:
            add(f"{prefix}.sharpe", run["sharpe"], fmt_num(run["sharpe"], 2), f"{label}: Sharpe ratio of daily profit, annualized")
        if "drawdown" in run:
            add(f"{prefix}.drawdown", run["drawdown"], fmt_usd(run["drawdown"], 0), f"{label}: worst fall from a peak")

    add("rules.cost", rules.cost, fmt_usd(rules.cost), "assumed cost per megawatt-hour on every trade")
    add("rules.min_edge", rules.min_edge, fmt_usd(rules.min_edge), "predicted premium needed after cost to trade")
    add("rules.threshold", rules.cost + rules.min_edge, fmt_usd(rules.cost + rules.min_edge), "predicted premium needed before cost to trade")
    add("rules.kelly", rules.kelly, fmt_num(rules.kelly, 2), "fraction of the Kelly size used")
    add("rules.cap_location", rules.cap_location, fmt_int(rules.cap_location), "megawatt-hours allowed per location-hour")
    add("rules.cap_market", rules.cap_market, fmt_int(rules.cap_market), "megawatt-hours allowed per market-hour across locations")
    add("rules.bankroll", rules.bankroll, fmt_usd(rules.bankroll, 0), "starting bankroll shared by every market")
    add("rules.sd_floor", rules.sd_floor, fmt_usd(rules.sd_floor, 0), "floor on the standard deviation used for sizing")
    add("rules.var_days", rules.var_days, fmt_int(rules.var_days), "days in the window the sizing variance comes from")
    add("rules.var_min_days", rules.var_min_days, fmt_int(rules.var_min_days), "days of data that window needs")
    add("rules.lag_days", rules.lag_days, fmt_int(rules.lag_days), "days back the bankroll and the variance are taken from")
    add("rules.shuffles", s["shuffles"], fmt_int(s["shuffles"]), "shuffled runs")
    add("rules.cost_low", COST_CHECKS[0], fmt_usd(COST_CHECKS[0]), "lower cost checked")
    add("rules.cost_high", COST_CHECKS[1], fmt_usd(COST_CHECKS[1]), "higher cost checked")
    add("rules.tripwire", TRIPWIRE_SHARPE, fmt_num(TRIPWIRE_SHARPE, 0), "Sharpe ratio above which the result is audited as a bug")
    add("rules.pass_share", PASS_SHARE, fmt_pct(PASS_SHARE, 0), "share of shuffled runs the real run must finish above to be called profitable")
    most = rules.cap_market * 24 * len(s["by_market"])
    add("rules.max_daily_mwh", most, fmt_int(most), "megawatt-hours the caps allow in one day across every market")

    add_run("total", "all markets", total)
    add("total.drawdown_pct", total["drawdown_pct"], fmt_pct(total["drawdown_pct"], 1), "worst fall from a peak as a share of the bankroll at that peak")
    add("total.return_pct", total["return_pct"], fmt_pct(total["return_pct"], 1), "profit over the whole test as a share of the starting bankroll")
    add("total.end_bankroll", total["end_bankroll"], fmt_usd(total["end_bankroll"], 0), "bankroll at the end")
    add("total.expected_per_mwh", total["expected_per_mwh"], fmt_usd(total["expected_per_mwh"]),
        "profit per megawatt-hour the model's own forecasts implied, after cost")
    add("total.cost_paid", total["cost_paid"], fmt_usd(total["cost_paid"], 0), "total assumed trading cost")
    add("total.gross_profit", total["gross_profit"], fmt_usd(total["gross_profit"], 0), "profit before the assumed cost")
    add("total.share_traded", total["share_traded"], fmt_pct(total["share_traded"], 1), "share of location-hours with a forecast that were traded")
    add("total.days", total["days"], fmt_int(total["days"]), "days in the test")
    add("total.days_traded", total["days_traded"], fmt_int(total["days_traded"]), "days with at least one trade")
    add("total.first", str(total["first"].date()), _date_text(total["first"]), "first day of the test")
    add("total.last", str(total["last"].date()), _date_text(total["last"]), "last day of the test")
    add("total.stopped", total["stopped"], _yes_no(total["stopped"]), "whether the bankroll reached zero")
    add("total.peak", total["peak"], fmt_usd(total["peak"], 0), "highest cumulative profit reached")
    add("total.peak_day", str(total["peak_day"].date()), _date_text(total["peak_day"]), "day of the highest cumulative profit")
    add("total.worst_day", str(total["worst_day"].date()), _date_text(total["worst_day"]), "day with the largest loss")
    add("total.worst_day_profit", total["worst_day_profit"], fmt_usd(total["worst_day_profit"], 0), "profit on that day")
    add("total.best_day", str(total["best_day"].date()), _date_text(total["best_day"]), "day with the largest gain")
    add("total.best_day_profit", total["best_day_profit"], fmt_usd(total["best_day_profit"], 0), "profit on that day")
    add("total.max_day_mwh", total["max_day_mwh"], fmt_int(total["max_day_mwh"]), "most megawatt-hours traded in one day")
    if total["fall_market"] is not None:
        market = total["fall_market"]
        add("total.fall_market", market, markets.MARKETS[market].name if market in markets.MARKETS else market,
            "market with the largest loss after the day of the highest cumulative profit")
        add("total.fall_market_profit", total["fall_market_profit"], fmt_usd(total["fall_market_profit"], 0),
            "that market's profit after the day of the highest cumulative profit")
        add("total.fall_pred", total["fall_pred"], fmt_usd(total["fall_pred"]),
            "average predicted premium in that market's trades after the peak, weighted by megawatt-hours")
        add("total.fall_prem", total["fall_prem"], fmt_usd(total["fall_prem"]),
            "average actual premium in those trades, weighted by megawatt-hours")
        add("total.fall_long_share", total["fall_long_share"], fmt_pct(total["fall_long_share"], 0),
            "share of those megawatt-hours that bet real-time would be above day-ahead")
    if total["last_trade_day"] is not None:
        add("total.last_trade_day", str(total["last_trade_day"].date()), _date_text(total["last_trade_day"]), "last day with a trade")
    tripwire = bool(total["sharpe"] > TRIPWIRE_SHARPE)
    add("total.tripwire", tripwire, _yes_no(tripwire), "Sharpe ratio high enough to be audited as a bug")

    add("shuffle.runs", len(shuffle["profits"]), fmt_int(len(shuffle["profits"])), "shuffled runs")
    add("shuffle.lost_all", shuffle["lost_all"], fmt_pct(shuffle["lost_all"], 1), "share of shuffled runs that lost the whole bankroll or more")
    add("shuffle.percentile", shuffle["percentile"], fmt_pct(shuffle["percentile"], 1), "share of shuffled runs the real run made more than")
    add("shuffle.beaten_by", shuffle["beaten_by"], fmt_int(shuffle["beaten_by"]), "shuffled runs that made at least as much as the real run")
    add("shuffle.p05", shuffle["p05"], fmt_usd(shuffle["p05"], 0), "5th percentile of shuffled profit")
    add("shuffle.median", shuffle["median"], fmt_usd(shuffle["median"], 0), "median shuffled profit")
    add("shuffle.p95", shuffle["p95"], fmt_usd(shuffle["p95"], 0), "95th percentile of shuffled profit, the bar the rule has to clear")
    add("shuffle.profitable", shuffle["profitable"], _yes_no(shuffle["profitable"]),
        "profit above zero and above the 95th percentile of the shuffled runs")

    for name, cost in (("cost_low", COST_CHECKS[0]), ("cost_high", COST_CHECKS[1])):
        add_run(name, f"at {fmt_usd(cost)} per megawatt-hour", s["costs"][cost])
    for name, side in s["sides"].items():
        add_run(name, f"trades that {SIDES[name]}", side)
    for row in s["by_market"].to_dict("records"):
        label = markets.MARKETS[row["market"]].name if row["market"] in markets.MARKETS else row["market"]
        add_run(row["market"], label, row)
        add(f"{row['market']}.shuffle_percentile", row["shuffle_percentile"], fmt_pct(row["shuffle_percentile"], 1),
            f"{label}: share of shuffled runs this market's real profit was above")
    for row in s["by_year"].to_dict("records"):
        add(f"year.{int(row['year'])}.profit", row["profit"], fmt_usd(row["profit"], 0), f"profit after costs in {int(row['year'])}")
        add(f"year.{int(row['year'])}.trades", int(row["trades"]), fmt_int(row["trades"]), f"location-hours traded in {int(row['year'])}")
    flat = s["flat"]
    add_run("flat", "one megawatt-hour a trade", flat["total"])
    add("flat.days_traded", flat["total"]["days_traded"], fmt_int(flat["total"]["days_traded"]), "one megawatt-hour a trade: days with a trade")
    add("flat.daily_mean", flat["test"]["mean"], fmt_usd(flat["test"]["mean"]), "one megawatt-hour a trade: average profit per day")
    p = flat["test"]["p"]
    add("flat.p", p, "below 0.001" if p < 0.001 else fmt_num(p, 3), "one megawatt-hour a trade: p-value that average daily profit is zero (Newey-West)")
    add("flat.shuffle_percentile", flat["shuffle"]["percentile"], fmt_pct(flat["shuffle"]["percentile"], 1),
        "one megawatt-hour a trade: share of shuffled runs the real run made more than")
    add("flat.shuffle_median", flat["shuffle"]["median"], fmt_usd(flat["shuffle"]["median"], 0), "one megawatt-hour a trade: median shuffled profit")
    add("flat.shuffle_p05", flat["shuffle"]["p05"], fmt_usd(flat["shuffle"]["p05"], 0), "one megawatt-hour a trade: 5th percentile of shuffled profit")
    add("flat.shuffle_p95", flat["shuffle"]["p95"], fmt_usd(flat["shuffle"]["p95"], 0), "one megawatt-hour a trade: 95th percentile of shuffled profit")
    add("flat.profitable", flat["shuffle"]["profitable"], _yes_no(flat["shuffle"]["profitable"]),
        "one megawatt-hour a trade: profit above zero and above the 95th percentile of the shuffled runs")
    for name, side in flat["sides"].items():
        add_run(f"flat.{name}", f"one megawatt-hour a trade, trades that {SIDES[name]}", side)
    for row in flat["by_market"].to_dict("records"):
        label = markets.MARKETS[row["market"]].name if row["market"] in markets.MARKETS else row["market"]
        add_run(f"flat.{row['market']}", f"{label}, one megawatt-hour a trade", row)
        add(f"flat.{row['market']}.shuffle_percentile", row["shuffle_percentile"], fmt_pct(row["shuffle_percentile"], 1),
            f"{label}, one megawatt-hour a trade: share of shuffled runs this market's real profit was above")
        add(f"flat.{row['market']}.always_short_per_mwh", row["always_short_per_mwh"], fmt_usd(row["always_short_per_mwh"]),
            f"{label}: profit per megawatt-hour after cost from selling day-ahead in every hour")
    add("flat.markets_above_95", flat["markets_above_95"], fmt_int(flat["markets_above_95"]),
        "one megawatt-hour a trade: markets whose profit is above 95% of their own shuffled runs")
    flat_positive = int((flat["by_market"]["profit"] > 0).sum())
    add("flat.markets_positive", flat_positive, fmt_int(flat_positive), "one megawatt-hour a trade: markets with a profit after costs")
    _register_second(add, add_run, s["second"])
    _register_market_shuffle(add, "shuffle_market", "planned run", s["shuffle_market"])
    _register_market_shuffle(add, "flat.shuffle_market", "one megawatt-hour a trade", s["flat"]["shuffle_market"])
    positive = int((s["by_market"]["profit"] > 0).sum())
    add("summary.markets", len(s["by_market"]), fmt_int(len(s["by_market"])), "markets in the test")
    add("summary.markets_positive", positive, fmt_int(positive), "markets with a profit after costs")
    years_positive = int((s["by_year"]["profit"] > 0).sum())
    add("summary.years", len(s["by_year"]), fmt_int(len(s["by_year"])), "calendar years in the test")
    add("summary.years_positive", years_positive, fmt_int(years_positive), "calendar years with a profit after costs")


def _register_second(add, add_run, second: dict) -> None:
    """The second run's numbers, under trading.run2."""
    rules, total, shuffle = second["rules"], second["total"], second["shuffle"]
    label = "second run"
    add("run2.rules.risk_share", rules.risk_share, fmt_pct(rules.risk_share, 0), f"{label}: share of the bankroll at risk across a day's trades")
    add("run2.rules.exposure_cap", rules.exposure_cap, fmt_pct(rules.exposure_cap, 0),
        f"{label}: most day-ahead value of energy traded in a day, as a share of the bankroll")
    add_run("run2.total", f"{label}, all markets", total)
    add("run2.total.drawdown_pct", total["drawdown_pct"], fmt_pct(total["drawdown_pct"], 1), f"{label}: worst fall from a peak as a share of the bankroll at that peak")
    add("run2.total.return_pct", total["return_pct"], fmt_pct(total["return_pct"], 1), f"{label}: profit over the whole test as a share of the starting bankroll")
    add("run2.total.end_bankroll", total["end_bankroll"], fmt_usd(total["end_bankroll"], 0), f"{label}: bankroll at the end")
    add("run2.total.low_bankroll", total["low_bankroll"], fmt_usd(total["low_bankroll"], 0), f"{label}: lowest bankroll reached")
    add("run2.total.low_day", str(total["low_day"].date()), _date_text(total["low_day"]), f"{label}: day of the lowest bankroll")
    add("run2.total.peak", total["peak"], fmt_usd(total["peak"], 0), f"{label}: highest cumulative profit reached")
    add("run2.total.peak_day", str(total["peak_day"].date()), _date_text(total["peak_day"]), f"{label}: day of the highest cumulative profit")
    add("run2.total.worst_day", str(total["worst_day"].date()), _date_text(total["worst_day"]), f"{label}: day with the largest loss")
    add("run2.total.worst_day_profit", total["worst_day_profit"], fmt_usd(total["worst_day_profit"], 0), f"{label}: profit on that day")
    add("run2.total.worst_day_share", total["worst_day_share"], fmt_pct(total["worst_day_share"], 1),
        f"{label}: largest one-day loss as a share of the bankroll the day's sizes were set from")
    add("run2.total.stopped", total["stopped"], _yes_no(total["stopped"]), f"{label}: whether the bankroll reached zero")
    add("run2.total.days_traded", total["days_traded"], fmt_int(total["days_traded"]), f"{label}: days with at least one trade")
    add("run2.total.max_day_mwh", total["max_day_mwh"], fmt_int(total["max_day_mwh"]), f"{label}: most megawatt-hours traded in one day")
    add("run2.total.median_day_mwh", total["median_day_mwh"], fmt_int(total["median_day_mwh"]), f"{label}: megawatt-hours traded on the median trading day")
    add("run2.total.max_day_value_share", total["max_day_value_share"], fmt_pct(total["max_day_value_share"], 0),
        f"{label}: largest day-ahead value of a day's trades as a share of the bankroll")
    add("run2.total.days_capped", total["days_capped"], fmt_int(total["days_capped"]), f"{label}: days the cap on energy traded scaled positions down")
    if total["last_trade_day"] is not None:
        add("run2.total.last_trade_day", str(total["last_trade_day"].date()), _date_text(total["last_trade_day"]), f"{label}: last day with a trade")
    tripwire = bool(total["sharpe"] > TRIPWIRE_SHARPE)
    add("run2.total.tripwire", tripwire, _yes_no(tripwire), f"{label}: Sharpe ratio high enough to be audited as a bug")
    add("run2.shuffle.percentile", shuffle["percentile"], fmt_pct(shuffle["percentile"], 1), f"{label}: share of shuffled runs the real run made more than")
    add("run2.shuffle.beaten_by", shuffle["beaten_by"], fmt_int(shuffle["beaten_by"]), f"{label}: shuffled runs that made at least as much as the real run")
    add("run2.shuffle.p05", shuffle["p05"], fmt_usd(shuffle["p05"], 0), f"{label}: 5th percentile of shuffled profit")
    add("run2.shuffle.median", shuffle["median"], fmt_usd(shuffle["median"], 0), f"{label}: median shuffled profit")
    add("run2.shuffle.p95", shuffle["p95"], fmt_usd(shuffle["p95"], 0), f"{label}: 95th percentile of shuffled profit")
    add("run2.shuffle.profitable", shuffle["profitable"], _yes_no(shuffle["profitable"]),
        f"{label}: profit above zero and above the 95th percentile of the shuffled runs")
    add("run2.shuffle.lost_all", shuffle["lost_all"], fmt_pct(shuffle["lost_all"], 1), f"{label}: share of shuffled runs that lost the whole bankroll or more")
    add("run2.shuffle.stopped", shuffle["stopped"], fmt_pct(shuffle["stopped"], 1), f"{label}: share of shuffled runs stopped at a bankroll of zero")
    for row in second["by_market"].to_dict("records"):
        name = markets.MARKETS[row["market"]].name if row["market"] in markets.MARKETS else row["market"]
        add_run(f"run2.{row['market']}", f"{name}, {label}", row)
        add(f"run2.{row['market']}.shuffle_percentile", row["shuffle_percentile"], fmt_pct(row["shuffle_percentile"], 1),
            f"{name}, {label}: share of shuffled runs this market's real profit was above")
    positive = int((second["by_market"]["profit"] > 0).sum())
    add("run2.summary.markets_positive", positive, fmt_int(positive), f"{label}: markets with a profit after costs")
    # checks added after seeing this run's result
    add("run2.total.best_day", str(total["best_day"].date()), _date_text(total["best_day"]), f"{label}: day with the largest gain")
    add("run2.total.best_day_profit", total["best_day_profit"], fmt_usd(total["best_day_profit"], 0), f"{label}: profit on that day")
    add("run2.total.best10_profit", total["best10_profit"], fmt_usd(total["best10_profit"], 0), f"{label}: profit on its ten best days together")
    add("run2.total.worst10_profit", total["worst10_profit"], fmt_usd(total["worst10_profit"], 0), f"{label}: profit on its ten worst days together")
    add("run2.total.without_best10", total["without_best10"], fmt_usd(total["without_best10"], 0), f"{label}: profit on every day but its ten best")
    test = second["test"]
    add("run2.test.mean", test["mean"], fmt_usd(test["mean"]), f"{label}: average profit per day")
    add("run2.test.p", test["p"], "below 0.001" if test["p"] < 0.001 else fmt_num(test["p"], 2),
        f"{label}: p-value that average daily profit is zero (Newey-West)")
    different = bool(test["p"] < 0.05)
    add("run2.test.different", different, _yes_no(different), f"{label}: average daily profit distinguishable from zero at the 5% level")
    for row in second["by_year"].to_dict("records"):
        add(f"run2.year.{int(row['year'])}.profit", row["profit"], fmt_usd(row["profit"], 0), f"{label}: profit after costs in {int(row['year'])}")
    years_positive = int((second["by_year"]["profit"] > 0).sum())
    add("run2.summary.years_positive", years_positive, fmt_int(years_positive), f"{label}: calendar years with a profit after costs")
    _register_market_shuffle(add, "run2.shuffle_market", label, second["shuffle_market"])


def _register_market_shuffle(add, prefix: str, label: str, shuffle: dict) -> None:
    """The shuffle that keeps a market's locations together, added after the second run's result."""
    note = f"{label}, shuffle that moves all of a market's locations to the same donor day"
    add(f"{prefix}.percentile", shuffle["percentile"], fmt_pct(shuffle["percentile"], 1), f"{note}: share of shuffled runs the real run made more than")
    add(f"{prefix}.beaten_by", shuffle["beaten_by"], fmt_int(shuffle["beaten_by"]), f"{note}: shuffled runs that made at least as much as the real run")
    add(f"{prefix}.p05", shuffle["p05"], fmt_usd(shuffle["p05"], 0), f"{note}: 5th percentile of shuffled profit")
    add(f"{prefix}.median", shuffle["median"], fmt_usd(shuffle["median"], 0), f"{note}: median shuffled profit")
    add(f"{prefix}.p95", shuffle["p95"], fmt_usd(shuffle["p95"], 0), f"{note}: 95th percentile of shuffled profit")
    add(f"{prefix}.profitable", shuffle["profitable"], _yes_no(shuffle["profitable"]),
        f"{note}: profit positive and above the 95th percentile of the shuffled runs")


def run(res: Results, log=print, study_result: dict | None = None) -> dict:
    """Run the study on the seven markets' stored forecasts, or register one already run."""
    s = study_result
    if s is None:
        panel = store.read_table("markets_hourly")
        preds = {m: model.load(m) for m in markets.ORDER}
        hourly = {m: model.hourly(m, panel) for m in markets.ORDER}
        s = study(preds, hourly)
    res.drop_prefix("trading.")
    register(res, s)

    store.write_table("t_trading_daily", s["daily"])
    store.write_table("t_trading_markets", s["by_market"])
    store.write_table("t_trading_years", s["by_year"])
    store.write_table("t_trading_shuffles", pd.DataFrame({
        "profit": s["shuffle"]["profits"], "flat": s["flat"]["shuffle"]["profits"], "run2": s["second"]["shuffle"]["profits"],
        "profit_market": s["shuffle_market"]["profits"], "flat_market": s["flat"]["shuffle_market"]["profits"],
        "run2_market": s["second"]["shuffle_market"]["profits"]}))
    store.write_table("t_trading_run2_years", s["second"]["by_year"])
    store.write_table("t_trading_run2", s["second"]["by_market"])
    store.write_table("t_trading_flat", s["flat"]["by_market"])
    runs = {s["rules"].cost: s["total"], **s["costs"]}
    keep = ["profit", "trades", "mwh", "hit_rate", "profit_per_mwh", "sharpe", "drawdown"]
    store.write_table("t_trading_costs", pd.DataFrame([{"cost": c, **{k: runs[c][k] for k in keep}} for c in sorted(runs)]))
    total, shuffle = s["total"], s["shuffle"]
    log(f"backtest: {total['trades']:,} trades, profit {total['profit']:,.0f}, Sharpe {total['sharpe']:.2f}, "
        f"above {shuffle['percentile']:.1%} of {len(shuffle['profits'])} shuffles")
    two = s["second"]
    log(f"second run: {two['total']['trades']:,} trades, profit {two['total']['profit']:,.0f}, lowest bankroll "
        f"{two['total']['low_bankroll']:,.0f}, Sharpe {two['total']['sharpe']:.2f}, above {two['shuffle']['percentile']:.1%} of the shuffles")
    return s
