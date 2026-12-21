"""What goes with spike hours (docs/plan.md, Q3), and whether day-ahead prices warned of them.

Everything here is association. Nothing in this module supports a causal claim on its own.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import statsmodels.api as sm

from . import config, spikes

TEMP_LABELS = ["<20", "20-40", "40-75", "75-85", ">=85"]
HOUR_LABELS = ["0-5", "6-9", "10-15", "16-20", "21-23"]
SEASON_LABELS = ["winter", "spring", "summer", "fall"]
LOAD_LABELS = ["0-50", "50-80", "80-95", "95-99", "99-100"]
ERROR_LABELS = ["<-3", "-3 to -1", "-1 to 1", "1 to 3", ">3"]


def temp_bin(temp_f: pd.Series) -> pd.Series:
    return pd.cut(temp_f, [-np.inf, 20, 40, 75, 85, np.inf], right=False, labels=TEMP_LABELS)


def hour_block(hour: pd.Series) -> pd.Series:
    return pd.cut(hour, [-1, 5, 9, 15, 20, 23], labels=HOUR_LABELS)


def season(month: pd.Series) -> pd.Series:
    names = {12: "winter", 1: "winter", 2: "winter", 3: "spring", 4: "spring", 5: "spring",
             6: "summer", 7: "summer", 8: "summer", 9: "fall", 10: "fall", 11: "fall"}
    return pd.Categorical(month.map(names), categories=SEASON_LABELS)


def load_bin(load_pct: pd.Series) -> pd.Series:
    return pd.cut(load_pct, [0, 0.5, 0.8, 0.95, 0.99, 1.0], labels=LOAD_LABELS, include_lowest=True)


def error_bin(error_pct: pd.Series) -> pd.Series:
    return pd.cut(error_pct, [-np.inf, -3, -1, 1, 3, np.inf], labels=ERROR_LABELS)


def forecast_error_pct(actual: pd.Series, forecast: pd.Series) -> pd.Series:
    """Positive when load came in above the forecast."""
    return (actual - forecast) / forecast * 100.0


def rank_within(df: pd.DataFrame, col: str, by: str) -> pd.Series:
    return df.groupby(by, observed=True)[col].rank(pct=True)


def rate_by_bin(df: pd.DataFrame, bin_col: str, base: str, outcome: str = "spike") -> pd.DataFrame:
    g = df.groupby(bin_col, observed=False)[outcome]
    out = pd.DataFrame({"n": g.size(), "spikes": g.sum().astype(int)})
    out["rate"] = out["spikes"] / out["n"]
    out["ratio_to_base"] = out["rate"] / out.loc[base, "rate"]
    return out.reset_index()


def fit_logit(df: pd.DataFrame, continuous: list[str], categorical: dict[str, str], cluster: str,
              outcome: str = "spike", fixed: tuple[str, ...] = ("zone", "local_year")) -> pd.DataFrame:
    """Pooled logistic regression with fixed effects and errors clustered by `cluster`.

    Continuous drivers are standardized, so each odds ratio is per one standard deviation.
    `categorical` maps a column to its base level. Fixed-effect terms are fitted and not reported.
    """
    use = df.dropna(subset=continuous + list(categorical) + [outcome]).copy()
    parts, reported, sds = [], [], {}
    for col in continuous:
        sd = use[col].std()
        sds[col] = sd
        parts.append(((use[col] - use[col].mean()) / sd).rename(col))
        reported.append(col)
    for col, base in categorical.items():
        dummies = pd.get_dummies(use[col].astype(str), prefix=col, prefix_sep="=", dtype=float)
        dummies = dummies.drop(columns=[f"{col}={base}"])
        parts.append(dummies)
        reported.extend(dummies.columns)
    for col in fixed:
        if use[col].nunique() > 1:
            parts.append(pd.get_dummies(use[col].astype(str), prefix=f"fe_{col}", prefix_sep="=",
                                        dtype=float, drop_first=True))
    x = pd.concat(parts, axis=1)
    x = x.loc[:, x.std() > 0]
    x = sm.add_constant(x, has_constant="add")
    y = use[outcome].astype(float)
    groups = pd.factorize(use[cluster])[0]
    fit = sm.Logit(y, x).fit(disp=0, maxiter=200, cov_type="cluster", cov_kwds={"groups": groups})
    ci = fit.conf_int()
    rows = []
    for term in reported:
        if term not in fit.params.index:
            continue
        rows.append({"term": term, "coef": fit.params[term], "odds_ratio": float(np.exp(fit.params[term])),
                     "ci_low": float(np.exp(ci.loc[term, 0])), "ci_high": float(np.exp(ci.loc[term, 1])),
                     "p": float(fit.pvalues[term]), "sd": sds.get(term, np.nan)})
    out = pd.DataFrame(rows)
    out.attrs["n"] = int(len(use))
    out.attrs["events"] = int(y.sum())
    out.attrs["pseudo_r2"] = float(fit.prsquared)
    return out


def flag_hourly(df: pd.DataFrame) -> pd.DataFrame:
    """Rule H1 on hourly real-time prices, plus what the day-ahead price did in the same hour.

    Adds threshold, rt_spike, da_spike (day-ahead at or above the same threshold) and da_elevated
    (day-ahead above its own 90th percentile over the prior 30 days).
    """
    base = spikes.trailing_quantile(df, value="rt", q=0.5, name="baseline")
    da_high = spikes.trailing_quantile(df, value="da", q=config.DA_ELEVATED_PCTL / 100.0, name="da_p90")
    out = df.merge(base, on=["zone", "local_date"], how="left").merge(da_high, on=["zone", "local_date"], how="left")
    out.index = df.index
    out["threshold"] = spikes.threshold(out["baseline"].to_numpy())
    out["rt_spike"] = (out["rt"] >= out["threshold"]).fillna(False).to_numpy(dtype=bool)
    out["da_spike"] = (out["da"] >= out["threshold"]).fillna(False).to_numpy(dtype=bool)
    out["da_elevated"] = (out["da"] > out["da_p90"]).fillna(False).to_numpy(dtype=bool)
    return out


def day_ahead_warning(df: pd.DataFrame) -> dict:
    """Recall and precision of the day-ahead price as a warning of real-time spike hours."""
    f = df if "rt_spike" in df.columns else flag_hourly(df)
    rt_n = int(f["rt_spike"].sum())
    da_n = int(f["da_spike"].sum())
    hits = int((f["rt_spike"] & f["da_spike"]).sum())
    elevated = int((f["rt_spike"] & f["da_elevated"]).sum())
    in_spike = f[f["rt_spike"]]
    defined = f["threshold"].notna()
    return {
        "hours": int(defined.sum()),
        "rt_spike_hours": rt_n,
        "da_spike_hours": da_n,
        "hits": hits,
        "recall": hits / rt_n if rt_n else np.nan,
        "precision": hits / da_n if da_n else np.nan,
        "elevated": elevated,
        "elevated_share": elevated / rt_n if rt_n else np.nan,
        "elevated_base_rate": float(f.loc[defined, "da_elevated"].mean()),
        "median_da_over_rt": float((in_spike["da"] / in_spike["rt"]).median()) if rt_n else np.nan,
        "median_rt_in_spike": float(in_spike["rt"].median()) if rt_n else np.nan,
        "median_da_in_spike": float(in_spike["da"].median()) if rt_n else np.nan,
    }
