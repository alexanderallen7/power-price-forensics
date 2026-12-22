"""The forecasts scored against the day-ahead price, and the decision rule (docs/plan.md, Q9).

The premium is real-time minus day-ahead. The market's own point forecast of real time is the
day-ahead price, which is the same as forecasting a premium of zero.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config, features, markets, model, scores, spreads, store
from .results import Results, fmt_int, fmt_num, fmt_pct, fmt_usd

TRIPWIRE_MAE = 0.10        # an improvement over the day-ahead price larger than this is audited as a bug
COUNT_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven"}
NEEDED = ["prem", "da", "rt", "bench_q50", "base_up"] + model.PRED_COLUMNS
BENCH_Q = [model.qname(q).replace("prem_", "bench_") for q in model.QUANTILES]


def evaluate(market: str, preds: pd.DataFrame, hourly: pd.DataFrame) -> dict:
    """Every score for one market and one model. `hourly` is the market's full price history,
    which the trailing benchmarks are computed from."""
    hourly = hourly.assign(prem=hourly["rt"] - hourly["da"])
    bench = scores.trailing_benchmark(market, hourly, only_from=preds["local_date"].min())
    rows = preds.merge(bench, on=["zone", "local_date"], how="left")
    level = scores.level_rates(hourly, first=preds["local_date"].min()).drop(columns="local_date")
    rows = rows.merge(level, on=["zone", "ts_utc"], how="left")
    r = rows[rows[NEEDED].notna().all(axis=1)].reset_index(drop=True)
    if r.empty:
        raise ValueError(f"{market}: nothing to score")
    prem, days = r["prem"].to_numpy(), pd.DatetimeIndex(r["local_date"])

    errors = {
        "da": np.abs(prem),
        "model": np.abs(prem - r["prem_mean"].to_numpy()),
        "median": np.abs(prem - r["prem_q50"].to_numpy()),
        "shift": np.abs(prem - r["bench_q50"].to_numpy()),      # day-ahead moved by last year's median gap
        "price_mean": np.abs(r["rt"].to_numpy() - r["price_mean"].to_numpy()),
        "price_median": np.abs(r["rt"].to_numpy() - r["price_q50"].to_numpy()),
    }
    out = {
        "n_hours": int(len(r)),
        "n_days": int(days.nunique()),
        "n_left_out": int(len(rows) - len(r)),
        "first": days.min(),
        "last": days.max(),
        "rmse_da": float(np.sqrt((prem ** 2).mean())),
        "rmse_model": float(np.sqrt(((prem - r["prem_mean"].to_numpy()) ** 2).mean())),
    }
    for name, e in errors.items():
        out[f"mae_{name}"] = float(e.mean())
    out["mae_change"] = out["mae_model"] / out["mae_da"] - 1.0
    out["mae_shift_change"] = out["mae_shift"] / out["mae_da"] - 1.0
    predicted = r["prem_mean"].to_numpy()
    moves = predicted.std() > 0 and prem.std() > 0
    out.update({"corr": float(np.corrcoef(prem, predicted)[0, 1]) if moves else float("nan"), "pred_min": float(predicted.min()),
                "pred_max": float(predicted.max()), "mean_prem": float(prem.mean()), "mean_pred": float(predicted.mean())})
    out["dm"] = scores.diebold_mariano(scores.daily_mean(errors["da"], days), scores.daily_mean(errors["model"], days))

    q_model = r[model.QUANTILE_COLUMNS].to_numpy()
    q_bench = r[BENCH_Q].to_numpy()
    out["pinball_model"] = float(np.mean([scores.pinball(prem, q_model[:, i], q).mean() for i, q in enumerate(model.QUANTILES)]))
    out["pinball_bench"] = float(np.mean([scores.pinball(prem, q_bench[:, i], q).mean() for i, q in enumerate(model.QUANTILES)]))
    out["pinball_change"] = out["pinball_model"] / out["pinball_bench"] - 1.0
    for label, lo, hi in (("90", 0, 6), ("50", 2, 4)):
        out[f"cover{label}_model"] = scores.coverage(prem, q_model[:, lo], q_model[:, hi])
        out[f"cover{label}_bench"] = scores.coverage(prem, q_bench[:, lo], q_bench[:, hi])

    out["events"], curves = {}, []
    for name in model.EVENTS:
        y, p, base = model.event(prem, name), r[f"p_{name}"].to_numpy(), r[f"base_{name}"].to_numpy()
        skill = scores.brier_skill(y, p, base, days)
        by_level = float(scores.brier(y, r[f"level_{name}"].fillna(r[f"base_{name}"]).to_numpy()).mean())
        out["events"][name] = {**skill, "rate": float(y.mean()),
                               "logloss_model": float(scores.log_loss(y, p).mean()),
                               "logloss_base": float(scores.log_loss(y, base).mean()),
                               "brier_level": by_level, "bss_level": 1.0 - by_level / skill["brier_base"],
                               "bss_vs_level": 1.0 - skill["brier_model"] / by_level}
        curves.append(scores.reliability(p, y).assign(event=name))
    out["reliability"] = pd.concat(curves, ignore_index=True)[["event", "bin", "n", "mean_p", "share"]]

    table = pd.DataFrame({"month": days.to_period("M").to_timestamp(), "hour": r["local_hour"].to_numpy(),
                          "prem": prem, "predicted": r["prem_mean"].to_numpy(), "mae_da": errors["da"],
                          "mae_model": errors["model"], "mae_median": errors["median"]})
    out["by_month"] = (table.groupby("month").agg(n=("prem", "size"), mae_da=("mae_da", "mean"),
                                                  mae_model=("mae_model", "mean"), mae_median=("mae_median", "mean"))
                       .reset_index().sort_values("month").reset_index(drop=True))
    out["by_hour"] = (table.groupby("hour").agg(prem=("prem", "mean"), predicted=("predicted", "mean"),
                                                mae_da=("mae_da", "mean"), mae_model=("mae_model", "mean"))
                      .reindex(range(24)).reset_index())
    return out


def lag_check(hourly: pd.DataFrame, lags=(-1, 0, 1)) -> dict[int, float]:
    """Correlation between hour-to-hour changes in the day-ahead price and in the real-time price
    `k` hours later, averaged over locations. If both prices are stamped on the same clock the
    daily shapes line up and lag zero is the highest. A premium built from misaligned prices would
    be predictable from the hour of day alone, which is how a fake edge gets made."""
    out = {k: [] for k in lags}
    for _, g in hourly.groupby("zone", observed=True):
        g = g.set_index("ts_utc").sort_index()
        g = g.reindex(pd.date_range(g.index.min(), g.index.max(), freq="h"))
        da, rt = np.log(g["da"].clip(lower=1.0)).diff(), np.log(g["rt"].clip(lower=1.0)).diff()
        for k in lags:
            out[k].append(da.corr(rt.shift(-k)))
    return {k: float(np.nanmean(v)) for k, v in out.items()}


def decide(evals: dict[str, dict]) -> dict[str, dict]:
    """The decision rule for each market. Rule 1 is tested across all the markets given."""
    names = list(evals)
    passed = spreads.benjamini_hochberg([evals[n]["dm"]["p"] for n in names])
    out = {}
    for name, significant in zip(names, passed):
        ev = evals[name]
        rule1 = bool(significant and ev["dm"]["mean"] > 0)
        rule2 = bool(ev["events"]["up"]["lo"] > 0)
        out[name] = {"rule1": rule1, "rule2": rule2, "adds": rule1 and rule2,
                     "worse": bool(significant and ev["dm"]["mean"] < 0),
                     "tripwire": bool(ev["mae_change"] < -TRIPWIRE_MAE)}
    return out


def date_text(day: pd.Timestamp) -> str:
    return f"{day:%B} {day.day}, {day.year}"


def p_text(p: float) -> str:
    return "below 0.001" if p < 0.001 else fmt_num(p, 3)


def yes_no(flag: bool) -> str:
    return "yes" if flag else "no"


def register(res: Results, prefix: str, name: str, ev: dict, verdict: dict | None, n_markets: int = 7) -> None:
    src = "ppf.benchmark.run"
    add = lambda key, value, text, note: res.add(f"{prefix}.{key}", value, text, src, f"{name}: {note}")
    add("n_hours", ev["n_hours"], fmt_int(ev["n_hours"]), "location-hours scored")
    add("n_days", ev["n_days"], fmt_int(ev["n_days"]), "operating days scored")
    add("first", str(ev["first"].date()), date_text(ev["first"]), "first operating day scored")
    add("last", str(ev["last"].date()), date_text(ev["last"]), "last operating day scored")
    add("mae_da", ev["mae_da"], fmt_usd(ev["mae_da"]), "mean absolute error of the day-ahead price as a forecast of real time")
    add("mae_model", ev["mae_model"], fmt_usd(ev["mae_model"]), "mean absolute error of day-ahead plus the predicted mean premium")
    add("mae_median", ev["mae_median"], fmt_usd(ev["mae_median"]), "mean absolute error of day-ahead plus the predicted median premium")
    add("mae_change", ev["mae_change"], fmt_pct(ev["mae_change"], 1), "model error relative to day-ahead error, negative is better")
    add("mae_median_change", ev["mae_median"] / ev["mae_da"] - 1, fmt_pct(ev["mae_median"] / ev["mae_da"] - 1, 1),
        "median-based error relative to day-ahead error")
    worse, quarters = quarters_worse(ev)
    add("quarters", quarters, fmt_int(quarters), "calendar quarters scored")
    add("quarters_worse", worse, fmt_int(worse), "quarters where day-ahead plus the model missed by more than day-ahead alone")
    add("mae_shift", ev["mae_shift"], fmt_usd(ev["mae_shift"]),
        "mean absolute error of day-ahead moved by the trailing year's median premium, with no model")
    add("mae_shift_change", ev["mae_shift_change"], fmt_pct(ev["mae_shift_change"], 1), "that error relative to day-ahead error")
    if not np.isnan(ev["corr"]):
        add("corr", ev["corr"], fmt_num(ev["corr"], 2), "correlation between the predicted mean premium and what happened")
    add("pred_min", ev["pred_min"], fmt_usd(ev["pred_min"], 0), "lowest predicted mean premium")
    add("pred_max", ev["pred_max"], fmt_usd(ev["pred_max"], 0), "highest predicted mean premium")
    add("mean_prem", ev["mean_prem"], fmt_usd(ev["mean_prem"]), "average premium, real-time minus day-ahead")
    add("mean_pred", ev["mean_pred"], fmt_usd(ev["mean_pred"]), "average predicted mean premium")
    add("mae_price_mean", ev["mae_price_mean"], fmt_usd(ev["mae_price_mean"]),
        "mean absolute error of the model's own price forecast (mean), made without the day-ahead price")
    add("mae_price_median", ev["mae_price_median"], fmt_usd(ev["mae_price_median"]),
        "mean absolute error of the model's own price forecast (median)")
    add("mae_price_ratio", ev["mae_price_median"] / ev["mae_da"], fmt_num(ev["mae_price_median"] / ev["mae_da"], 1),
        "the model's own price forecast error (median) as a multiple of the day-ahead error")
    add("rmse_da", ev["rmse_da"], fmt_usd(ev["rmse_da"]), "root mean squared error of the day-ahead price")
    add("rmse_model", ev["rmse_model"], fmt_usd(ev["rmse_model"]), "root mean squared error of day-ahead plus the predicted mean premium")
    add("dm_mean", ev["dm"]["mean"], fmt_usd(ev["dm"]["mean"]), "mean daily difference in absolute error, day-ahead minus model")
    add("dm_p", ev["dm"]["p"], p_text(ev["dm"]["p"]), "Diebold-Mariano p-value on daily error differences, two-sided")
    add("pinball_model", ev["pinball_model"], fmt_usd(ev["pinball_model"], 3), "mean pinball loss of the model's seven quantiles")
    add("pinball_bench", ev["pinball_bench"], fmt_usd(ev["pinball_bench"], 3), "mean pinball loss of the trailing-year quantiles")
    add("pinball_change", ev["pinball_change"], fmt_pct(ev["pinball_change"], 1), "model pinball loss relative to the benchmark's")
    for band in ("90", "50"):
        for who, label in (("model", "the model's"), ("bench", "the benchmark's")):
            add(f"cover{band}_{who}", ev[f"cover{band}_{who}"], fmt_pct(ev[f"cover{band}_{who}"], 1),
                f"share of outcomes inside {label} {band}% band")
    for event, e in ev["events"].items():
        kind, level = model.EVENTS[event]
        what = f"real-time minus day-ahead {kind} {fmt_usd(level, 0)}"
        add(f"{event}.rate", e["rate"], fmt_pct(e["rate"], 1), f"share of hours with {what}")
        add(f"{event}.brier_model", e["brier_model"], fmt_num(e["brier_model"], 4), f"Brier score of the model for {what}")
        add(f"{event}.brier_base", e["brier_base"], fmt_num(e["brier_base"], 4), f"Brier score of the trailing-year rate for {what}")
        add(f"{event}.bss", e["bss"], fmt_pct(e["bss"], 1), f"Brier skill score for {what}")
        add(f"{event}.bss_lo", e["lo"], fmt_pct(e["lo"], 1), "lower end of its 95% interval")
        add(f"{event}.bss_hi", e["hi"], fmt_pct(e["hi"], 1), "upper end of its 95% interval")
        add(f"{event}.logloss_model", e["logloss_model"], fmt_num(e["logloss_model"], 4), f"log loss of the model for {what}")
        add(f"{event}.logloss_base", e["logloss_base"], fmt_num(e["logloss_base"], 4), f"log loss of the trailing-year rate for {what}")
        add(f"{event}.bss_level", e["bss_level"], fmt_pct(e["bss_level"], 1),
            f"Brier skill of a rate that knows only yesterday's day-ahead price for the hour, for {what}")
        add(f"{event}.bss_vs_level", e["bss_vs_level"], fmt_pct(e["bss_vs_level"], 1),
            f"Brier skill of the model against that price-level rate, for {what}")
    if verdict is not None:
        add("rule1", verdict["rule1"], yes_no(verdict["rule1"]), f"lower error than day-ahead, significant after Benjamini-Hochberg across the {COUNT_WORDS[n_markets]} markets")
        add("rule2", verdict["rule2"], yes_no(verdict["rule2"]), "Brier skill above zero with an interval that excludes zero")
        add("adds", verdict["adds"], yes_no(verdict["adds"]), "both parts of the decision rule met")
        add("worse", verdict["worse"], yes_no(verdict["worse"]), "higher error than day-ahead, significant after the same correction")
        add("tripwire", verdict["tripwire"], yes_no(verdict["tripwire"]), "improvement large enough to be audited as a bug")


def key_of(market: str, variant: str) -> str:
    return market if variant == model.HEADLINE[market] else f"{market}_{variant}"


def scalar_row(key: str, ev: dict) -> dict:
    row = {"key": key}
    for name, value in ev.items():
        if isinstance(value, (int, float)):
            row[name] = value
    row.update({"first": ev["first"], "last": ev["last"], "dm_mean": ev["dm"]["mean"], "dm_se": ev["dm"]["se"],
                "dm_p": ev["dm"]["p"]})
    return row


def quarters_worse(ev: dict) -> tuple[int, int]:
    """Calendar quarters where day-ahead plus the model missed by more than day-ahead alone, and
    how many quarters there were. Months are weighted by their hours."""
    m = ev["by_month"]
    quarter = pd.DatetimeIndex(m["month"]).to_period("Q")
    da = (m["mae_da"] * m["n"]).groupby(quarter).sum()
    mine = (m["mae_model"] * m["n"]).groupby(quarter).sum()
    return int((mine > da).sum()), int(len(da))


def register_summary(res: Results, evals: dict[str, dict], verdicts: dict[str, dict], prefix: str = "model",
                     src: str = "ppf.benchmark.run") -> None:
    """Numbers that sum up every headline market of one set of scores."""
    head = list(evals.values())
    count = lambda flag: int(sum(verdicts[m][flag] for m in evals))  # noqa: E731
    res.add(f"{prefix}.summary.markets", len(head), fmt_int(len(head)), src, "markets scored")
    res.add(f"{prefix}.summary.hours", int(sum(e["n_hours"] for e in head)), fmt_int(sum(e["n_hours"] for e in head)), src,
            f"location-hours scored across the {COUNT_WORDS[len(head)]} markets")
    res.add(f"{prefix}.summary.adds", count("adds"), fmt_int(count("adds")), src, "markets where both parts of the decision rule are met")
    res.add(f"{prefix}.summary.rule1", count("rule1"), fmt_int(count("rule1")), src, "markets where rule 1 is met")
    res.add(f"{prefix}.summary.rule2", count("rule2"), fmt_int(count("rule2")), src, "markets where rule 2 is met")
    res.add(f"{prefix}.summary.tripwire", count("tripwire"), fmt_int(count("tripwire")), src,
            "markets where the improvement is large enough to be audited as a bug")
    res.add(f"{prefix}.summary.worse", count("worse"), fmt_int(count("worse")), src,
            "markets where the model's error is the higher one, significant after Benjamini-Hochberg")
    events = lambda name: [e["events"][name] for e in head]  # noqa: E731
    for name in model.EVENTS:
        above = int(sum(e["lo"] > 0 for e in events(name)))
        below = int(sum(e["hi"] < 0 for e in events(name)))
        res.add(f"{prefix}.summary.{name}.above", above, fmt_int(above), src, f"markets with Brier skill above zero and an interval that excludes zero, event {name}")
        res.add(f"{prefix}.summary.{name}.below", below, fmt_int(below), src, f"markets with Brier skill below zero and an interval that excludes zero, event {name}")
        low, high = min(e["bss"] for e in events(name)), max(e["bss"] for e in events(name))
        res.add(f"{prefix}.summary.{name}.bss_low", low, fmt_pct(low, 1), src, f"lowest Brier skill across markets, event {name}")
        res.add(f"{prefix}.summary.{name}.bss_high", high, fmt_pct(high, 1), src, f"highest Brier skill across markets, event {name}")
        most = int(sum(e["bss_level"] >= 0.5 * e["bss"] for e in events(name) if e["bss"] > 0))
        res.add(f"{prefix}.summary.{name}.level_most", most, fmt_int(most), src,
                f"markets where the price-level rate has at least half the model's skill, event {name}")
    shift_lower = int(sum(e["mae_shift"] < e["mae_da"] for e in head))
    res.add(f"{prefix}.summary.shift_lower_mae", shift_lower, fmt_int(shift_lower), src,
            "markets where day-ahead moved by the trailing median has lower error than day-ahead")
    median_beats_shift = int(sum(e["mae_median"] < e["mae_shift"] for e in head))
    res.add(f"{prefix}.summary.median_beats_shift", median_beats_shift, fmt_int(median_beats_shift), src,
            "markets where the model's median has lower error than the trailing-median shift")
    covers = [e["cover90_model"] for e in head]
    res.add(f"{prefix}.summary.cover90_low", min(covers), fmt_pct(min(covers), 1), src, "lowest share of outcomes inside the model's 90% band")
    res.add(f"{prefix}.summary.cover90_high", max(covers), fmt_pct(max(covers), 1), src, "highest share of outcomes inside the model's 90% band")
    if prefix == "model":
        res.add("model.settings.level_buckets", scores.LEVEL_BUCKETS, fmt_int(scores.LEVEL_BUCKETS), src, "groups of yesterday's price in the price-level rate")
    lower = int(sum(e["mae_model"] < e["mae_da"] for e in head))
    res.add(f"{prefix}.summary.lower_mae", lower, fmt_int(lower), src, "markets where the model's error is the lower one, significant or not")
    lower_median = int(sum(e["mae_median"] < e["mae_da"] for e in head))
    res.add(f"{prefix}.summary.lower_mae_median", lower_median, fmt_int(lower_median), src,
            "markets where day-ahead plus the predicted median has the lower error")
    better_pinball = int(sum(e["pinball_model"] < e["pinball_bench"] for e in head))
    res.add(f"{prefix}.summary.lower_pinball", better_pinball, fmt_int(better_pinball), src,
            "markets where the model's quantiles score better than the trailing-year quantiles")
    changes = [e["mae_change"] for e in head]
    res.add(f"{prefix}.summary.mae_change_best", min(changes), fmt_pct(min(changes), 1), src, "best change in error across markets")
    res.add(f"{prefix}.summary.mae_change_worst", max(changes), fmt_pct(max(changes), 1), src, "worst change in error across markets")
    ratios = [e["mae_price_median"] / e["mae_da"] for e in head]
    res.add(f"{prefix}.summary.price_ratio_low", min(ratios), fmt_num(min(ratios), 1), src,
            "smallest multiple by which the model's own price forecast misses more than the day-ahead price")
    res.add(f"{prefix}.summary.price_ratio_high", max(ratios), fmt_num(max(ratios), 1), src, "largest such multiple")
    corrs = [e["corr"] for e in head if not np.isnan(e["corr"])]
    if corrs:
        res.add(f"{prefix}.summary.corr_low", min(corrs), fmt_num(min(corrs), 2), src, "lowest correlation between predicted and actual premium across markets")
        res.add(f"{prefix}.summary.corr_high", max(corrs), fmt_num(max(corrs), 2), src, "highest such correlation")
    gains = [-e["mae_shift_change"] for e in head]
    res.add(f"{prefix}.summary.shift_gain_low", min(gains), fmt_pct(min(gains), 1), src, "smallest cut in error from the trailing-median shift")
    res.add(f"{prefix}.summary.shift_gain_high", max(gains), fmt_pct(max(gains), 1), src, "largest cut in error from the trailing-median shift")
    shift_wins = int(sum(e["mae_shift"] <= e["mae_median"] for e in head))
    res.add(f"{prefix}.summary.shift_beats_median", shift_wins, fmt_int(shift_wins), src,
            "markets where the trailing-median shift has error at or below the model's median")
    closer = int(sum(abs(e["cover90_bench"] - 0.9) < abs(e["cover90_model"] - 0.9) for e in head))
    res.add(f"{prefix}.summary.bench_cover_closer", closer, fmt_int(closer), src,
            "markets where the trailing-year 90% band is closer to 90% than the model's")
    tallies = [quarters_worse(e) for e in head]
    worse, quarters = sum(t[0] for t in tallies), sum(t[1] for t in tallies)
    res.add(f"{prefix}.summary.quarters", quarters, fmt_int(quarters), src, "market-quarters scored")
    res.add(f"{prefix}.summary.quarters_worse", worse, fmt_int(worse), src, "market-quarters where the model's error was above day-ahead error")
    res.add(f"{prefix}.summary.quarters_worse_share", worse / quarters, fmt_pct(worse / quarters, 0), src, "share of market-quarters where the model's error was above day-ahead error")
    every = int(sum(t[0] == t[1] for t in tallies))
    res.add(f"{prefix}.summary.markets_worse_every_quarter", every, fmt_int(every), src, "markets where the model's error was above day-ahead error in every quarter")


def against(preds: pd.DataFrame, other: pd.DataFrame) -> dict:
    """One model's point forecast against another's, on the location-hours both have: mean
    absolute error of each and a Diebold-Mariano test on daily error differences (the other
    model's error minus this one's, so a positive mean favors this one)."""
    keys = ["zone", "ts_utc"]
    both = preds[keys + ["local_date", "prem", "prem_mean"]].merge(other[keys + ["prem_mean"]], on=keys, suffixes=("", "_other"))
    both = both.dropna(subset=["prem", "prem_mean", "prem_mean_other"])
    days = pd.DatetimeIndex(both["local_date"])
    mine = np.abs(both["prem"].to_numpy() - both["prem_mean"].to_numpy())
    theirs = np.abs(both["prem"].to_numpy() - both["prem_mean_other"].to_numpy())
    return {"n_hours": int(len(both)), "mae": float(mine.mean()), "mae_other": float(theirs.mean()),
            "change": float(mine.mean() / theirs.mean() - 1.0),
            "dm": scores.diebold_mariano(scores.daily_mean(theirs, days), scores.daily_mean(mine, days))}


def score(res: Results, prefix: str, tables: str, items: list[tuple], heads: list[str], log=print,
          src: str = "ppf.benchmark.run") -> tuple[dict, dict]:
    """Score a set of stored forecasts and register them under `prefix`.

    `items` are (key, market, variant, window, label). `heads` are the keys the decision rule and
    the summary run over. Returns (scores by key, verdicts by key).
    """
    panels: dict[str, pd.DataFrame] = {}
    evals, labels = {}, {}
    for key, market, variant, window, label in items:
        if window not in panels:
            panels[window] = model.read_panel(window)
        hourly = model.hourly(market, panels[window], window)
        evals[key] = evaluate(market, model.load(market, variant, window), hourly)
        labels[key] = label
        log(f"  {key}: {evals[key]['n_hours']:,} hours, day-ahead MAE {evals[key]['mae_da']:.2f}, "
            f"model {evals[key]['mae_model']:.2f}, p {evals[key]['dm']['p']:.3f}")
    verdicts = decide({k: evals[k] for k in heads})

    res.drop_prefix(f"{prefix}.")
    for key, ev in evals.items():
        register(res, f"{prefix}.{key}", labels[key], ev, verdicts.get(key), n_markets=len(heads))
    register_summary(res, {k: evals[k] for k in heads}, verdicts, prefix, src)

    store.write_table(f"{tables}_scores", pd.DataFrame([scalar_row(k, e) for k, e in evals.items()]))
    store.write_table(f"{tables}_events", pd.DataFrame([{"key": k, "event": name, **e} for k, ev in evals.items()
                                                        for name, e in ev["events"].items()]))
    for name in ("reliability", "by_month", "by_hour"):
        store.write_table(f"{tables}_{name}", pd.concat([ev[name].assign(key=k) for k, ev in evals.items()], ignore_index=True))
    store.write_table(f"{tables}_verdicts", pd.DataFrame([{"key": k, **v} for k, v in verdicts.items()]))
    log(f"{prefix}: rule met in {sum(v['adds'] for v in verdicts.values())} of {len(verdicts)} markets")
    return evals, verdicts


def run(res: Results, log=print) -> dict:
    """The seven-market scores, through June 22, 2025 where EIA's files end."""
    items = [(key_of(m, v), m, v, model.SEVEN, markets.MARKETS[m].name + ("" if v == model.HEADLINE[m] else f", {v} model"))
             for m in markets.ORDER for v in model.variants(m)]
    evals, _ = score(res, "model", "t_model", items, list(markets.ORDER), log)
    panel = model.read_panel(model.SEVEN)
    checks = {m: lag_check(model.hourly(m, panel).query("local_date >= @model.FIRST_TEST")) for m in markets.ORDER}
    src = "ppf.benchmark.run"
    for market, check in checks.items():
        label = markets.MARKETS[market].name
        for lag, word in ((-1, "before"), (0, "same"), (1, "after")):
            res.add(f"model.check.{market}.{word}", check[lag], fmt_num(check[lag], 2), src,
                    f"{label}: correlation of hourly changes in day-ahead with real-time changes "
                    f"{'in the same hour' if lag == 0 else 'an hour ' + word}")
    aligned = int(sum(check[0] > max(check[-1], check[1]) for check in checks.values()))
    res.add("model.check.aligned", aligned, fmt_int(aligned), src, "markets where the two prices line up best in the same hour")
    register_settings(res)
    return evals


def same_forecasts(mine: pd.DataFrame, stored: pd.DataFrame, through: pd.Timestamp) -> dict:
    """Two sets of forecasts compared row by row up to a day: how many rows both have, how many
    are identical in every predicted number, and the largest difference."""
    keys = ["zone", "ts_utc"]
    stored = stored[stored["local_date"] <= through]
    both = stored[keys + model.PRED_COLUMNS].merge(mine[keys + model.PRED_COLUMNS], on=keys, suffixes=("", "_mine"))
    gaps = np.abs(np.column_stack([both[c].to_numpy() - both[f"{c}_mine"].to_numpy() for c in model.PRED_COLUMNS]))
    return {"n": int(len(both)), "n_identical": int((gaps.max(axis=1) == 0).sum()) if len(both) else 0,
            "max_gap": float(gaps.max()) if len(both) else float("nan")}


def run_main(res: Results, log=print) -> dict:
    """The four-market window's scores, and the check that the forecasts for the months both
    windows cover came out the same (docs/plan.md, section 9)."""
    from . import extend
    src = "ppf.benchmark.run_main"
    order = list(extend.MARKETS)
    items = [(key_of(m, v), m, v, model.MAIN,
              markets.MARKETS[m].name + ", four-market window" + ("" if v == model.HEADLINE[m] else f", {v} model"))
             for m in order for v in model.variants(m)]
    evals, _ = score(res, "main.model", "t_main_model", items, order, log, src=src)

    n_all = same_all = 0
    for market in order:
        through = pd.Timestamp(extend.study_end(market))
        if through < pd.Timestamp(config.END):
            continue                    # prices before that day had gaps filled, so the forecasts may differ
        for variant in model.variants(market):
            got = same_forecasts(model.load(market, variant, model.MAIN), model.load(market, variant, model.SEVEN), through)
            k = f"main.model.same.{key_of(market, variant)}"
            note = f"{markets.MARKETS[market].name}, {variant} model, forecasts through {through:%Y-%m-%d}: "
            res.add(f"{k}.n", got["n"], fmt_int(got["n"]), f"{src}", note + "location-hours forecast in both the first study and the four-market window")
            res.add(f"{k}.identical", got["n_identical"], fmt_int(got["n_identical"]), src, note + "of those, identical in every predicted number")
            res.add(f"{k}.max_gap", got["max_gap"], fmt_usd(got["max_gap"]), src, note + "largest difference in any predicted number")
            n_all, same_all = n_all + got["n"], same_all + got["n_identical"]
            log(f"  {market} {variant}: {got['n_identical']:,} of {got['n']:,} forecasts identical to the first study's")
    res.add("main.model.same.n", n_all, fmt_int(n_all), src, "forecasts made in both the first study and the four-market window, New York and Texas through 2025")
    res.add("main.model.same.identical", same_all, fmt_int(same_all), src, "of those, identical in every predicted number")
    return evals


EXPLORE_GROUPS = {"load": "ld_", "forecast": "ldfc_", "temp": "tf_"}


def run_explore(res: Results, log=print) -> dict:
    """The exploratory model's scores against the day-ahead price, and against each market's
    headline model on the same location-hours (docs/plan.md, section 9)."""
    src = "ppf.benchmark.run_explore"
    order = list(markets.ORDER)
    items = [(m, m, model.EXPLORE, model.window_of(m), markets.MARKETS[m].name + ", exploratory model") for m in order]
    evals, _ = score(res, "explore", "t_explore", items, order, log, src=src)

    versus = {}
    for market in order:
        window = model.window_of(market)
        versus[market] = against(model.load(market, model.EXPLORE, window), model.load(market, None, window))
    passed = spreads.benjamini_hochberg([versus[m]["dm"]["p"] for m in order])
    rows = []
    for market, significant in zip(order, passed):
        v, name, k = versus[market], markets.MARKETS[market].name, f"explore.{market}.vs"
        better = bool(significant and v["dm"]["mean"] > 0)
        worse = bool(significant and v["dm"]["mean"] < 0)
        res.add(f"{k}.n_hours", v["n_hours"], fmt_int(v["n_hours"]), src, f"{name}: location-hours forecast by both the exploratory and the headline model")
        res.add(f"{k}.mae_headline", v["mae_other"], fmt_usd(v["mae_other"]), src, f"{name}: mean absolute error of day-ahead plus the headline model on those hours")
        res.add(f"{k}.mae", v["mae"], fmt_usd(v["mae"]), src, f"{name}: mean absolute error of day-ahead plus the exploratory model on those hours")
        res.add(f"{k}.change", v["change"], fmt_pct(v["change"], 1), src, f"{name}: exploratory model error relative to the headline model's")
        res.add(f"{k}.dm_p", v["dm"]["p"], p_text(v["dm"]["p"]), src, f"{name}: Diebold-Mariano p-value, exploratory against headline model, two-sided")
        res.add(f"{k}.better", better, yes_no(better), src, f"{name}: exploratory error below the headline model's, significant after Benjamini-Hochberg across the seven markets")
        res.add(f"{k}.worse", worse, yes_no(worse), src, f"{name}: exploratory error above the headline model's, significant after the same correction")
        res.add(f"explore.{market}.window", model.window_of(market), "four-market window" if model.window_of(market) == model.MAIN else "seven-market window",
                src, f"{name}: the window the exploratory model was fit and scored on")
        rows.append({"market": market, "window": model.window_of(market), "n_hours": v["n_hours"], "mae_headline": v["mae_other"],
                     "mae_explore": v["mae"], "change": v["change"], "dm_p": v["dm"]["p"], "better": better, "worse": worse,
                     "mae_da": evals[market]["mae_da"], "change_vs_da": evals[market]["mae_change"],
                     "headline_change_vs_da": v["mae_other"] / evals[market]["mae_da"] - 1.0})
        log(f"  {market}: exploratory {v['mae']:.2f} against headline {v['mae_other']:.2f} ({v['change']:+.1%}), p {v['dm']['p']:.3f}")
    table = pd.DataFrame(rows)
    store.write_table("t_explore_versus", table)
    count = lambda col: int(table[col].sum())  # noqa: E731
    lower = int((table["change"] < 0).sum())
    res.add("explore.summary.vs_lower", lower, fmt_int(lower), src, "markets where the exploratory model's error is below the headline model's, significant or not")
    res.add("explore.summary.vs_better", count("better"), fmt_int(count("better")), src, "markets where that is significant after Benjamini-Hochberg")
    res.add("explore.summary.vs_worse", count("worse"), fmt_int(count("worse")), src, "markets where the exploratory model's error is significantly above the headline model's")
    res.add("explore.summary.vs_change_best", float(table["change"].min()), fmt_pct(table["change"].min(), 1), src, "best change in error against the headline model across markets")
    res.add("explore.summary.vs_change_worst", float(table["change"].max()), fmt_pct(table["change"].max(), 1), src, "worst change in error against the headline model across markets")
    n_extra = len(features.EXPLORE_FEATURES)
    res.add("explore.settings.inputs_extra", n_extra, fmt_int(n_extra), "ppf.features", "inputs the exploratory model adds to each market's headline model")
    for group, start in EXPLORE_GROUPS.items():
        n = sum(name.startswith(start) and (group != "load" or not name.startswith("ldfc_")) for name in features.EXPLORE_FEATURES)
        res.add(f"explore.settings.inputs_{group}", n, fmt_int(n), "ppf.features", f"of those, inputs in the {group} group")
    from .ingest import tempfc
    first = pd.Timestamp(tempfc.FIRST_DAY)
    res.add("explore.settings.temp_first", str(first.date()), f"{first:%B} {first.day}, {first.year}", "ppf.ingest.tempfc", "first day of the archive of past temperature forecasts")
    res.add("explore.settings.temp_cities", len(next(iter(tempfc.CITIES.values()))), fmt_int(len(next(iter(tempfc.CITIES.values())))),
            "ppf.ingest.tempfc", "cities per market whose forecast temperatures are averaged")
    return evals


def clock_text(hour: int, minute: int) -> str:
    half = "a.m." if hour < 12 else "p.m."
    return f"{(hour - 1) % 12 + 1}:{minute:02d} {half}"


def register_settings(res: Results) -> None:
    src = "ppf.model"
    p = model.PARAMS
    res.add("model.settings.trees", p["n_estimators"], fmt_int(p["n_estimators"]), src, "trees per model")
    res.add("model.settings.learning_rate", p["learning_rate"], fmt_num(p["learning_rate"], 2), src, "learning rate")
    res.add("model.settings.leaves", p["num_leaves"], fmt_int(p["num_leaves"]), src, "leaves per tree")
    res.add("model.settings.min_rows", p["min_child_samples"], fmt_int(p["min_child_samples"]), src, "fewest rows in a leaf")
    res.add("model.settings.sampling", p["subsample"], fmt_pct(p["subsample"], 0), src, "share of rows and of columns each tree sees")
    n_prices, n_full = len(features.PRICE_FEATURES) + 1, len(model.VARIANTS["full"]) + 1
    res.add("model.settings.inputs_prices", n_prices, fmt_int(n_prices), src, "inputs to the prices model, location included")
    res.add("model.settings.inputs_full", n_full, fmt_int(n_full), src, "inputs to New York's full model, location included")
    res.add("model.settings.inputs_extra", n_full - n_prices, fmt_int(n_full - n_prices), src, "inputs only the full model has")
    res.add("model.settings.quantiles", len(model.QUANTILES), fmt_int(len(model.QUANTILES)), src, "quantiles of the premium predicted")
    n_models = 3 + len(model.QUANTILES) + len(model.EVENTS)
    res.add("model.settings.models", n_models, fmt_int(n_models), src, "models fit for each market and test month")
    res.add("model.settings.refit_months", model.REFIT_MONTHS, fmt_int(model.REFIT_MONTHS), src, "months of forecasts made by each refit")
    level = max(abs(v) for _, v in model.EVENTS.values())
    res.add("model.settings.event_level", level, fmt_usd(level, 0), src, "size of the gap in the two large-move events")
    res.add("model.settings.first_test", str(model.FIRST_TEST.date()), f"{model.FIRST_TEST:%B} {model.FIRST_TEST.year}", src, "first month forecast")
    res.add("model.settings.gap_days", model.TRAIN_GAP_DAYS, fmt_int(model.TRAIN_GAP_DAYS), src,
            "days between the last training day and the first day predicted")
    res.add("model.settings.bench_days", scores.BENCH_DAYS, fmt_int(scores.BENCH_DAYS), src, "days in the trailing benchmark window")
    res.add("model.settings.bench_min_days", scores.BENCH_MIN_DAYS, fmt_int(scores.BENCH_MIN_DAYS), src, "days of data the window needs")
    res.add("model.settings.boot_draws", scores.BOOT_DRAWS, fmt_int(scores.BOOT_DRAWS), src, "bootstrap resamples of whole days")
    res.add("model.settings.tripwire", TRIPWIRE_MAE, fmt_pct(TRIPWIRE_MAE, 0), src, "improvement over day-ahead that triggers an audit")
    for market, (hour, minute, tz) in features.DEADLINES.items():
        clock = {"America/New_York": "Eastern", "America/Chicago": "Central", "America/Los_Angeles": "Pacific"}[tz]
        res.add(f"model.settings.deadline.{market}", f"{hour:02d}:{minute:02d}", f"{clock_text(hour, minute)} {clock}", src,
                f"{markets.MARKETS[market].name} day-ahead bidding deadline on the day before")
