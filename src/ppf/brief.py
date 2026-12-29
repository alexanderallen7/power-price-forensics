"""A one-page fact sheet for one week, to write a short note from.

It takes the week's three biggest price events over the four markets and says what the daily page's rules can say
about each: what kind of spike it was, which lines carried the congestion, and what is left over. The fit is the
one that sees only the 90 days before an event. Every sentence is a fixed template filled with computed numbers.
`python -m ppf brief --week 2026-12-28` writes the sheet to notes/facts, where ppf.notes finds its numbers.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from . import cases, causes, causes_live, causes_report, clean, config, drivers, line_names, live, markets, weights, yesterday
from .ingest import caiso_causes, daily, nyiso_causes, spp_causes
from .results import fmt_int, fmt_num, fmt_pct, fmt_usd, in_words

BIGGEST = 3
BEFORE, AFTER = 45, 10          # days of prices read before the week, for the usual price, and after it, for an event that runs on
HOUR = pd.Timedelta(hours=1)
KIND = {"local": "Local.", "both": "Both local and market-wide.", "market-wide": "Market-wide."}
usd = causes_report.usd


def week_of(day: date) -> tuple[date, date]:
    """The Monday and the Sunday around a day."""
    first = day - timedelta(days=day.weekday())
    return first, first + timedelta(days=6)


def spots(market: str, n: int = 2) -> str:
    if market == "ercot":
        return "hub or zone" if n == 1 else "hubs and zones"
    return ("zone" if market == "nyiso" else "hub") + ("" if n == 1 else "s")


# ---------------------------------------------------------------------------------------------
# What happened
# ---------------------------------------------------------------------------------------------

def week_in(market: str, first: date, last: date, root=None) -> tuple[pd.DataFrame, pd.DataFrame, dict | None]:
    """The market's events that began in the week, their spike hours, and the week in a few numbers."""
    prices = live.read("prices", market, root)
    hourly = yesterday.table(market, prices) if len(prices) else None
    none = pd.DataFrame()
    if hourly is None:
        return none, none, None
    day = hourly["local_date"]
    near = hourly[(day >= pd.Timestamp(first) - pd.Timedelta(days=BEFORE)) & (day <= pd.Timestamp(last) + pd.Timedelta(days=AFTER))]
    if near.empty:
        return none, none, None
    flagged = drivers.flag_hourly(near.reset_index(drop=True))
    week = flagged[flagged["local_date"].between(pd.Timestamp(first), pd.Timestamp(last)) & flagged["rt"].notna()]
    if week.empty:
        return none, none, None
    at = week[week["zone"] == markets.MARKETS[market].reference]
    top = week.loc[week["rt"].idxmax()]
    numbers = {"rt": at["rt"].mean(), "da": at["da"].mean(), "top": top["rt"], "zone": top["zone"], "at": top["ts_utc"],
               "spikes": int(week["rt_spike"].sum()), "days": int(at["local_date"].nunique())}
    if not week["rt_spike"].any():
        return none, none, numbers
    found = causes.find(market, flagged)
    began = clean.local_parts(found.table["start_utc"], markets.MARKETS[market].tz)["local_date"]
    events = found.table[began.between(pd.Timestamp(first), pd.Timestamp(last)).to_numpy()].reset_index(drop=True)
    return events, found.hours[found.hours["event"].isin(events["event"])], numbers


def _tables(market: str, first: date, last: date, files, root, now: pd.Timestamp) -> causes_live.Tables:
    wanted = {d.date() for d in pd.date_range(first, last)}
    if market == "ercot":
        if not wanted <= causes_live.held_days(market, root, "parts"):
            raise daily.NotPosted("the parts of the price on these days are not stored")
        return causes_live.texas_tables(root, first - timedelta(days=causes_live.TEXAS_BACK))
    if market not in causes_live.STORED:
        return causes_live.nyiso_tables(files, pd.Timestamp(last), now)
    held = causes_live.held_days(market, root)
    if not wanted <= held or min(held) > first - timedelta(days=weights.FORWARD):
        raise daily.NotPosted("the line costs for these days are not stored")
    return causes_live.read_stored(market, root, first - timedelta(days=causes_live.WINDOW))


def explained(market: str, event, hours: pd.DataFrame, files, root, now: pd.Timestamp, study, resamples: int) -> dict:
    """What the daily page's rules say about one event at the location where it was largest."""
    mine = hours[(hours["event"] == event.event) & hours["headline"]]
    days = clean.local_parts(mine["ts_utc"], markets.MARKETS[market].tz)["local_date"]
    t = _tables(market, days.min().date(), days.max().date(), files, root, now)
    return causes_live.explain_hours(market, t, event.zone, mine[["ts_utc", "rt", "baseline"]].reset_index(drop=True),
                                     *causes_live.fit_rules(market, study), resamples)


# ---------------------------------------------------------------------------------------------
# What the sheet says
# ---------------------------------------------------------------------------------------------

def _posted(files, series: str, folder: str) -> set[str] | None:
    """Names of the files SPP has in a folder, or None when its list can't be read. The sheet is worth having without it."""
    try:
        return {x["name"] for x in json.loads(files.raw(daily.spp_list_url(spp_causes.FOLDER[series], folder)))}
    except Exception:                       # noqa: BLE001
        return None


def links(market: str, first: date, last: date, files=None) -> list[tuple[str, str]]:
    """The operator's own files behind an event. SPP posts some daily files days late, and one now and then never. Those
    are replaced by the page and the folder that hold the day's 5-minute files, since SPP's folders have no address."""
    if market == "nyiso":
        months = sorted({(first.year, first.month), (last.year, last.month)})
        return [(f"{what} for {pd.Timestamp(y, m, 1):%B %Y}", nyiso_causes.month_url(dataset, y, m)) for y, m in months
                for what, dataset in (("5-minute prices", "prices"), ("line costs", "lines"), ("reserve prices", "reserve_prices"))]
    if market == "caiso":
        return [(what, caiso_causes.month_url(series, first, last)) for what, series in
                (("5-minute prices", "prices"), ("costs of limits on groups of lines", "nomograms"), ("costs of other limits", "flowgates"), ("operating reserves", "reserves"))]
    if market == "spp":
        out, lists = [], {}
        for d in pd.date_range(first, last):
            folder = f"/{d:%Y}/{d:%m}/By_Day"
            for what, series, stem in (("5-minute prices", "prices", "RTBM-LMP-DAILY-SL"), ("line costs", "lines", "RTBM-DAILY-BC"),
                                       ("reserve prices", "reserves", "RTBM-MCP-DAILY")):
                name, what = f"{stem}-{d:%Y%m%d}.csv", f"{what} for {d:%B} {d.day}"
                if files is not None and (series, folder) not in lists:
                    lists[series, folder] = _posted(files, series, folder)
                there = lists.get((series, folder))
                if there is None or name in there:
                    out.append((what, spp_causes.file_url(series, f"{folder}/{name}")))
                else:
                    out.append((f"{what}, in the folder {d:%Y/%m}/By_Interval/{d:%d}", f"https://portal.spp.org/pages/{spp_causes.FOLDER[series]}"))
        return out
    return [(f"{what} ({code})", f"https://www.ercot.com/mp/data-products/data-product-details?id={code}") for what, code in
            (("prices", "NP6-905-CD"), ("the price every location shares", "NP6-322-CD"), ("line limits", "NP6-86-CD"))]


def _gap(value: float) -> str:
    return "at its usual level" if abs(value) < 0.5 else f"{usd(abs(value))} {'above' if value > 0 else 'below'} its usual level"


def _reserves(market: str, a: dict) -> str:
    held = causes_live.RESERVES[market] == "held"
    text = (lambda v: f"{fmt_num(v)}% of demand") if held else fmt_usd
    what, side, high = ("Operating reserves held", "over", "low") if held else ("Reserve prices", "under", "high")
    if a["reserves"] is None:
        return f"{what}: no figures for the highest hour."
    return (f"{what}: {'unusually ' + high if a['reserves'] else 'not unusually ' + high} in the highest hour, at {text(a['reserve'])}. "
            f"{fmt_pct(0.95, 0)} of the hours in the 30 days before were {side} {text(a['reserve_line'])}.")


def _why_not(a: dict) -> str:
    """The one reason the page would give, the plainest first."""
    reason = next(r for r in causes_live.REASONS if r in a["fails"])
    if reason == "files":
        return "ERCOT's open page keeps what each line's limit cost for only seven days"
    return {"paired": f"usable line costs cover only {fmt_pct(a['matched'], 0)} of its hours",
            "close": f"the lines at their limit add up to {usd(a['predicted'])} against a congestion charge of {usd(a['matched_charge'])}",
            "fit": f"the line costs have not explained this location's prices well over the 90 days before (R-squared {fmt_num(a['r2'], 2)})",
            "top": "no single line clearly carried a third of the charge",
            "market": "since 2022, fits that see only the days before have explained too little of this market's congestion to name a line"}[reason]


def _event(n: int, market: str, event, a: dict | None, trouble: str | None, files=None) -> tuple[list[str], str | None]:
    """One event's part of the sheet, and its line under what could not be explained."""
    m, spot = markets.MARKETS[market], causes_report.place(market, event.zone)
    first, last = (t.tz_convert(m.tz).tz_localize(None).normalize() for t in (event.start_utc, event.end_utc - HOUR))
    title = f"{m.name}, {spot}, {causes_report.days_text(first, last)}"
    total = len(m.locations)
    lines = [f"### {n}. {title}", "",
             f"- Size: {usd(event.size)} more than usual for one megawatt, over {fmt_int(event.hours)} hour{'s' if event.hours != 1 else ''}.",
             f"- Highest hour: {fmt_usd(event.peak)} on {cases.when(event.peak_utc, m.tz)} {m.clock} time. The usual price was {fmt_usd(event.usual)}.",
             f"- Where: {fmt_int(event.locations)} of the market's {fmt_int(total)} {spots(market, total)} spiked. This is the one where prices rose the most."]
    left = None
    if a is None:
        lines.append(f"- {trouble}")
        left = f"{title}: {trouble[0].lower() + trouble[1:]}"
    else:
        lines.append(f"- Kind: {KIND[a['kind']]} Congestion was {_gap(a['congestion_above'])}, and the part of the price every location shares was {_gap(a['shared_above'])}.")
        for x in a["lines"]:
            names = " and ".join(line_names.full(market, y) for y in [x["line"], *x["together"]])
            lines.append(f"- {names[0].upper() + names[1:]}: {usd(x['dollars'])} of the congestion charge, with a range of {usd(x['low'])} to {usd(x['high'])}.")
        if a["named"]:
            lines.append(f"- Not accounted for by any line: {usd(a['unexplained'])} of the {usd(a['congestion'])} congestion charge.")
        elif "files" in a["fails"]:
            lines.append(f"- The line behind it was not checked: {_why_not(a)}.")
            left = f"{title}: the line behind it was not checked. {_why_not(a)}."
        elif a["kind"] != "market-wide":
            lines.append(f"- Not explained by public data: {_why_not(a)}.")
            left = f"{title}: {_why_not(a)}."
        else:
            left = f"{title}: congestion was {fmt_pct(causes.SHARED_MAX, 0)} of the rise or less, and these files do not show why power was short or costly."
        lines.append(f"- {_reserves(market, a)}")
    lines.append("- Files: " + ", ".join(f"[{what}]({url})" for what, url in links(market, first.date(), last.date(), files)) + ".")
    return lines + [""], left


def make(day: date, files=None, root=None, now: pd.Timestamp | None = None, study=None, log=print,
         resamples: int = weights.RESAMPLES, markets_: tuple[str, ...] = ("nyiso", "ercot", "spp", "caiso")) -> str:
    """The sheet for the week around a day, as Markdown."""
    first, last = week_of(day)
    now = now or pd.Timestamp.now(tz="UTC")
    found, hours, week = [], {}, {}
    for market in markets_:
        events, hours[market], week[market] = week_in(market, first, last, root)
        found += [(market, e) for e in events.itertuples()]
        log(f"  {market}: {len(events)} events")
    if not any(week.values()):
        raise ValueError(f"the store has no prices for {first} to {last}")
    found.sort(key=lambda x: -x[1].size)
    text = [f"# Fact sheet: {causes_report.days_text(pd.Timestamp(first), pd.Timestamp(last))}", "",
            f"Made by `python -m ppf brief` on {now:%B} {now.day}, {now.year}. A note can use any number here.", "",
            f"## The {'biggest event' if len(found) == 1 else 'biggest events'} of the week", ""]
    if not found:
        text += ["No location in any market had a spike.", ""]
    left = []
    for n, (market, e) in enumerate(found[:BIGGEST], start=1):
        answer, trouble = None, f"This project does not explain {markets.MARKETS[market].name}'s prices yet."
        if market in causes_live.EXPLAINED:
            try:
                answer = explained(market, e, hours[market], files, root, now, study, resamples)
            except Exception as exc:                # one market's files must not cost the whole sheet
                log(f"  {market}: {type(exc).__name__}: {exc}")
                trouble = "No explanation: the files for these days are not stored, or could not be read."
        part, open_ = _event(n, market, e, answer, trouble, files)
        text += part
        left += [open_] if open_ else []
    text += ["## What it could not explain", ""] + [f"- {x}" for x in left]
    more = {m: sum(x[0] == m for x in found[BIGGEST:]) for m in markets_}
    if sum(more.values()):
        text.append("- Smaller events, not looked at: " + in_words([f"{markets.MARKETS[m].name} had {fmt_int(k)} more" for m, k in more.items() if k]) + ".")
    if text[-1] == "":
        text.append("- Nothing on this sheet.")
    text += ["", "## The week in each market", "", "| Market | Average real-time price | Average day-ahead price | Highest hour | Where and when | Spike hours, all locations |",
             "|---|---|---|---|---|---|"]
    for market, w in week.items():
        m = markets.MARKETS[market]
        if w is None:
            text.append(f"| {m.name} | no prices stored | | | | |")
            continue
        short = "" if w["days"] == 7 else f" ({w['days']} of 7 days stored)"
        text.append(f"| {m.name}{short} | {fmt_usd(w['rt'])} | {fmt_usd(w['da'])} | {fmt_usd(w['top'])} | {causes_report.place(market, w['zone'])}, {cases.when(w['at'], m.tz)} | {fmt_int(w['spikes'])} |")
    text += ["", f"Average prices are at {in_words([f'{causes_report.place(m, markets.MARKETS[m].reference)} ({markets.MARKETS[m].name})' for m in markets_])}. "
             "All prices are dollars per megawatt-hour. An event belongs to the week it began in. Dollars by line come from a fit that saw only the 90 days before.", ""]
    return "\n".join(text)


def write(day: date, files=None, root=None, now: pd.Timestamp | None = None, study=None, log=print,
          resamples: int = weights.RESAMPLES, markets_: tuple[str, ...] = ("nyiso", "ercot", "spp", "caiso"), folder: Path | None = None) -> Path:
    text = make(day, files, root, now, study, log, resamples, markets_)
    path = Path(folder or config.NOTES) / "facts" / f"{week_of(day)[0]:%Y-%m-%d}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    log(f"brief: {path}")
    return path
