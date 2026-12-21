"""Walk-forward models of the real-time price and the real-time premium (docs/plan.md, Q8).

The premium is real-time minus day-ahead for one location and hour. The test period is cut into
three-month blocks, and each block is predicted by models trained only on operating days up to two
days before the block starts. One model per market and target is fit on all of that market's
locations, with the location as an input.
"""
from __future__ import annotations

import hashlib
import json
import os

import lightgbm as lgb
import numpy as np
import pandas as pd

from . import compare, config, features, markets, store

QUANTILES = (0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95)
EVENTS = {"up": ("above", 0.0), "up10": ("above", 10.0), "down10": ("below", -10.0)}
PARAMS = {
    "n_estimators": 400,
    "learning_rate": 0.05,
    "num_leaves": 31,
    "min_child_samples": 50,
    "subsample": 0.8,
    "subsample_freq": 1,
    "colsample_bytree": 0.8,
    "random_state": 20261221,
    "deterministic": True,
    "force_col_wise": True,
    "verbose": -1,
}
FIRST_TEST = pd.Timestamp("2022-01-01")
TRAIN_GAP_DAYS = 2
REFIT_MONTHS = 3
VARIANTS = {"prices": features.PRICE_FEATURES, "full": features.PRICE_FEATURES + features.FULL_FEATURES}
HEADLINE = {m: "full" if m == "nyiso" else "prices" for m in markets.ORDER}
TARGETS = ["da", "rt", "prem"]


def qname(q: float) -> str:
    return f"prem_q{int(round(q * 100)):02d}"


QUANTILE_COLUMNS = [qname(q) for q in QUANTILES]
PROB_COLUMNS = [f"p_{name}" for name in EVENTS]
PRED_COLUMNS = ["price_mean", "price_q50", "prem_mean"] + QUANTILE_COLUMNS + PROB_COLUMNS


def event(prem, name: str) -> np.ndarray:
    """Whether the event happened. Missing where the premium is."""
    kind, level = EVENTS[name]
    prem = np.asarray(prem, dtype=float)
    hit = prem > level if kind == "above" else prem < level
    return np.where(np.isnan(prem), np.nan, hit.astype(float))


def add_targets(X: pd.DataFrame, hourly: pd.DataFrame) -> pd.DataFrame:
    """The feature table with the day-ahead price, the real-time price and the premium."""
    hourly = hourly.reset_index(drop=True)
    if len(X) != len(hourly) or not (X["ts_utc"].to_numpy() == hourly["ts_utc"].to_numpy()).all():
        raise ValueError("features and prices are not row for row")
    out = X.reset_index(drop=True).copy()
    out["da"], out["rt"] = hourly["da"].to_numpy(), hourly["rt"].to_numpy()
    out["prem"] = out["rt"] - out["da"]
    return out


def splits(days: pd.DatetimeIndex, first: pd.Timestamp = FIRST_TEST, refit_months: int = REFIT_MONTHS):
    """Each block of test months with the rows it is trained on and the rows it predicts."""
    days = pd.DatetimeIndex(days)
    start, last = pd.Timestamp(first), days.max()
    while start <= last:
        end = start + pd.DateOffset(months=refit_months)
        train = np.asarray(days <= start - pd.Timedelta(days=TRAIN_GAP_DAYS))
        test = np.asarray((days >= start) & (days < end))
        if test.any():
            yield start, train, test
        start = end


def _settings(params: dict) -> dict:
    out = dict(params)
    threads = os.environ.get("PPF_THREADS")
    if threads and "n_jobs" not in out:
        out["n_jobs"] = int(threads)
    return out


def _regress(X, y, params: dict, objective: str = "regression", **extra):
    keep = ~np.isnan(y)
    return lgb.LGBMRegressor(objective=objective, **_settings(params), **extra).fit(X[keep], y[keep])


def _probability(X, y, X_new, params: dict) -> np.ndarray:
    keep = ~np.isnan(y)
    if len(np.unique(y[keep])) < 2:       # the event never happened, or always did
        return np.full(len(X_new), float(y[keep].mean()))
    fit = lgb.LGBMClassifier(objective="binary", **_settings(params)).fit(X[keep], y[keep].astype(int))
    return fit.predict_proba(X_new)[:, 1]


def predict_month(X: pd.DataFrame, y: pd.DataFrame, X_new: pd.DataFrame, params: dict) -> pd.DataFrame:
    """Fit every model on (X, y) and predict the rows of X_new."""
    rt, prem = y["rt"].to_numpy(dtype=float), y["prem"].to_numpy(dtype=float)
    out = pd.DataFrame(index=X_new.index)
    out["price_mean"] = _regress(X, rt, params).predict(X_new)
    out["price_q50"] = _regress(X, rt, params, "quantile", alpha=0.5).predict(X_new)
    out["prem_mean"] = _regress(X, prem, params).predict(X_new)
    cuts = np.column_stack([_regress(X, prem, params, "quantile", alpha=q).predict(X_new) for q in QUANTILES])
    out[QUANTILE_COLUMNS] = np.sort(cuts, axis=1)      # sorted so no two quantiles cross
    for name in EVENTS:
        out[f"p_{name}"] = _probability(X, event(prem, name), X_new, params)
    return out


def walk_forward(table: pd.DataFrame, names: list[str], params: dict = PARAMS,
                 first: pd.Timestamp = FIRST_TEST, log=None, refit_months: int = REFIT_MONTHS) -> pd.DataFrame:
    """Predictions for every row from `first` on, each block from models that had not seen it."""
    table = table.reset_index(drop=True)
    days = pd.DatetimeIndex(table["local_date"])
    X = table[list(names)].copy()
    X["loc"] = pd.Categorical(table["zone"].astype(str), categories=sorted(table["zone"].astype(str).unique()))
    out = []
    for month, train, test in splits(days, first, refit_months):
        preds = predict_month(X[train], table.loc[train, TARGETS], X[test], params)
        out.append(pd.concat([table.loc[test, features.KEYS + TARGETS], preds], axis=1))
        if log:
            log(f"    {month:%Y-%m}: trained on {int(train.sum()):,} rows, predicted {int(test.sum()):,}")
    return pd.concat(out, ignore_index=True)


def fingerprint(table: pd.DataFrame, names: list[str], params: dict) -> str:
    """Changes whenever the data, the inputs, the settings or the library version do."""
    cols = table[["zone", "ts_utc", "da", "rt"] + list(names)].copy()
    cols["zone"] = cols["zone"].astype(str)
    settings = {k: v for k, v in params.items() if k not in ("n_jobs", "verbose")}
    h = hashlib.sha256()
    h.update(json.dumps([list(names), settings, lgb.__version__, str(FIRST_TEST.date()), TRAIN_GAP_DAYS,
                         REFIT_MONTHS],
                        sort_keys=True).encode())
    h.update(pd.util.hash_pandas_object(cols, index=False).to_numpy().tobytes())
    return h.hexdigest()


# ---------------------------------------------------------------------------------------------
# The stored markets
# ---------------------------------------------------------------------------------------------

def window_end(panel: pd.DataFrame) -> pd.Timestamp:
    """Last day of the seven-market comparison, where EIA's files end."""
    return compare.window_end(panel, compare.references())


def hourly(market: str, panel: pd.DataFrame | None = None) -> pd.DataFrame:
    """One market's hourly prices. Markets read from EIA stop at the end of the shared window."""
    panel = store.read_table("markets_hourly") if panel is None else panel
    df = panel[panel["market"] == market]
    if compare.SOURCE_NAME[market] == "EIA":
        df = df[df["local_date"] <= window_end(panel)]
    cols = ["zone", "ts_utc", "da", "rt", "local_date", "local_hour"]
    return df[cols].sort_values(["zone", "ts_utc"], kind="stable").reset_index(drop=True)


def nyiso_inputs() -> tuple[pd.DataFrame, pd.DataFrame]:
    """New York's hourly load and temperature, and every load forecast file."""
    extras = store.read_table("nyiso_hourly")[["zone", "ts_utc", "load_mw", "nyca_load_mw", "temp_f"]]
    extras["zone"] = extras["zone"].astype(str)
    files = store.read("nyiso", "loadfc", "file_date, zone, ts_utc, forecast_mw")
    return extras, files


def table(market: str, variant: str, panel: pd.DataFrame | None = None) -> pd.DataFrame:
    """Features and outcomes for one market. Building it runs the look-ahead check."""
    prices = hourly(market, panel)
    if variant == "full":
        extras, files = nyiso_inputs()
        X, _ = features.build(market, prices, extras=extras, forecasts=files)
    else:
        X, _ = features.build(market, prices)
    return add_targets(X, prices)


def variants(market: str) -> list[str]:
    return ["full", "prices"] if HEADLINE[market] == "full" else ["prices"]


def pred_name(market: str, variant: str) -> str:
    return f"pred_{market}_{variant}"


def load(market: str, variant: str | None = None) -> pd.DataFrame:
    return store.read_table(pred_name(market, variant or HEADLINE[market]))


def run(only: list[str] | None = None, force: bool = False, log=print, variant: str | None = None) -> None:
    """Fit and store predictions for every market, skipping any whose inputs have not changed."""
    panel = store.read_table("markets_hourly")
    wanted = variant
    for market in only or markets.ORDER:
        for variant in [v for v in variants(market) if wanted in (None, v)]:
            name = pred_name(market, variant)
            tab = table(market, variant, panel)
            mark = fingerprint(tab, VARIANTS[variant], PARAMS)
            meta = config.DERIVED / f"{name}.json"
            if not force and meta.exists() and json.loads(meta.read_text()).get("fingerprint") == mark:
                log(f"  {market} {variant}: stored predictions are current")
                continue
            log(f"  {market} {variant}: {len(tab):,} rows, {len(VARIANTS[variant])} inputs")
            preds = walk_forward(tab, VARIANTS[variant], PARAMS, log=log)
            store.write_table(name, preds)
            meta.write_text(json.dumps({"fingerprint": mark, "rows": int(len(preds)), "lightgbm": lgb.__version__},
                                       indent=1), encoding="utf-8", newline="\n")
