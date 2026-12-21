"""The spike rule from docs/plan.md, Q1.

S1 (5-minute) and H1 (hourly) share one rule:
    spike  <=>  price >= max($200, 3 x median price over the prior 30 operating days)
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config

DAY = np.timedelta64(1, "D")


def trailing_quantile(df: pd.DataFrame, value: str = "lbmp", q: float = 0.5,
                      days: int = config.BASELINE_DAYS, min_days: int = config.BASELINE_MIN_DAYS,
                      name: str = "baseline") -> pd.DataFrame:
    """For each zone and day, the q-quantile of `value` over the `days` calendar days before it.

    The day itself is never in its own window. The result is NaN when fewer than `min_days` of
    the prior days have any data.
    """
    out = []
    for zone, g in df.groupby("zone", sort=True, observed=True):
        g = g[["local_date", value]].dropna()
        first = g["local_date"].min().to_datetime64().astype("datetime64[D]")
        last = g["local_date"].max().to_datetime64().astype("datetime64[D]")
        n_days = int((last - first) / DAY) + 1
        offsets = ((g["local_date"].to_numpy().astype("datetime64[D]") - first) / DAY).astype(int)
        order = np.argsort(offsets, kind="stable")
        values = g[value].to_numpy()[order]
        bounds = np.searchsorted(offsets[order], np.arange(n_days + 1))
        present = np.diff(bounds) > 0
        result = np.full(n_days, np.nan)
        for i in range(n_days):
            lo = max(0, i - days)
            if present[lo:i].sum() < min_days:
                continue
            window = values[bounds[lo]:bounds[i]]
            result[i] = np.median(window) if q == 0.5 else np.quantile(window, q)
        dates = pd.to_datetime(first + np.arange(n_days) * DAY)
        out.append(pd.DataFrame({"zone": zone, "local_date": dates, name: result}))
    return pd.concat(out, ignore_index=True)


def daily_baseline(df: pd.DataFrame, value: str = "lbmp") -> pd.DataFrame:
    return trailing_quantile(df, value=value, q=0.5, name="baseline")


def threshold(baseline: np.ndarray, floor: float = config.SPIKE_FLOOR,
              mult: float = config.SPIKE_MULT) -> np.ndarray:
    baseline = np.asarray(baseline, dtype=float)
    return np.where(np.isnan(baseline), np.nan, np.maximum(floor, mult * baseline))


def flag(df: pd.DataFrame, value: str = "lbmp") -> pd.DataFrame:
    """Add baseline, threshold and a boolean `spike` column. Row order is unchanged."""
    base = daily_baseline(df, value)
    out = df.merge(base, on=["zone", "local_date"], how="left", sort=False)
    out.index = df.index
    out["threshold"] = threshold(out["baseline"].to_numpy())
    out["spike"] = (out[value] >= out["threshold"]).fillna(False).to_numpy(dtype=bool)
    return out


def tier(prices: np.ndarray) -> np.ndarray:
    """0 below $500, 1 from $500, 2 from $1,000."""
    return np.searchsorted(np.array(config.SEVERITY_TIERS), np.asarray(prices, dtype=float), side="right")


def events(spike_rows: pd.DataFrame, gap_min: int = config.EVENT_GAP_MIN, interval_min: int = 5,
           value: str = "lbmp") -> pd.DataFrame:
    """Merge spike intervals in the same zone into events when at most `gap_min` minutes apart."""
    cols = ["zone", "start_utc", "end_utc", "n_intervals", "minutes", "peak", "mean"]
    if spike_rows.empty:
        return pd.DataFrame(columns=cols)
    sp = spike_rows.sort_values(["zone", "ts_utc"], kind="stable")
    gap = sp.groupby("zone", observed=True)["ts_utc"].diff()
    new_event = gap.isna() | (gap > pd.Timedelta(minutes=gap_min))
    event_id = new_event.cumsum()
    g = sp.groupby(event_id)
    step = pd.Timedelta(minutes=interval_min)
    out = pd.DataFrame({
        "zone": g["zone"].first(),
        "start_utc": g["ts_utc"].min(),
        "end_utc": g["ts_utc"].max() + step,
        "n_intervals": g.size(),
        "peak": g[value].max(),
        "mean": g[value].mean(),
    })
    out["minutes"] = ((out["end_utc"] - out["start_utc"]) / pd.Timedelta(minutes=1)).astype(int)
    return out[cols].reset_index(drop=True)


def fixed_level(df: pd.DataFrame, level: float = config.SPIKE_FLOOR, value: str = "lbmp") -> pd.Series:
    """Robustness rule R1: price at or above a fixed level."""
    return df[value] >= level


def monthly_percentile(df: pd.DataFrame, pct: float = config.R2_PERCENTILE, value: str = "lbmp") -> pd.Series:
    """Robustness rule R2: price above the zone's percentile for that calendar month."""
    month = df["local_date"].dt.to_period("M")
    cut = df.groupby([df["zone"], month], observed=True)[value].transform(lambda s: s.quantile(pct / 100.0))
    return df[value] > cut
