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

from . import compare, config, extend, features, markets, store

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
EXPLORE = "explore"         # the headline inputs plus load, the load forecast and forecast temperature
SEVEN, MAIN = "seven", "main"                           # the two windows (docs/plan.md, section 9)
PANELS = {SEVEN: "markets_hourly", MAIN: extend.PANEL}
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
    return lgb.LGBMRegressor(objective=objective, **_settings(params), **extra).fit(X[keep], y[keep]).booster_


def _classify(X, y, params: dict):
    """A model of an event's probability, or the event's plain rate when it never or always happened."""
    keep = ~np.isnan(y)
    if len(np.unique(y[keep])) < 2:
        return float(y[keep].mean())
    return lgb.LGBMClassifier(objective="binary", **_settings(params)).fit(X[keep], y[keep].astype(int)).booster_


def design(table: pd.DataFrame, names: list[str]) -> pd.DataFrame:
    """The inputs the models see: the named features and the location as a category."""
    X = table[list(names)].copy()
    X["loc"] = pd.Categorical(table["zone"].astype(str), categories=sorted(table["zone"].astype(str).unique()))
    return X


def fit_models(X: pd.DataFrame, y: pd.DataFrame, params: dict) -> dict:
    """Every model of one block, by the name of the column it predicts."""
    rt, prem = y["rt"].to_numpy(dtype=float), y["prem"].to_numpy(dtype=float)
    fitted = {
        "price_mean": _regress(X, rt, params),
        "price_q50": _regress(X, rt, params, "quantile", alpha=0.5),
        "prem_mean": _regress(X, prem, params),
    }
    for q in QUANTILES:
        fitted[qname(q)] = _regress(X, prem, params, "quantile", alpha=q)
    for name in EVENTS:
        fitted[f"p_{name}"] = _classify(X, event(prem, name), params)
    return fitted


def predict(fitted: dict, X_new: pd.DataFrame) -> pd.DataFrame:
    def one(name: str) -> np.ndarray:
        m = fitted[name]
        return np.full(len(X_new), m) if isinstance(m, float) else m.predict(X_new)

    out = pd.DataFrame(index=X_new.index)
    for name in ("price_mean", "price_q50", "prem_mean"):
        out[name] = one(name)
    cuts = np.column_stack([one(name) for name in QUANTILE_COLUMNS])
    out[QUANTILE_COLUMNS] = np.sort(cuts, axis=1)      # sorted so no two quantiles cross
    for name in PROB_COLUMNS:
        out[name] = one(name)
    return out


def predict_month(X: pd.DataFrame, y: pd.DataFrame, X_new: pd.DataFrame, params: dict) -> pd.DataFrame:
    """Fit every model on (X, y) and predict the rows of X_new."""
    return predict(fit_models(X, y, params), X_new)


def dumps(fitted: dict) -> str:
    """Fitted models as text, so a block's models can be kept between runs."""
    return json.dumps({name: m if isinstance(m, float) else m.model_to_string() for name, m in fitted.items()})


def loads(text: str) -> dict:
    return {name: m if isinstance(m, float) else lgb.Booster(model_str=m) for name, m in json.loads(text).items()}


def block_start(day: pd.Timestamp, first: pd.Timestamp = FIRST_TEST, refit_months: int = REFIT_MONTHS) -> pd.Timestamp:
    """The first day of the block of test months a day falls in."""
    day, first = pd.Timestamp(day), pd.Timestamp(first)
    months = (day.year - first.year) * 12 + (day.month - first.month)
    return first + pd.DateOffset(months=(months // refit_months) * refit_months)


def walk_forward(table: pd.DataFrame, names: list[str], params: dict = PARAMS,
                 first: pd.Timestamp = FIRST_TEST, log=None, refit_months: int = REFIT_MONTHS) -> pd.DataFrame:
    """Predictions for every row from `first` on, each block from models that had not seen it."""
    table = table.reset_index(drop=True)
    days = pd.DatetimeIndex(table["local_date"])
    X = design(table, names)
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


def window_of(market: str) -> str:
    """The longest window this study holds for a market."""
    return MAIN if market in extend.MARKETS else SEVEN


def markets_in(window: str) -> list[str]:
    return list(markets.ORDER) if window == SEVEN else list(extend.MARKETS)


def read_panel(window: str = SEVEN) -> pd.DataFrame:
    return store.read_table(PANELS[window])


def hourly(market: str, panel: pd.DataFrame | None = None, window: str = SEVEN) -> pd.DataFrame:
    """One market's hourly prices. In the seven-market window, markets read from EIA stop where
    EIA's files end."""
    panel = read_panel(window) if panel is None else panel
    df = panel[panel["market"] == market]
    if window == SEVEN and compare.SOURCE_NAME[market] == "EIA":
        df = df[df["local_date"] <= window_end(panel)]
    cols = ["zone", "ts_utc", "da", "rt", "local_date", "local_hour"]
    return df[cols].sort_values(["zone", "ts_utc"], kind="stable").reset_index(drop=True)


def nyiso_inputs(window: str = SEVEN) -> tuple[pd.DataFrame, pd.DataFrame]:
    """New York's hourly load and temperature, and every load forecast file."""
    extras = store.read_table("nyiso_hourly")[["zone", "ts_utc", "load_mw", "nyca_load_mw", "temp_f"]]
    extras["zone"] = extras["zone"].astype(str)
    if window == MAIN:
        extras = pd.concat([extras, extend.nyiso_extras_after()], ignore_index=True)
    files = store.read("nyiso", "loadfc", "file_date, zone, ts_utc, forecast_mw")
    return extras, files


def explore_inputs(market: str) -> dict:
    """The exploratory model's extra inputs for one market: its balancing authority's hourly
    demand and day-ahead demand forecast from Form EIA-930, and the temperature forecast."""
    from .ingest import eia930, tempfc
    demand = store.read("us", "eia930", "ts_utc, demand_mw, forecast_mw", where=f"ba = '{eia930.AUTHORITY[market]}'")
    demand = demand.groupby("ts_utc", as_index=False)[["demand_mw", "forecast_mw"]].mean()
    return {"demand": demand, "temps": tempfc.read(market)}


def names_of(market: str, variant: str) -> list[str]:
    """The inputs of one market's model."""
    if variant == EXPLORE:
        return VARIANTS[HEADLINE[market]] + features.EXPLORE_FEATURES
    return VARIANTS[variant]


def table(market: str, variant: str, panel: pd.DataFrame | None = None, window: str = SEVEN) -> pd.DataFrame:
    """Features and outcomes for one market. Building it runs the look-ahead check."""
    prices = hourly(market, panel, window)
    inputs = {}
    if "full" in (variant, HEADLINE[market] if variant == EXPLORE else None):
        inputs["extras"], inputs["forecasts"] = nyiso_inputs(window)
    if variant == EXPLORE:
        inputs["more"] = explore_inputs(market)
    X, _ = features.build(market, prices, **inputs)
    return add_targets(X, prices)


def variants(market: str) -> list[str]:
    return ["full", "prices"] if HEADLINE[market] == "full" else ["prices"]


def pred_name(market: str, variant: str, window: str = SEVEN) -> str:
    return f"pred_{market}_{variant}" if window == SEVEN else f"{window}_pred_{market}_{variant}"


def load(market: str, variant: str | None = None, window: str = SEVEN) -> pd.DataFrame:
    return store.read_table(pred_name(market, variant or HEADLINE[market], window))


def fit(market: str, variant: str, window: str = SEVEN, panel: pd.DataFrame | None = None, force: bool = False,
        log=print) -> bool:
    """Fit one market's models and store their predictions. Returns False when the stored ones
    were made from the same data, inputs and settings."""
    name = pred_name(market, variant, window)
    names = names_of(market, variant)
    tab = table(market, variant, panel, window)
    mark = fingerprint(tab, names, PARAMS)
    meta = config.DERIVED / f"{name}.json"
    if not force and meta.exists() and json.loads(meta.read_text()).get("fingerprint") == mark:
        log(f"  {market} {variant}: stored predictions are current")
        return False
    log(f"  {market} {variant}: {len(tab):,} rows, {len(names)} inputs")
    preds = walk_forward(tab, names, PARAMS, log=log)
    store.write_table(name, preds)
    meta.write_text(json.dumps({"fingerprint": mark, "rows": int(len(preds)), "lightgbm": lgb.__version__},
                               indent=1), encoding="utf-8", newline="\n")
    return True


def run(only: list[str] | None = None, force: bool = False, log=print, variant: str | None = None,
        window: str = SEVEN) -> None:
    """Fit and store predictions for every market of a window, skipping any whose inputs have not
    changed. The exploratory model is fit on each market's longest window."""
    if variant == EXPLORE:
        for market in only or markets.ORDER:
            fit(market, EXPLORE, window_of(market), force=force, log=log)
        return
    panel = read_panel(window)
    for market in only or markets_in(window):
        for one in [v for v in variants(market) if variant in (None, v)]:
            fit(market, one, window, panel, force, log)
