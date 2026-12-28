"""The numbers on the "Yesterday on the grid" page (docs/plan.md, Q12).

Everything here is read from the live store. For each market: the latest complete operating day,
its average price and largest spike, the stored forecast against what happened, and a running
tally of the same scores from the first day after the market's test period.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import config, drivers, live, markets, model, scores
from .results import Results, fmt_int, fmt_pct, fmt_usd

MIN_HOURS = 23              # hours of both prices the reference location needs for a day to count
BASELINE_LOOKBACK = 40      # days of prices read to set a day's spike level (the rule uses 30)
TRIPWIRE_CHANGE = -0.10     # a tally better than this ...
TRIPWIRE_DAYS = 30          # ... over at least this many days stops the run for a look-ahead audit
KEYS = ["zone", "ts_utc"]
OUT = config.SITE_SRC / "data" / "live"
# Why three markets stop where EIA's public copy does (docs/plan.md, section 9).
NOT_READ = {
    "pjm": "PJM's own data service needs an account, and its terms bar passing the data on.",
    "miso": "MISO's terms of use do not allow its files to be republished or fetched by a script.",
    "isone": "ISO-NE's terms give no permission to republish its files.",
}


def not_read() -> list[dict]:
    """The markets this page leaves out, each with the reason and the day its data ends."""
    from . import extend
    end = extend.EIA_LAST_DAY
    return [{"key": m, "name": markets.MARKETS[m].name,
             "reason": f"{NOT_READ[m]} {markets.MARKETS[m].name} data ends {end:%B} {end.day}, {end.year}, on EIA's public copy."}
            for m in extend.EIA_ONLY]


class Tripwire(Exception):
    """The running tally looks too good to publish without an audit."""


def table(market: str, prices: pd.DataFrame) -> pd.DataFrame:
    """Stored prices with the operating day, the hour and the premium."""
    out = live.hourly_table(market, prices)
    out["prem"] = out["rt"] - out["da"]
    return out


def latest_day(market: str, hourly: pd.DataFrame) -> pd.Timestamp | None:
    """The latest operating day with enough hours of both prices at the reference location."""
    ref = hourly[(hourly["zone"] == markets.MARKETS[market].reference) & hourly["da"].notna() & hourly["rt"].notna()]
    counts = ref.groupby("local_date").size()
    full = counts.index[counts >= MIN_HOURS]
    return pd.Timestamp(full.max()) if len(full) else None


def day_summary(market: str, hourly: pd.DataFrame, day: pd.Timestamp) -> dict:
    """Average prices at the reference location, and the day's spikes by rule H1 at every location.

    Only prices up to the day itself are read, so a later price cannot move the spike level.
    """
    day = pd.Timestamp(day)
    recent = hourly[(hourly["local_date"] >= day - pd.Timedelta(days=BASELINE_LOOKBACK)) & (hourly["local_date"] <= day)]
    flagged = drivers.flag_hourly(recent.reset_index(drop=True))
    today = flagged[(flagged["local_date"] == day) & flagged["rt"].notna()]
    ref = today[today["zone"] == markets.MARKETS[market].reference]
    spikes = today[today["rt_spike"]]
    pool = spikes if len(spikes) else today
    top = pool.loc[pool["rt"].idxmax()]
    return {"day": day, "avg_rt": float(ref["rt"].mean()), "avg_da": float(ref["da"].mean()),
            "n_hours": int(len(ref)), "n_locations": int(today["zone"].nunique()), "n_spikes": int(len(spikes)),
            "top_is_spike": bool(len(spikes)), "top_price": float(top["rt"]), "top_zone": str(top["zone"]),
            "top_hour": int(top["local_hour"]), "top_utc": top["ts_utc"], "top_usual": float(top["baseline"])}


def scored(market: str, hourly: pd.DataFrame, forecasts: pd.DataFrame) -> pd.DataFrame:
    """Every location-hour that has both a stored forecast and an outcome, with the trailing-year
    base rate of the direction and whether the forecast was made before its day was over."""
    rows = hourly.merge(forecasts, on=KEYS, how="inner")
    rows = rows[rows["prem"].notna() & rows["prem_mean"].notna()].reset_index(drop=True)
    if rows.empty:
        return rows.assign(base_up=np.nan, on_the_day=False)
    bench = scores.trailing_benchmark(market, hourly, only_from=rows["local_date"].min())
    rows = rows.merge(bench[["zone", "local_date", "base_up"]], on=["zone", "local_date"], how="left")
    tz = markets.MARKETS[market].tz
    day_end = (rows["local_date"] + pd.Timedelta(days=1)).dt.tz_localize(tz).dt.tz_convert("UTC")
    rows["on_the_day"] = (rows["made_utc"] < day_end).to_numpy()
    return rows


def _errors(rows: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    prem = rows["prem"].to_numpy()
    return np.abs(prem), np.abs(prem - rows["prem_mean"].to_numpy())


def day_scores(rows: pd.DataFrame, day: pd.Timestamp) -> dict | None:
    """One day's errors over every location, and how often the call on direction was right."""
    r = rows[rows["local_date"] == pd.Timestamp(day)]
    if r.empty:
        return None
    err_da, err_model = _errors(r)
    call_up = r["p_up"].to_numpy() >= 0.5
    was_up = r["prem"].to_numpy() > 0
    return {"n_hours": int(len(r)), "mae_da": float(err_da.mean()), "mae_model": float(err_model.mean()),
            "change": float(err_model.mean() / err_da.mean() - 1.0), "direction": float((call_up == was_up).mean())}


def tally(rows: pd.DataFrame) -> dict:
    """The same scores over every scored day. Descriptive only: no test is attached."""
    err_da, err_model = _errors(rows)
    days = pd.DatetimeIndex(rows["local_date"])
    by_day = pd.DataFrame({"da": err_da, "model": err_model}).groupby(days).mean()
    prem = rows["prem"].to_numpy()
    known = rows["base_up"].notna().to_numpy()
    skill = float("nan")
    if known.any():
        skill = scores.brier_skill(model.event(prem[known], "up"), rows.loc[known, "p_up"].to_numpy(),
                                   rows.loc[known, "base_up"].to_numpy(), days[known])["bss"]
    return {"n_days": int(len(by_day)), "n_hours": int(len(rows)), "first": days.min(), "last": days.max(),
            "span_days": int((days.max() - days.min()).days) + 1,
            "mae_da": float(err_da.mean()), "mae_model": float(err_model.mean()),
            "change": float(err_model.mean() / err_da.mean() - 1.0),
            "days_lower": int((by_day["model"] < by_day["da"]).sum()),
            "cover90": scores.coverage(prem, rows["prem_q05"].to_numpy(), rows["prem_q95"].to_numpy()),
            "bss": skill, "n_on_the_day": int(rows.loc[rows["on_the_day"], "local_date"].nunique())}


def check_tripwire(market: str, tallied: dict) -> None:
    if tallied["n_days"] >= TRIPWIRE_DAYS and tallied["change"] < TRIPWIRE_CHANGE:
        raise Tripwire(f"{market}: the model cut the day-ahead error by {-tallied['change']:.1%} over "
                       f"{tallied['n_days']} days. Audit the inputs for look-ahead before publishing.")


def _series(values) -> list:
    return [None if pd.isna(v) else round(float(v), 2) for v in values]


def chart(market: str, hourly: pd.DataFrame, forecasts: pd.DataFrame, day: pd.Timestamp) -> dict:
    """The reference location hour by hour: day-ahead, the forecast with its range, and real-time."""
    ref = hourly[(hourly["zone"] == markets.MARKETS[market].reference) & (hourly["local_date"] == pd.Timestamp(day))]
    ref = ref.sort_values("ts_utc").merge(forecasts, on=KEYS, how="left")
    return {"hours": list(range(len(ref))), "clock": [int(h) for h in ref["local_hour"]],
            "da": _series(ref["da"]), "rt": _series(ref["rt"]),
            "pred": _series(ref["da"] + ref["prem_mean"]),
            "lo": _series(ref["da"] + ref["prem_q05"]), "hi": _series(ref["da"] + ref["prem_q95"])}


def by_month(rows: pd.DataFrame) -> list[dict]:
    err_da, err_model = _errors(rows)
    month = pd.DatetimeIndex(rows["local_date"]).to_period("M").astype(str)
    g = pd.DataFrame({"month": month, "da": err_da, "model": err_model, "day": rows["local_date"].to_numpy()}).groupby("month")
    out = g.agg(mae_da=("da", "mean"), mae_model=("model", "mean"), n_days=("day", "nunique")).reset_index()
    return [{"month": r.month, "mae_da": round(r.mae_da, 2), "mae_model": round(r.mae_model, 2),
             "change": float(r.mae_model / r.mae_da - 1.0), "n_days": int(r.n_days)} for r in out.itertuples()]


def date_text(day: pd.Timestamp) -> str:
    return f"{day:%B} {day.day}, {day.year}"


def clock_text(hour: int) -> str:
    half = "a.m." if hour < 12 else "p.m."
    return f"{(hour - 1) % 12 + 1}:00 {half}"


def signed_pct(value: float) -> str:
    text = fmt_pct(abs(value))
    return ("-" if value < 0 and text != "0.0%" else "+") + text


def _register(res: Results, market: str, summary: dict, today: dict | None, tallied: dict | None) -> None:
    name = markets.MARKETS[market].name
    ref = markets.label(market, markets.MARKETS[market].reference)

    def add(key, value, text, source, note):
        res.add(f"live.{market}.{key}", value, text, f"ppf.yesterday.{source}", f"{name}: {note}")

    day = summary["day"]
    add("day", f"{day:%Y-%m-%d}", date_text(day), "latest_day", "latest operating day with both prices at the reference location")
    add("avg_rt", summary["avg_rt"], fmt_usd(summary["avg_rt"]), "day_summary", f"mean real-time price that day at {ref}")
    add("avg_da", summary["avg_da"], fmt_usd(summary["avg_da"]), "day_summary", f"mean day-ahead price that day at {ref}")
    add("n_spikes", summary["n_spikes"], fmt_int(summary["n_spikes"]), "day_summary", "location-hours that day at or above the spike level (rule H1)")
    kind = "highest spike" if summary["top_is_spike"] else "highest hourly real-time price (no spike)"
    add("top_price", summary["top_price"], fmt_usd(summary["top_price"]), "day_summary", f"{kind} that day")
    add("top_where", summary["top_zone"], markets.label(market, summary["top_zone"]), "day_summary", "where that price was")
    add("top_hour", summary["top_hour"], clock_text(summary["top_hour"]), "day_summary", "start of the hour of that price, market clock")
    if today is not None:
        add("day_hours", today["n_hours"], fmt_int(today["n_hours"]), "day_scores", "location-hours scored that day")
        add("day_mae_da", today["mae_da"], fmt_usd(today["mae_da"]), "day_scores", "mean absolute error of the day-ahead price that day, all locations")
        add("day_mae_model", today["mae_model"], fmt_usd(today["mae_model"]), "day_scores", "the same for day-ahead plus the model's mean premium")
        add("day_change", today["change"], signed_pct(today["change"]), "day_scores", "model error relative to day-ahead error that day, negative is better")
        add("day_direction", today["direction"], fmt_pct(today["direction"]), "day_scores", "share of hours that day with the model's direction call right")
    if tallied is not None:
        add("tally_days", tallied["n_days"], fmt_int(tallied["n_days"]), "tally", "operating days scored since the test period")
        add("tally_first", f"{tallied['first']:%Y-%m-%d}", date_text(tallied["first"]), "tally", "first day of the tally")
        add("tally_span", tallied["span_days"], fmt_int(tallied["span_days"]), "tally",
            "calendar days from the first scored day to the last; the gap to the days scored is days with no forecast or no prices")
        add("tally_hours", tallied["n_hours"], fmt_int(tallied["n_hours"]), "tally", "location-hours in the tally")
        add("tally_mae_da", tallied["mae_da"], fmt_usd(tallied["mae_da"]), "tally", "mean absolute error of the day-ahead price over the tally")
        add("tally_mae_model", tallied["mae_model"], fmt_usd(tallied["mae_model"]), "tally", "the same for day-ahead plus the model's mean premium")
        add("tally_change", tallied["change"], signed_pct(tallied["change"]), "tally", "model error relative to day-ahead error over the tally, negative is better")
        add("tally_days_lower", tallied["days_lower"], fmt_int(tallied["days_lower"]), "tally", "days on which the model's error was the lower one")
        add("tally_cover90", tallied["cover90"], fmt_pct(tallied["cover90"]), "tally", "share of outcomes inside the model's 5% to 95% range")
        add("tally_on_the_day", tallied["n_on_the_day"], fmt_int(tallied["n_on_the_day"]), "tally", "scored days whose forecast was made before the day ended")
        if not np.isnan(tallied["bss"]):
            add("tally_bss", tallied["bss"], signed_pct(tallied["bss"]), "tally", "Brier skill of the direction probability against the trailing-year base rate")


def study_change(study: Results | None, market: str) -> float | None:
    """The same model's change in error over the four-market window's test period, for comparison."""
    key = f"main.model.{'nyiso_prices' if market == 'nyiso' else market}.mae_change"     # New York runs the prices model live
    return None if study is None or key not in study.entries else float(study.value(key))


def run(res: Results, root=None, out=None, now: pd.Timestamp | None = None, markets_: list[str] | None = None,
        log=print, study: Results | None = None, why: dict[str, dict] | None = None, **kwargs) -> dict:
    """Register every live number and write the page's data. Returns what was written. `why` holds each market's
    explanation from ppf.causes_live, and is used only for the day it is about."""
    from . import causes_live
    wanted = kwargs.pop("markets", None) or markets_ or live.MARKETS
    now = now or pd.Timestamp.now(tz="UTC")
    status = live.read_status(root)
    done, skipped, tops = [], not_read(), []
    for market in wanted:
        info = markets.MARKETS[market]
        prices = live.read("prices", market, root)
        hourly = table(market, prices) if len(prices) else None
        day = latest_day(market, hourly) if hourly is not None else None
        if day is None:
            skipped.append({"key": market, "name": info.name, "reason": "No complete day is in the store yet."})
            continue
        forecasts = live.read("forecasts", market, root)
        rows = scored(market, hourly, forecasts)
        rows = rows[rows["local_date"] <= day]
        summary = day_summary(market, hourly, day)
        today = day_scores(rows, day)
        tallied = tally(rows) if len(rows) else None
        if tallied is not None:
            check_tripwire(market, tallied)
        _register(res, market, summary, today, tallied)
        answer = (why or {}).get(market)
        if answer is not None and answer["day"] != f"{day:%Y-%m-%d}":
            answer = None
        explained = causes_live.register(res, market, answer, summary["top_zone"], summary["top_is_spike"])
        tops.append((summary["top_price"], market, summary))
        notes = status.get(market, {})
        made = forecasts.loc[live.local_days(market, forecasts["ts_utc"]) == day, "made_utc"]
        done.append({
            "key": market, "name": info.name, "region": info.region, "clock": info.clock,
            "reference": markets.label(market, info.reference),
            "day": f"{day:%Y-%m-%d}", "day_text": date_text(day),
            "rt_version": notes.get("days", {}).get(f"{day:%Y-%m-%d}", {}).get("rt", ""),
            "error": notes.get("error"),
            "top_is_spike": summary["top_is_spike"], "scored": today is not None, "tallied": tallied is not None,
            "has_skill": tallied is not None and not np.isnan(tallied["bss"]),
            "made_utc": f"{made.min():%Y-%m-%dT%H:%M:%SZ}" if len(made) else None,
            "change": None if tallied is None else tallied["change"],
            "study_change": study_change(study, market), "why": explained,
            "chart": chart(market, hourly, forecasts, day),
            "months": by_month(rows) if len(rows) else [],
        })
        log(f"  {market}: {day:%Y-%m-%d}, real-time averaged {fmt_usd(summary['avg_rt'])} at {info.reference}"
            + ("" if tallied is None else f", tally {signed_pct(tallied['change'])} over {tallied['n_days']} days"))
    overall = None
    if tops:
        price, market, summary = max(tops, key=lambda t: t[0])
        n_spiking = sum(1 for _, _, s in tops if s["n_spikes"] > 0)
        src, name = "ppf.yesterday.run", markets.MARKETS[market].name
        res.add("live.summary.top_price", price, fmt_usd(price), src, "highest hourly real-time price in any market's latest day")
        res.add("live.summary.top_market", market, name, src, "the market that price was in")
        res.add("live.summary.top_where", summary["top_zone"], markets.label(market, summary["top_zone"]), src, "the location that price was at")
        res.add("live.summary.spike_markets", n_spiking, fmt_int(n_spiking), src, "markets with at least one spike hour in their latest day")
        overall = {"top_market": market, "top_is_spike": summary["top_is_spike"], "spike_markets": n_spiking}
    res.add("live.markets_updated", len(done), fmt_int(len(done)), "ppf.yesterday.run", "markets with a complete day in the live store")
    res.add("live.updated", f"{now:%Y-%m-%dT%H:%M:%SZ}", f"{date_text(now)} at {now:%H:%M} UTC", "ppf.yesterday.run",
            "when the live numbers were last computed")
    payload = {"updated_utc": f"{now:%Y-%m-%dT%H:%M:%SZ}", "summary": overall, "markets": done, "not_updated": skipped}
    folder = Path(out or OUT)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "yesterday.json").write_text(json.dumps(payload, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")
    return payload
