"""Anatomy of spikes (docs/plan.md, Q2): components, classification and co-occurrence.

Prices are stored so that lbmp = energy + losses + congestion, with positive congestion adding
to the price. The split between energy and congestion depends on NYISO's reference bus.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def classify(energy: np.ndarray, losses: np.ndarray, threshold: np.ndarray) -> np.ndarray:
    """system: energy alone reaches the threshold.
    congestion: energy plus losses falls short, so the spike needs congestion.
    losses: energy is short but energy plus losses reaches the threshold."""
    energy, losses, threshold = (np.asarray(a, dtype=float) for a in (energy, losses, threshold))
    return np.select([energy >= threshold, energy + losses < threshold], ["system", "congestion"],
                     default="losses")


def shares(df: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({
        "energy_share": df["energy"] / df["lbmp"],
        "losses_share": df["losses"] / df["lbmp"],
        "congestion_share": df["congestion"] / df["lbmp"],
    }, index=df.index)


def breadth(spike_rows: pd.DataFrame) -> pd.Series:
    """How many zones are in spike at once: number of zones -> count of time stamps."""
    per_stamp = spike_rows.groupby("ts_utc")["zone"].nunique()
    return per_stamp.value_counts().sort_index()


def co_spike(spike_rows: pd.DataFrame, zones: list[str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Returns (conditional, jaccard).

    conditional.loc[i, j] = P(zone j in spike | zone i in spike).
    jaccard.loc[i, j] = intervals where both spike / intervals where either spikes.
    """
    flags = (pd.crosstab(spike_rows["ts_utc"], spike_rows["zone"]) > 0).reindex(columns=zones, fill_value=False)
    m = flags.to_numpy(dtype=float)
    both = m.T @ m
    own = np.diag(both)
    with np.errstate(divide="ignore", invalid="ignore"):
        cond = both / own[:, None]
        either = own[:, None] + own[None, :] - both
        jac = both / either
    cond[own == 0, :] = np.nan
    return (pd.DataFrame(cond, index=zones, columns=zones),
            pd.DataFrame(jac, index=zones, columns=zones))


def anatomy(spike_rows: pd.DataFrame, by: str | list[str] = "zone") -> pd.DataFrame:
    """Component dollars, dollar-weighted shares and the class mix of spike intervals."""
    sp = spike_rows.copy()
    sp["cls"] = classify(sp["energy"], sp["losses"], sp["threshold"])
    g = sp.groupby(by, observed=True)
    out = pd.DataFrame({"n": g.size()})
    for col in ("lbmp", "energy", "losses", "congestion"):
        out[f"mean_{col}"] = g[col].mean()
        out[f"median_{col}"] = g[col].median()
    total = g["lbmp"].sum()
    for col in ("energy", "losses", "congestion"):
        out[f"{col}_dollar_share"] = g[col].sum() / total
    for cls in ("system", "congestion", "losses"):
        out[f"share_{cls}"] = (sp["cls"] == cls).groupby([sp[c] for c in np.atleast_1d(by)], observed=True).mean()
    return out.reset_index()
