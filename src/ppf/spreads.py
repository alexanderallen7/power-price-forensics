"""Day-ahead minus real-time spreads (docs/plan.md, Q4)."""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats

from . import config


def spread(df: pd.DataFrame) -> pd.Series:
    """Day-ahead minus real-time, $/MWh. Positive means day-ahead cleared above real-time."""
    return df["da"] - df["rt"]


def hac_mean_test(x, lags: int = config.HAC_LAGS) -> dict:
    """Test of mean = 0 with a Newey-West (Bartlett) standard error. Missing values are dropped."""
    x = np.asarray(x, dtype=float)
    x = x[~np.isnan(x)]
    n = len(x)
    if n < 2:
        return {"mean": np.nan, "se": np.nan, "t": np.nan, "p": np.nan, "n": n}
    mean = x.mean()
    e = x - mean
    s = e @ e / n
    for k in range(1, min(lags, n - 1) + 1):
        s += 2.0 * (1.0 - k / (lags + 1.0)) * (e[k:] @ e[:-k]) / n
    se = float(np.sqrt(max(s, 0.0) / n))
    t = mean / se if se > 0 else np.nan
    p = float(2 * stats.norm.sf(abs(t))) if se > 0 else np.nan
    return {"mean": float(mean), "se": se, "t": float(t), "p": p, "n": n}


def benjamini_hochberg(pvalues, alpha: float = config.FDR_ALPHA) -> np.ndarray:
    """Which tests survive false discovery rate control at `alpha`. Missing p-values never do."""
    p = np.asarray(pvalues, dtype=float)
    ok = ~np.isnan(p)
    m = int(ok.sum())
    reject = np.zeros(len(p), dtype=bool)
    if m == 0:
        return reject
    idx = np.flatnonzero(ok)
    order = idx[np.argsort(p[idx], kind="stable")]
    passed = p[order] <= alpha * np.arange(1, m + 1) / m
    if passed.any():
        reject[order[: np.flatnonzero(passed).max() + 1]] = True
    return reject


def summary(df: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    s = spread(df)
    g = s.groupby([df[c] for c in by], observed=True)
    out = pd.DataFrame({
        "n": g.size(),
        "mean": g.mean(),
        "median": g.median(),
        "sd": g.std(),
        "mean_abs": s.abs().groupby([df[c] for c in by], observed=True).mean(),
        "share_da_above": (s > 0).groupby([df[c] for c in by], observed=True).mean(),
    })
    return out.reset_index()


def zone_tests(df: pd.DataFrame, lags: int = config.HAC_LAGS) -> pd.DataFrame:
    """Per zone: mean spread tested against zero on the series of daily means."""
    daily = spread(df).groupby([df["zone"], df["local_date"]], observed=True).mean()
    rows = []
    for zone, s in daily.groupby(level=0, observed=True):
        test = hac_mean_test(s.to_numpy(), lags)
        rows.append({"zone": zone, "mean": test["mean"], "se": test["se"], "t": test["t"], "p": test["p"],
                     "n_days": test["n"]})
    return pd.DataFrame(rows)


def zone_hour_grid(df: pd.DataFrame, lags: int = config.HAC_LAGS, alpha: float = config.FDR_ALPHA) -> pd.DataFrame:
    """Per zone and local hour: mean spread, Newey-West test on one value per day, then
    Benjamini-Hochberg across every cell of the grid."""
    daily = spread(df).groupby([df["zone"], df["local_hour"], df["local_date"]], observed=True).mean()
    rows = []
    for (zone, hour), s in daily.groupby(level=[0, 1], observed=True):
        test = hac_mean_test(s.to_numpy(), lags)
        rows.append({"zone": zone, "local_hour": hour, "mean": test["mean"], "se": test["se"],
                     "t": test["t"], "p": test["p"], "n_days": test["n"]})
    out = pd.DataFrame(rows)
    out["significant"] = benjamini_hochberg(out["p"].to_numpy(), alpha)
    return out
