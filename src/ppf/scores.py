"""Scoring rules, trailing benchmarks and the two tests in the decision rule (docs/plan.md, Q9)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config, features, model, spreads

BENCH_DAYS = 365          # trailing window for the market benchmarks, ending two days back
BENCH_MIN_DAYS = 180
BENCH_LAG = 2
BOOT_DRAWS = 2000
BOOT_SEED = 20261221
CLIP = 1e-6
BINS = 10


def pinball(y, pred, q: float) -> np.ndarray:
    """Quantile loss per row: a miss on the low side costs q per dollar, on the high side 1 - q."""
    diff = np.asarray(y, dtype=float) - np.asarray(pred, dtype=float)
    return np.maximum(q * diff, (q - 1.0) * diff)


def brier(y, p) -> np.ndarray:
    return (np.asarray(p, dtype=float) - np.asarray(y, dtype=float)) ** 2


def log_loss(y, p, clip: float = CLIP) -> np.ndarray:
    y = np.asarray(y, dtype=float)
    p = np.clip(np.asarray(p, dtype=float), clip, 1.0 - clip)
    return -(y * np.log(p) + (1.0 - y) * np.log(1.0 - p))


def coverage(y, low, high) -> float:
    """Share of outcomes inside a band, ends included."""
    y = np.asarray(y, dtype=float)
    return float(((y >= np.asarray(low)) & (y <= np.asarray(high))).mean())


def reliability(p, y, bins: int = BINS) -> pd.DataFrame:
    """Forecasts sorted into equal-count bins: the mean forecast and how often the event happened."""
    p, y = np.asarray(p, dtype=float), np.asarray(y, dtype=float)
    order = np.argsort(p, kind="stable")
    rows = []
    for i, part in enumerate(np.array_split(order, bins)):
        rows.append({"bin": i + 1, "n": int(len(part)), "mean_p": float(p[part].mean()), "share": float(y[part].mean())})
    return pd.DataFrame(rows)


def daily_mean(values, days) -> pd.Series:
    """One number per operating day: the mean over that day's rows."""
    return pd.Series(np.asarray(values, dtype=float)).groupby(pd.DatetimeIndex(days)).mean().sort_index()


def diebold_mariano(loss_market: pd.Series, loss_model: pd.Series, lags: int = config.HAC_LAGS) -> dict:
    """Two-sided test that two forecasts lose the same amount per day. A positive mean says the
    model's loss is the lower one."""
    diff = (loss_market - loss_model).dropna()
    return spreads.hac_mean_test(diff.to_numpy(), lags)


def brier_skill(y, p_model, p_base, days, draws: int = BOOT_DRAWS, seed: int = BOOT_SEED) -> dict:
    """One minus the model's Brier score over the benchmark's, with a 95% interval from
    resampling whole days."""
    codes = pd.factorize(np.asarray(days))[0]
    n_days = int(codes.max()) + 1
    model_day = np.bincount(codes, weights=brier(y, p_model), minlength=n_days)
    base_day = np.bincount(codes, weights=brier(y, p_base), minlength=n_days)
    skill = 1.0 - model_day.sum() / base_day.sum()
    rng = np.random.default_rng(seed)
    picks = rng.integers(0, n_days, size=(draws, n_days))
    resampled = 1.0 - model_day[picks].sum(axis=1) / base_day[picks].sum(axis=1)
    lo, hi = np.quantile(resampled, [0.025, 0.975])
    return {"bss": float(skill), "lo": float(lo), "hi": float(hi),
            "brier_model": float(model_day.sum() / len(codes)), "brier_base": float(base_day.sum() / len(codes))}


def trailing_benchmark(market: str, hourly: pd.DataFrame, days: int = BENCH_DAYS, need: int = BENCH_MIN_DAYS,
                       only_from: pd.Timestamp | None = None) -> pd.DataFrame:
    """What the market alone would have said about the premium, per location and operating day.

    From the `days` days ending two days back at the same location: the premium's quantiles
    (bench_q05 to bench_q95) and how often each event happened (base_up, base_up10, base_down10).
    Missing when fewer than `need` of those days have data.
    """
    hourly = hourly.reset_index(drop=True)
    grid = features.make_grid(market, hourly)
    prem = grid.cube(hourly["prem"], np.zeros(len(hourly))).v          # (location, day, hour)
    present = ~np.isnan(prem)
    has_day = present.any(axis=2)
    start = 0 if only_from is None else max(int(grid.days.searchsorted(only_from)), 0)

    n_z, n_t, _ = prem.shape
    quantiles = np.full((n_z, n_t, len(model.QUANTILES)), np.nan)
    rates = {name: np.full((n_z, n_t), np.nan) for name in model.EVENTS}
    for t in range(start, n_t):
        hi = t - BENCH_LAG + 1          # one past the last day of the window
        lo = max(hi - days, 0)
        if hi <= 0:
            continue
        for z in range(n_z):
            if has_day[z, lo:hi].sum() < need:
                continue
            window = prem[z, lo:hi][present[z, lo:hi]]
            quantiles[z, t] = np.quantile(window, model.QUANTILES)
            for name in model.EVENTS:
                rates[name][z, t] = model.event(window, name).mean()
    zi, ti = np.meshgrid(np.arange(n_z), np.arange(start, n_t), indexing="ij")
    out = pd.DataFrame({"zone": np.asarray(grid.zones)[zi.ravel()], "local_date": grid.days[ti.ravel()]})
    for i, q in enumerate(model.QUANTILES):
        out[model.qname(q).replace("prem_", "bench_")] = quantiles[zi.ravel(), ti.ravel(), i]
    for name in model.EVENTS:
        out[f"base_{name}"] = rates[name][zi.ravel(), ti.ravel()]
    return out
