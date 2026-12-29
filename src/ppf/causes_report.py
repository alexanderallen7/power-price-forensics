"""Turns what causes_study.py stored into registered numbers and the words that go with them.

Every number on the pages about causes is registered here. Names, kinds and the monitors' reasons are
words, and go to site/data/causes/ next to the key of the numbers they belong to. Both come out of one
pass over the stored tables, so they cannot drift apart.
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd

from . import (cases, causes, causes_data, causes_study, checks, clean, compare, config, direct, line_names, markets, monitors, pairing, root_causes,
               sitedata, store, weights)
from .ingest import caiso_causes, ercot_years
from .ingest.caiso_causes import set_for_outage
from .results import Results, fmt_int, fmt_num, fmt_pct, fmt_usd

SRC = "ppf.causes_report.register"
SHOWN = 0.03                # a line is listed when it carried at least this share of the charge
UNSURE = 0.10               # and when it carried at least this share, if its range reaches zero
APART = 0.01                # a card says so when its two parts are this far from adding up to the rise, as a share of it
RARE_NAMED = 3              # lines too rare to weigh that are named, the costliest first
ENOUGH = 20                 # scored entries a market needs before a percentage is given
MAIN_SPAN, PENALTY_SPAN = "2022 on", str(causes.PENALTY_YEAR)
KINDS = ("local", "both", "market-wide")
FIT_NOTE = {"main": "each day predicted from the 45 days before and after it",
            "week": "the same with the days next to it hidden as well",
            "forward": "each day predicted from the 90 days before it only",
            "main30": "each day predicted from the 30 days before and after it",
            "main90": "each day predicted from the 90 days before and after it"}


def usd(value: float) -> str:
    return fmt_usd(value, 0)


def megawatts(value: float) -> str:
    return f"{fmt_int(value)} MW"


UNITS = {"reserves": fmt_usd, "held": lambda v: f"{fmt_num(v)}%", "demand": lambda v: f"{fmt_num(v)}%", "renewables": megawatts, "plants": megawatts, "imports": megawatts}
MEANS = {"reserves": "highest price of any reserve or regulation product, mean over the hour",
         "demand": "demand above the forecast posted the morning before",
         "renewables": "wind and solar output less the forecast",
         "plants": "plant capacity on outage", "imports": "scheduled flow in, net",
         "held": "operating reserves held, in percent of demand, mean over the hour"}
OWN_MEANS = {"caiso": {"demand": "demand above the forecast made the day before", "imports": "power in less power out over every tie"},
             "ercot": {"reserves": "price of reserves, mean over the hour: ERCOT's adder for them through December 4, 2025, and the highest price of any reserve or regulation product since",
                       "demand": "demand above the forecast made the day before", "imports": "power in less power out over ERCOT's ties"}}
SHARED_IS = {"ercot": "the system price and what ERCOT adds to it"}          # the shared part of the price. Elsewhere it is energy and losses
# California's alerts from the mildest to the most serious. Notices use one set of names through 2021 and another from 2022 on.
ALERTS = {"Flex Alert": "Flex Alert", "transmission emergency": "transmission emergency", "Alert": "grid alert", "EEA Watch": "energy emergency watch",
          "Warning": "grid warning", "EEA 1": "energy emergency alert 1", "EEA 2": "energy emergency alert 2",
          "Stage 2 emergency": "stage 2 emergency", "EEA 3": "energy emergency alert 3"}
AREAS = {"SP-15": "Southern California", "NP-15": "Northern California", "ZP-26": "central California"}      # what each hub is the price for
# Texas's load zones that are named after the utility they serve, and where that is
UTILITIES = {"LZ_AEN": ("Austin Energy", None), "LZ_CPS": ("CPS Energy", "San Antonio"), "LZ_LCRA": ("LCRA", "central Texas"), "LZ_RAYBN": ("Rayburn", "northeast Texas")}
CLOSE = 0.02                # dollars the split of a Texas price may leave where nothing is local: the cents of the prices, rounded
TOGETHER = pd.Timedelta(days=90)        # events of one line that began this close together are counted as one stretch
SMALL = 0.05                # a price of reserves below this share of the price of power is counted as small
# When the last order to cut customers off in the February 2021 storm had been called back. That was just before midnight (2021 report, page 11).
CUTS_END = pd.Timestamp("2021-02-18", tz="America/Chicago")
# What a line over its limit costs under New York's tariff (Market Services Tariff, section 17.1.4), in use since the date after it (2023 report).
STEPS, STEPS_FROM = (200.0, 350.0, 600.0, 1500.0, 2500.0, 4000.0), pd.Timestamp("2023-11-14")
# ERCOT's cap on offers and the day each figure came into force: $9,000 into the storm of February 2021, the lower cap of $2,000 for the
# rest of that year once the storm's high gas prices were over (2021 report, pages 11, 12 and 40), and $5,000 since (2022 report, page 51)
CAPS = ((9000.0, "2021-01-01"), (2000.0, "2021-03-03"), (5000.0, "2022-01-01"))
# The periods ERCOT's charge for scarce reserves is summed over, apart from the February 2021 storm. "new" is the months for which
# the monitor puts a cost on ERCOT's new reserve product (2023 report, page 57). On January 1, 2022 the charge was changed to rise
# sooner as reserves run down, and its top was cut (2022 report, page 51). It ended when December 5, 2025 began.
CHARGE_PERIODS = {"2021": ("2021-02-21", "2021-12-31"), "2022": ("2022-01-01", "2022-12-31"), "early_2023": ("2023-01-01", "2023-06-09"),
                  "new": ("2023-06-10", "2023-11-30"), "later": ("2023-12-01", "2025-12-04")}
# The months of 2022 whose charges the monitor puts mainly down to shortages (2022 report, page 51)
SHORT_MONTHS = ("2022-02", "2022-07")
# What a line that California ISO lets go over its limit costs: its cap on offers (tariff, section 27.4.3.2.2), or twice that on days
# when its higher cap applies (its training on Order 831, April 28, 2021, page 34)
RELAXED = (1000.0, 2000.0)


def days_text(first: pd.Timestamp, last: pd.Timestamp) -> str:
    """A run of days in words: "June 24, 2025" or "December 23 to 25, 2022"."""
    full = lambda d: f"{d:%B} {d.day}, {d.year}"      # noqa: E731
    if first == last:
        return full(first)
    if first.year != last.year:
        return f"{full(first)} to {full(last)}"
    return f"{first:%B} {first.day} to {'' if first.month == last.month else f'{last:%B} '}{last.day}, {last.year}"


def place(market: str, zone: str) -> str:
    return {x.key: x.label for x in markets.MARKETS[market].locations}[zone]


def whereabouts(market: str, zone: str) -> dict:
    """A location for a sentence: its name, the words that put something there, and the city it is around. For
    one of California's hubs, or a Texas utility's zone, it is the part of the state."""
    name = place(market, zone)
    if zone in UTILITIES:
        name, city = UTILITIES[zone]
        return {"place": name, "where": f"in {name}'s zone", "city": city}
    if market == "ercot" and zone.startswith("LZ_"):
        return {"place": name, "where": f"in the {name}", "city": None}
    if market == "caiso":
        return {"place": name, "where": f"at {name}", "city": AREAS[zone]}
    if market != "nyiso":
        return {"place": name, "where": f"at the {name}", "city": None}
    city = config.NYISO_ZONES[zone][2]
    if zone in ("N.Y.C.", "LONGIL"):
        return {"place": name, "where": f"{'in' if zone == 'N.Y.C.' else 'on'} {name}", "city": None}
    return {"place": name, "where": f"in the {name} zone", "city": city}


def share_text(share: float) -> str:
    """A share of the rise in whole percent. One that would round to a cutoff between the kinds gets another digit, since
    "25%" reads as market-wide and 25.2% is not."""
    cutoffs = (causes.SHARED_MAX, causes.LOCAL_MIN)
    digits = 0
    while digits < 2 and share not in cutoffs and round(share, digits + 2) in cutoffs:
        digits += 1
    return fmt_pct(share, digits)


def slug(line: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", line_names.bare(line)).strip("_")


def shown(lines: pd.DataFrame, paired: float) -> pd.DataFrame:
    """The lines an event's page lists: enough of the charge to matter, and a larger part of it when the range reaches zero
    or the line held the price down."""
    return lines[~lines["rare"].astype(bool) & (lines["dollars"].abs() >= np.where(lines["clear"], SHOWN, UNSURE) * abs(paired))]


def called(market: str, line: str) -> dict:
    """A line in words, for a page that has already said which cable from Westchester it means."""
    return {"plain": line_names.plain(market, line, after=True), "label": line_names.label(market, line)}


# ---------------------------------------------------------------------------------------------
# One event
# ---------------------------------------------------------------------------------------------

def report_title(title: str) -> str:
    """A report's name as a reader would say it. SPP's files carry file names for titles: "SPP MMU QSOM Winter
    2024 v2" is its quarterly State of the Market report for the winter of 2024."""
    title = re.sub(r"\s+(v\d|final)$", "", title.removeprefix("SPP MMU ").strip())
    title = title.replace("QSOM", "Quarterly State of the Market Report").replace(" - ", ", ")
    return re.sub(r"\b(winter|spring|summer|fall)\b", lambda m: m.group().capitalize(), title)


def mentions(market: str, hours: pd.DataFrame, settled: pd.DataFrame, reports: pd.DataFrame) -> list[dict]:
    """What the monitor's reports say about an event: every mention whose area had a spike hour of the
    event on its dates. A later report that only repeats an earlier chart is left out."""
    days = clean.local_parts(hours["ts_utc"], markets.MARKETS[market].tz)["local_date"].to_numpy()
    zones, out = hours["zone"].to_numpy(), []
    for m in settled.itertuples():
        inside = np.isin(zones, causes_study.zone_codes(market, m.zones)) & (days >= m.first_day) & (days <= m.last_day)
        if not inside.any() or m.note.startswith("The annual report repeats"):
            continue
        out.append({**cited(m, reports), "day_ahead": m.run == "da", "kind": m.kind})
    return out


def cited(m, reports: pd.DataFrame) -> dict:
    """What a report says, with its name, its page and a link to that page."""
    report = reports.loc[m.report]
    return {"note": m.note, "source": f"{report['monitor']}, {report_title(report['title'])}", "page": int(m.page), "link": f"{report['link']}#page={m.page}"}


def passages(market: str, hours: pd.DataFrame, table: pd.DataFrame, reports: pd.DataFrame, kind: str, top: set[str] = frozenset()) -> list[dict]:
    """The passages of monitors.context whose dates and area hold one of these spike hours. A market-wide event gets the
    ones about the whole market, and the ones about its area only if there are none. `same` marks a passage that names
    the line with the most dollars here, whose names are in `top`."""
    days = clean.local_parts(hours["ts_utc"], markets.MARKETS[market].tz)["local_date"].to_numpy()
    zones = hours["zone"].to_numpy()
    near = [m for m in table.itertuples() if (np.isin(zones, causes_study.zone_codes(market, m.zones)) & (days >= m.first_day) & (days <= m.last_day)).any()]
    wide = [m for m in near if m.about == "market"]
    return [{**cited(m, reports), "about": m.about, "same": not top.isdisjoint(m.lines)} for m in (wide if kind == "market-wide" and wide else near)]


def top_names(lines: pd.DataFrame, event: str) -> set[str]:
    """ERCOT's name for the line with the most dollars in an event, or for each line of a pair."""
    mine = lines[(lines["event"] == event) & ~lines["rare"].astype(bool)].sort_values("order")
    return {x.split()[0] for x in mine.iloc[0]["lines"]} if len(mine) else set()


def said_by_iso(account: dict | None, lines: pd.DataFrame | None, hours: int) -> dict | None:
    """What California ISO's own table says about an event, in words. `same` tells whether a limit it names is the line
    with the most dollars in this study's fit, for an event that has one."""
    if account is None:
        return None
    named = [{"plain": line_names.plain("caiso", x), "label": line_names.label("caiso", x)} for x in account["limits"]]
    same = any(root_causes.same(x, lines.iloc[0]["lines"][0]) for x in account["limits"]) if named and lines is not None and len(lines) else None
    return {"links": [f"{caiso_causes.REPORTS}{x}.html" for x in account["reports"]], "all": account["hours"] == hours,
            "reasons": root_causes.sentence(account["reasons"]), "limits": named, "same": same}


def ercot_months(events: pd.DataFrame, lines: pd.DataFrame) -> dict[str, dict]:
    """What ERCOT's own report on the month names for each event with a local part, in words. `same` tells whether the
    line with the most dollars in this study's fit is one of the limits it names."""
    table, tz, out = monitors.months("ercot"), markets.MARKETS["ercot"].tz, {}
    for e in events[events["kind"] != "market-wide"].itertuples():
        month = f"{e.start_utc.tz_convert(tz):%Y-%m}"
        named = table[table["month"] == month]
        if named.empty:
            raise ValueError(f"ERCOT's report on {month} was not read")
        ids = {x.split()[0] for x in named["line"]}
        out[e.event] = {"same": not ids.isdisjoint(top_names(lines, e.event)), "page": int(named["page"].iloc[0]), "link": named["link"].iloc[0],
                        "limits": [{"plain": line_names.plain("ercot", x), "label": line_names.label("ercot", x)} for x in named["line"]]}
    return out


def costliest(hours: pd.DataFrame, costs: pd.DataFrame) -> dict[str, str]:
    """The limit whose cost adds up to the most over each event's spike hours, under any outage it is set for."""
    spike = set(hours["ts_utc"])
    near = costs[costs["ts_utc"].dt.floor("h").isin(spike)]
    name, hour = near["constraint"].astype(str).str.split(" | ", regex=False).str[0], near["ts_utc"].dt.floor("h")
    by_hour = near["cost"].abs().groupby([hour.rename("ts_utc"), name.rename("name")]).sum().reset_index()
    total = hours[["event", "ts_utc"]].merge(by_hour, on="ts_utc").groupby(["event", "name"])["cost"].sum()
    return {event: name for event, name in total.groupby("event").idxmax()}


def month_numbers(add, events: pd.DataFrame, told: dict[str, dict], costs: dict[str, str]) -> None:
    """How this study's answers compare with ERCOT's reports on the months. They were read after the results, so they score nothing."""
    table, month = monitors.months("ercot"), events.set_index("event")["start_utc"].dt.tz_convert(markets.MARKETS["ercot"].tz).dt.strftime("%Y-%m")
    named = set(events.loc[events["verdict"] != "not explained", "event"])
    ids = {m: {x.split()[0] for x in rows} for m, rows in table.groupby("month")["line"]}
    add("month.reports", len({x["link"] for x in told.values()}), "of ERCOT's reports on a month, the ones that cover the events with a local part")
    add("month.same", sum(x["same"] for x in told.values()), "events with a local part in which the line with the most dollars, named or not, is one ERCOT's report on that month names")
    add("month.named_same", sum(x["same"] for e, x in told.items() if e in named), "of the events with a line named here, those where ERCOT's report on that month names it as well")
    add("month.costliest", sum(costs[e].split()[0] in ids[month[e]] for e in told if e in costs), "events with a local part in which the limit whose cost adds up to the most over the spike hours is one ERCOT's report on that month names")


def card(market: str, e, lines: pd.DataFrame, seen: pd.DataFrame, typical: tuple[float, str] | None = None, least: tuple[str, float, float, str] | None = None,
         account: dict | None = None, added: tuple[float, float] | None = None, again=None) -> tuple[list[tuple], dict]:
    """One event as (numbers, words). A number is (name, value, text, note). `typical` is the local share and the kind
    at the event's typical location, in a market that has the second count. `least` is the location that rose the
    least over the same hours, by how much, the share of the rise it was spared and the kind that share gives. `account` is what California ISO's own table says, and `added` is what
    ERCOT added to every price for scarce reserves and for reliability. `again` is the second reading of the event's lines. The pages these words go to say which cable from
    Westchester is meant in their first lines, so a line gets its shorter name here."""
    m = markets.MARKETS[market]
    where, hour = place(market, e.zone), pd.Timedelta(hours=1)
    first, last = (t.tz_convert(m.tz).tz_localize(None).normalize() for t in (e.start_utc, e.end_utc - hour))
    per, clock = "dollars per megawatt-hour", f"{m.clock} time"
    numbers = [
        ("date", f"{first:%Y-%m-%d}/{last:%Y-%m-%d}", days_text(first, last), f"local days with a spike hour at {where}"),
        ("size", e.size, usd(e.size), "dollars above the usual price, added up over the spike hours"),
        ("hours", int(e.hours), fmt_int(e.hours), f"spike hours at {where}"),
        ("peak", e.peak, fmt_usd(e.peak), f"highest hourly price, {per}"),
        ("peak_at", str(e.peak_utc), cases.when(e.peak_utc, m.tz), f"hour beginning, {clock}"),
        ("usual", e.usual, fmt_usd(e.usual), f"median price of the 30 days before the peak's day, {per}"),
        ("locations", int(e.locations), fmt_int(e.locations), "locations of the market that spiked during the event"),
        ("local_share", e.local_share, share_text(e.local_share), "congestion above usual as a share of both parts above usual"),
        ("shared_above", e.shared_above, usd(e.shared_above), f"{SHARED_IS.get(market, 'energy and losses')} above their usual level, added up over the spike hours"),
        ("congestion_above", e.congestion_above, usd(e.congestion_above), "congestion above its usual level, added up over the spike hours"),
    ]
    if e.peak5 is not None and not pd.isna(e.peak5):
        numbers += [("peak5", e.peak5, fmt_usd(e.peak5), f"highest 5-minute price, {per}"),
                    ("peak5_at", str(e.peak5_utc), cases.when(e.peak5_utc, m.tz), f"start of that interval, {clock}")]
    words = {"event": e.event, "year": int(first.year), **whereabouts(market, e.zone), "kind": e.kind, "verdict": e.verdict, "worked": bool(e.worked),
             "fails": [f for f in e.fails.split(";") if f] if isinstance(e.fails, str) else [],
             "typical": None, "lines": [], "others": False, "rare": [], "checks": [], "log": [], "out": [], "likely": False,
             "peak_kind": None, "peak_line": None, "second": None, "parts_off": False}
    if abs(e.shared_above + e.congestion_above - e.size) >= APART * abs(e.size):
        numbers.append(("parts", e.shared_above + e.congestion_above, usd(e.shared_above + e.congestion_above), "the two parts above added together, which needn't match the size, since each has a usual level of its own"))
        words["parts_off"] = True
    if e.peak_kind in KINDS and e.peak_kind != e.kind:
        numbers.append(("peak_share", e.peak_share, share_text(e.peak_share), "the same share in the hour of the highest price alone"))
        words["peak_kind"] = e.peak_kind
    if causes_study.has_ties(market):
        numbers += [("ties", len(e.ties), fmt_int(len(e.ties)), "limits on schedules over a tie that had a cost in the spike hours. The tariff puts none of it in a hub's price")] if len(e.ties) else []
        words["ties"] = [line_names.label(market, x) for x in e.ties[:RARE_NAMED]]
    if typical is not None:
        numbers.append(("typical_share", typical[0], share_text(typical[0]), "the same share at the typical location: the median across the locations that spiked, each over its own spike hours"))
        words["typical"] = typical[1]
    if least is not None:
        at, rise, gap, other = place(market, least[0]), *least[1:]
        side = "above" if rise > 0 else "below"
        numbers.append(("least", rise, usd(abs(rise)), f"how far the price at {at}, the location that rose the least, stood {side} its usual price over the same hours, added up"))
        words |= {"least": {"place": at, "side": side}, "everywhere": side == "above", "against_least": other if other != e.kind else None}
        if words["against_least"]:
            numbers.append(("gap", gap, share_text(gap), f"share of the rise that {at} was spared, which makes it {other} without the operator's reference point"))
    if added is not None:
        for name, dollars, what in (("reserve_charge", added[0], "for scarce reserves"), ("reliability_charge", added[1], "as its reliability adder")):
            if not pd.isna(dollars):
                numbers.append((name, dollars, usd(dollars), f"what ERCOT added to every price {what}, added up over the spike hours"))
    if market == "caiso":
        words["iso"] = said_by_iso(account, lines if e.kind != "market-wide" else None, int(e.hours))
        if account is not None:
            numbers.append(("iso_hours", account["hours"], fmt_int(account["hours"]), "of the spike hours, those California ISO's own table gives a cause for"))
    if e.kind in ("local", "both"):
        weighed, rare = lines[~lines["rare"]], lines[lines["rare"]]
        listed = shown(lines, e.actual_paired)
        numbers += [
            ("congestion", e.congestion, usd(e.congestion), "congestion charge, added up over the spike hours"),
            ("predicted", e.predicted, usd(e.predicted), "what the line costs add up to in the main fit"),
            ("unexplained", e.unexplained, usd(e.unexplained), "congestion charge less what the line costs add up to"),
            ("r2", e.r2, fmt_num(e.r2, 2), "R-squared of the main fit on the other days of the window at this location"),
            ("matched", e.share_paired, fmt_pct(e.share_paired, 0), "share of the event's intervals with usable line costs"),
        ]
        if "top" in words["fails"]:
            words["top_fail"] = "none" if listed.empty else "share" if weighed.iloc[0]["clear"] else "range"
            if words["top_fail"] == "range":
                numbers += [("top_days", int(weighed.iloc[0]["days"]), fmt_int(weighed.iloc[0]["days"]), "other days of the window on which the line with the most dollars had a cost"),
                            ("window_days", int(e.window_days), fmt_int(e.window_days), "other days the main fit reads")]
        if e.verdict != "not explained":
            top, first = weighed.iloc[0], weighed.loc[weighed["peak"].fillna(-np.inf).idxmax()]
            numbers.append(("lead", top["lead"], fmt_pct(top["lead"], 0), "share of the redraws of the days in which the named line has the most dollars"))
            if len(two(weighed, e.actual_paired)) > 1:
                words["shared"] = True
            if stands_in(e.others_alone, e.actual_paired):
                numbers.append(("others_alone", e.others_alone, usd(e.others_alone), "what the other lines add up to when the named one is left out of the fit"))
                words["stand_in"] = True
            if e.peak_kind != "market-wide" and first["order"] != top["order"]:
                numbers += [("peak_charge", e.peak_paired, usd(e.peak_paired), "congestion charge in the hour of the highest price"),
                            ("peak_first", first["peak"], usd(first["peak"]), f"{line_names.label(market, first['lines'][0])}: dollars of that hour's charge, the most of any line"),
                            ("peak_named", top["peak"], usd(top["peak"]), f"{line_names.label(market, top['lines'][0])}: dollars of that hour's charge")]
                words["peak_line"] = {**called(market, first["lines"][0]), "unsure": bool(first["peak_low"] <= 0)}
        if again is not None:
            words["second"] = {"settled": bool(again.settled)}
            if again.settled:
                numbers += [("second.dollars", again.dollars[0], usd(again.dollars[0]), f"{line_names.label(market, again.lines[0])}: dollars of the congestion charge in the second reading, the most of any line"),
                            ("second.charge", again.charge, usd(again.charge), "congestion charge in the intervals with usable line costs")]
                words["second"] |= {**called(market, again.lines[0]), "same": bool(len(weighed) and again.lines[0] in weighed.iloc[0]["lines"])}
        if "close" in words["fails"]:
            numbers.append(("matched_charge", e.actual_paired, usd(e.actual_paired), "congestion charge in the intervals with usable line costs"))
        if e.verdict == "leans on nearby days":
            numbers += [("week_predicted", e.week_predicted, usd(e.week_predicted), "what the line costs add up to with the week around each day hidden"),
                        ("week_r2", e.week_r2, fmt_num(e.week_r2, 2), "R-squared at this location with the week around each day hidden")]
            words["week_fails"] = [f for f in e.week_fails.split(";") if f]
        for n, line in enumerate(listed.itertuples(), start=1):
            names = " and ".join(line_names.label(market, x) for x in line.lines)
            numbers += [(f"l{n}.dollars", line.dollars, usd(line.dollars), f"{names}: dollars of the congestion charge"),
                        (f"l{n}.range", [line.low, line.high], f"{usd(line.low)} to {usd(line.high)}", "middle 95% over resampled days")]
            says = [line_names.plain(market, x, after=True) for x in line.lines]
            words["lines"].append({"id": f"l{n}", "name": slug(line.lines[0]), "plain": " and ".join(says) if all(says) else "", "label": names}
                                  | ({"pair": True} if len(line.lines) > 1 else {})
                                  | ({"outage": True} if market == "caiso" and set_for_outage(line.lines[0]) else {})
                                  | ({"unsure": True} if line.low <= 0 <= line.high else {}) | ({"minus": True} if line.dollars < 0 else {}))
        others = len(weighed) - len(listed)
        if others:
            left = e.predicted - listed["dollars"].sum()
            numbers += [("others", others, fmt_int(others), "other lines at their limit with a weight"),
                        ("other_dollars", left, usd(left), "what those lines add up to")]
            words["others"] = True
        if len(rare):
            numbers.append(("rare", len(rare), fmt_int(len(rare)), "limits, each a line and the failure it is guarded against, with a cost on too few days to weigh"))
            top = rare.sort_values("cost", ascending=False, kind="stable")["lines"].map(lambda x: line_names.label(market, x[0]))
            words["rare"] = list(dict.fromkeys(top))[:RARE_NAMED]
            if set(words["rare"]) & {line_names.label(market, x) for names in weighed["lines"] for x in names}:
                words["rare_again"] = True          # weighed for another failure, so the line is in the table as well
    for c in seen.itertuples():
        row = {"check": c.check, "seen": None if c.seen is None else bool(c.seen), "level": c.check in UNITS}
        if c.check in UNITS and pd.isna(c.value):
            row |= {"level": False, "missing": True}            # the operator's files do not reach that date
        elif c.check in UNITS:
            text = UNITS[c.check]
            numbers.append((f"{c.check}.value", c.value, text(c.value), f"{OWN_MEANS.get(market, MEANS).get(c.check, MEANS[c.check])}, in the peak hour"))
            if pd.isna(c.line):
                row |= {"level": False, "few": True}            # they do, and too few days come before it to say what was usual
            else:
                numbers.append((f"{c.check}.line", c.line, text(c.line), f"{'5th' if checks.CHECKS[c.check].side == 'low' else '95th'} percentile of "
                                                                         f"{'the same clock hour on ' if c.check in checks.SAME_HOUR.get(market, ()) else ''}the 30 days before"))
        elif c.check == "log":
            kinds = dict.fromkeys(d.split(" ", 1)[1] for d in c.detail)
            words["log"] = [ALERTS.get(k, k) for k in sorted(kinds, key=lambda k: list(ALERTS).index(k) if k in ALERTS else 0)]
        elif c.seen:
            words["out"] = [line_names.circuit(d.split(" ", 1)[1]) for d in c.detail]
            at = pd.Timestamp(c.detail[0].split(" ", 1)[0])
            numbers += [("out_at", str(at), cases.when(at, m.tz), f"when it was listed as out, {clock}"),
                        ("out_share", c.value, fmt_pct(c.value), "share of the previous 30 days' hours in which a circuit of 138 kV or more went out")]
            # an outage can only set off the part of a price that belongs to one place
            words["likely"] = bool(c.value <= checks.RARE and e.kind != "market-wide")
        words["checks"].append(row)
    return numbers, words


# ---------------------------------------------------------------------------------------------
# One market
# ---------------------------------------------------------------------------------------------

def wilson(k: int, n: int) -> tuple[float, float]:
    from statsmodels.stats.proportion import proportion_confint
    low, high = proportion_confint(k, n, method="wilson")
    return float(low), float(high)


def overall(add, market: str, typical: pd.DataFrame | None, least: pd.DataFrame, one: pd.DataFrame) -> dict:
    """The market's own numbers: its events, its fits and its checks. Without line costs there are no lines and no
    fits, and the split of the price is checked instead."""
    everything, events = (store.read_table(f"causes_{market}_{name}") for name in ("all", "events"))
    kinds = everything["kind"].value_counts()
    add("places", len(markets.MARKETS[market].locations), "hubs or zones of the market in this study")
    add("events.total", len(everything), "spike events in the window")
    for kind in KINDS:
        add(f"events.{kind}", int(kinds.get(kind, 0)), f"events that were {kind}, over every event")
    mine = events["kind"].value_counts()
    thirds = events["kind_thirds"].value_counts()
    add("list.size", len(events), "largest events explained")
    add("list.smallest", events["size"].min(), "size of the smallest event on the list", usd)
    for kind in KINDS:
        add(f"list.{kind}", int(mine.get(kind, 0)), f"events on the list that were {kind}")
        add(f"list.thirds.{kind}", int(thirds.get(kind, 0)), f"the same with the lines at one third and two thirds: {kind}")
    spared = events["event"].map(least.set_index("event")["gap_kind"]).value_counts()
    for kind in KINDS:
        add(f"list.gap.{kind}", int(spared.get(kind, 0)), f"events on the list that would be {kind} by the share of the rise that the least affected location was spared, which needs no reference point")
    each = one.set_index("event").loc[events["event"]]
    for kind in KINDS:
        add(f"list.one.{kind}", float(each[kind].sum()), f"events on the list that would be {kind} against one other location at a time, averaged over every choice of it", fmt_num)
    if typical is not None:
        again = events[["event", "zone"]].merge(typical, on="event", how="left")
        second, several = again["kind"], again["zones"] > 1
        for kind in KINDS:
            add(f"list.typical.{kind}", int((second == kind).sum()), f"events on the list that were {kind} at the typical location, where the local share is the median of those that spiked")
        add("list.typical.changed", int(((events["kind"].to_numpy() != "market-wide") & (second == "market-wide")).sum()),
            "events with a local part where prices rose the most that were market-wide at the typical location")
        add("list.several", int(several.sum()), "events on the list in which more than one location spiked")
        add("list.several_congested", int((several & (again["zone"].astype(str) == again["most_congested"].astype(str))).sum()),
            "of those, events where congestion added the most dollars at the main location too")
    month = events["event"].str.extract(r"-(\d{6})", expand=False)
    busiest = month.value_counts().sort_index().idxmax()
    words = f"{pd.Timestamp(busiest + '01'):%B %Y}"
    add("list.busiest.month", busiest, "the month in which the most events on the list began", lambda _: words)
    add("list.busiest.n", int((month == busiest).sum()), f"events on the list that began in {words}")
    add("list.busiest.market-wide", int(((month == busiest) & (events["kind"] == "market-wide")).sum()), "of those, events that were market-wide")
    for q2, n in events["q2_class"].value_counts().items():
        add(f"list.q2.{q2}", int(n), f"events on the list whose spike hours Q2 mostly classes as {q2}")
    needs = events[events["verdict"] != "no line needed"]
    add("list.needs", len(needs), "events on the list with a local part to explain")
    order = lines_named(add, market, needs)
    fit_numbers(add, market)
    if market == "ercot":
        split_numbers(add, market)

    for c in store.read_table(f"causes_{market}_rates").itertuples():
        add(f"checks.{c.key}.event", int(c.event_seen), "events on the list in which it was seen")
        if c.event_n < len(events):
            add(f"checks.{c.key}.event_n", int(c.event_n), "events on the list the operator's files reach")
        add(f"checks.{c.key}.event_share", c.event_seen / c.event_n, "the same as a share", lambda v: fmt_pct(v, 0))
        add(f"checks.{c.key}.ordinary_share", c.ordinary_seen / c.ordinary_n, "share of ordinary days on which it was seen at the same hour", lambda v: fmt_pct(v, 0))
        add(f"checks.{c.key}.ordinary_n", int(c.ordinary_n), "ordinary days checked")
    return {"lines": [{"name": slug(n), "plain": line_names.plain(market, n, after=True), "label": line_names.label(market, n)} for n in order],
            "checks": list(checks.PUBLISHED[market])}


def charge_numbers(add, events: pd.DataFrame, charges: pd.DataFrame) -> None:
    """How much of the rise in the shared part of the price was ERCOT's charge for scarce reserves, period by period.
    Added after the results, because the monitor says most spikes in the first months of a new reserve product were not
    real shortages."""
    rows = events.merge(charges, on="event")
    day = pd.to_datetime(rows["event"].str.split("-").str[1])
    for name, period in CHARGE_PERIODS.items():
        first, last = (pd.Timestamp(d) for d in period)
        group = rows[(day >= first) & (day <= last)]
        add(f"charge.{name}.n", len(group), f"events on the list that began from {first:%B} {first.day}, {first.year} to {last:%B} {last.day}, {last.year}")
        add(f"charge.{name}.share", group["reserve"].sum() / group["shared_above"].sum(), "ERCOT's charge for scarce reserves as a share of the rise in the shared part of the price, over those events together",
            lambda v: fmt_pct(v, 0))
        add(f"charge.{name}.most", float((group["reserve"] / group["shared_above"]).max()), "the largest such share in any one of them", lambda v: fmt_pct(v, 0))
    year, short = rows[day.dt.year == 2022]["reserve"].sum(), rows[day.dt.strftime("%Y-%m").isin(SHORT_MONTHS)]["reserve"].sum()
    add("charge.2022.short", short / year if year else 0.0, "of ERCOT's charge for scarce reserves in the events of 2022, the share in those that began in February or July", lambda v: fmt_pct(v, 0))


def step_numbers(add, lines: pd.DataFrame) -> None:
    """How often a line's cost in New York is a figure its tariff sets for a line over its limit. `lines` has one row
    per line and interval, with ts_utc and cost."""
    tz = markets.MARKETS["nyiso"].tz
    first, after = causes.FIRST_DAY.tz_localize(tz), (causes.LAST_DAY + pd.Timedelta(days=1)).tz_localize(tz)
    lines = lines[(lines["ts_utc"] >= first) & (lines["ts_utc"] < after)]
    size = lines["cost"].abs()
    add("cap.most", float(size.max()), "the highest cost any line's limit reached in one interval, dollars", usd)
    add("cap.most_rows", int((size == size.max()).sum()), "costs of exactly that size")
    add("cap.first", STEPS[0], "the first step of the tariff's schedule, dollars", usd)
    since = size[lines["ts_utc"] >= STEPS_FROM.tz_localize(tz)]
    on = since.isin(STEPS)
    add("cap.on_step", float(on[since >= STEPS[0]].mean()), "of the costs of $200 or more since November 14, 2023, those exactly on a step of the tariff's schedule", lambda v: fmt_pct(v, 0))
    add("cap.on_step_dollars", float(since[on].sum() / since.sum()), "share of all line-cost dollars since then that those hold", lambda v: fmt_pct(v, 0))


def outage_numbers(add, conditions: checks.Conditions, events: pd.DataFrame) -> None:
    """Outages just before a peak that are too common to be called a likely trigger, and wouldn't be if only circuits of
    the same voltage were counted. The plan's words are "at that voltage", which can be read either way."""
    def rare(e) -> bool:
        gone = conditions.went_out(e.peak5_utc)
        if e.kind == "market-wide" or gone.empty or conditions.outage_hours(e.peak_utc) <= checks.RARE:
            return False
        return any(conditions.outage_hours(e.peak_utc, kv) <= checks.RARE for kv in set(gone["kv"]))
    add("checks.lines_out.own_voltage", sum(rare(e) for e in events.itertuples()),
        "events whose outage would be called a likely trigger if only circuits of its own voltage were counted, and isn't")


def breach_numbers(add, states: pd.DataFrame) -> None:
    """How much of SPP's line costs falls on lines it marks as over their limit, from causes_data.spp_states."""
    over, own = states["state"] == "BREACHED", states["kind"] != "M2M"
    add("breached.dollars", float(states.loc[over, "dollars"].sum() / states["dollars"].sum()), "share of SPP's line-cost dollars on lines marked as over their limit", lambda v: fmt_pct(v, 0))
    add("breached.rows", float(states.loc[over, "rows"].sum() / states["rows"].sum()), "share of its line costs on such lines", lambda v: fmt_pct(v, 0))
    add("breached.cap", float(states.loc[own, "most"].max()), "the highest cost of a limit SPP doesn't share with MISO, dollars", usd)
    add("breached.shared_most", float(states.loc[~own, "most"].max()), "the highest cost of a limit it shares with MISO, dollars", usd)


def limit_cap_numbers(add, lines: pd.DataFrame) -> None:
    """How much of Texas's line costs is a figure ERCOT sets. Its files give the most each limit may cost, and a line over its
    limit gets exactly that. `lines` has one row per limit and dispatch run."""
    rows = lines[causes_study.in_window(lines["run_utc"], markets.MARKETS["ercot"].tz)]
    at = rows["cost"] >= rows["cap"] - 0.01
    add("capped.rows", float(at.mean()), "share of ERCOT's line costs that are exactly the most the limit may cost", lambda v: fmt_pct(v, 0))
    add("capped.dollars", float(rows.loc[at, "cost"].sum() / rows["cost"].sum()), "share of its line-cost dollars those hold", lambda v: fmt_pct(v, 0))
    add("capped.most", float(rows["cost"].max()), "the highest cost of any limit in one dispatch run, dollars", usd)


def relaxed_numbers(add, lines: pd.DataFrame) -> None:
    """How much of California's line costs is a figure the ISO's rules set for a line over its limit. `lines` has one row
    per limit and interval, with ts_utc and cost."""
    rows = lines[causes_study.in_window(lines["ts_utc"], markets.MARKETS["caiso"].tz)]
    size = rows["cost"].abs()
    at = np.logical_or.reduce([np.isclose(size, x, rtol=0, atol=0.005) for x in RELAXED])
    add("capped.usual", RELAXED[0], "California ISO's cap on offers, which is what a line it lets go over its limit costs, dollars", usd)
    add("capped.higher", RELAXED[1], "the higher cap, used in its place on days when that one applies, dollars", usd)
    add("capped.rows", float(at.mean()), "share of California ISO's line costs that are exactly $1,000 or $2,000", lambda v: fmt_pct(v, 0))
    add("capped.dollars", float(size[at].sum() / size.sum()), "share of its line-cost dollars those hold", lambda v: fmt_pct(v, 0))


def cap_numbers(add, quarters: pd.DataFrame) -> None:
    """ERCOT's charge for scarce reserves in the quarter hours when the price of power itself was at its cap."""
    at, end = quarters["ts_utc"], ercot_years.TOGETHER.tz_localize("America/Chicago")
    since = pd.DatetimeIndex([day for _, day in CAPS]).tz_localize("America/Chicago").tz_convert("UTC")
    cap = np.array([most for most, _ in CAPS])[since.searchsorted(pd.DatetimeIndex(at), side="right") - 1]
    full = quarters[(at < end).to_numpy() & (quarters["energy"].to_numpy() >= cap - 1)]
    add("charge.cap.n", len(full), "quarter hours from January 1, 2021 to December 4, 2025 in which ERCOT's system price was within a dollar of its cap on offers, or over it")
    add("charge.cap.most", float(full["reserve"].max()), "the largest charge for scarce reserves in any of them, dollars per megawatt-hour", fmt_usd)


def storm_numbers(add, head: pd.DataFrame, added: pd.DataFrame, cap_from, cap_to) -> None:
    """How much of the February 2021 storm came after ERCOT had stopped cutting customers off. `head` is the event's spike
    hours at its main location, and `cap_from` and `cap_to` are when North Hub's price reached the cap and left it."""
    rows = head.merge(added, on="ts_utc")
    after, hour = rows[rows["ts_utc"] >= CUTS_END], pd.Timedelta(hours=1)
    late = "after the last order to cut customers off was called back"
    add("storm.after.hours", len(after), f"spike hours of the February 2021 storm {late}")
    add("storm.after.size", after["above"].sum(), "dollars above the usual price in those hours", usd)
    add("storm.after.reliability", after["reliability"].sum(), "ERCOT's reliability adder in those hours", usd)
    add("storm.after.share", after["reliability"].sum() / rows["reliability"].sum(), "the same as a share of the adder over the whole event", lambda v: fmt_pct(v, 0))
    add("storm.cap.during", (CUTS_END - pd.Timestamp(cap_from)) / hour, "hours North Hub's price held at the cap without a break before that order")
    add("storm.cap.after", (pd.Timestamp(cap_to) - CUTS_END) / hour, f"hours it stayed there {late}")


def misdated_numbers(add, moved: pd.DataFrame, hours: pd.DataFrame) -> None:
    """The hours of 2026 that the four-market study holds at the wrong time, and what ERCOT's main numbers would be
    with them put right. The study's own numbers stay as they were published."""
    tz, right = markets.MARKETS["ercot"].tz, causes_study.put_right(hours, moved)
    days = clean.local_parts(moved["ts_utc"], tz)["local_date"]
    measure = lambda t: compare.market_measures(compare.location_measures(t, []), markets.MARKETS["ercot"], []).iloc[0]        # noqa: E731
    whole, year = measure(right), measure(right[right["local_date"] >= pd.Timestamp(days.max().year, 1, 1)])
    add("misdated.hours", len(moved), "location-hours of 2026 that the study's ERCOT prices hold one or two quarter hours early")
    add("misdated.days", days.nunique(), "days they fall on")
    add("misdated.most", float((moved["stored"] - moved["price"]).abs().max()), "the most the stored price of one of them is off by, dollars per megawatt-hour", fmt_usd)
    add("misdated.spike_hours", int(right["rt_spike"].sum()), "ERCOT's H1 spike location-hours in the window with them put right")
    add("misdated.rate", whole["spike_rate"], "ERCOT's H1 spike hours per 1,000 hours with them put right, mean across locations", fmt_num)
    add("misdated.rate_2026", year["spike_rate"], "the same for 2026", fmt_num)
    add("misdated.gap", whole["spread_mean"], "ERCOT's mean day-ahead minus real-time price with them put right, mean across locations", fmt_usd)


def lines_named(add, market: str, needs: pd.DataFrame) -> list[str]:
    """What came of looking for lines in the events with a local part. Returns the lines that carried the most."""
    lines, verdicts = store.read_table(f"causes_{market}_lines"), needs["verdict"].value_counts()
    named = needs[needs["verdict"] != "not explained"]
    add("list.named", len(named), "of those, events with a line named")
    for name, verdict in (("firm", "firm"), ("leans", "leans on nearby days"), ("unexplained", "not explained")):
        add(f"list.{name}", int(verdicts.get(verdict, 0)), f"of those, {verdict}")
    for fail, why in (("fit", "the fit was too weak at that location"), ("close", "the lines missed the charge by more than 20%"),
                      ("top", "the line with the most dollars carried less than a third of the charge, or its range reached zero"), ("paired", "too few intervals could be matched")):
        add(f"list.why.{fail}", int(needs["fails"].str.split(";").map(lambda f: fail in f).sum()), f"events not explained where {why}")

    if market in line_names.GROUPS:
        leads = {e: line_names.group(market, x["lines"].iloc[0][0]) for e, x in lines[lines["event"].isin(needs["event"])].groupby("event")}
        for name in line_names.GROUPS[market]:
            what = line_names.GROUP_IS[name]
            add(f"list.top.{name}", list(leads.values()).count(name), f"events with a local part in which the line with the most dollars, named or not, is {what}")
            add(f"list.led.{name}", sum(leads.get(e) == name for e in named["event"]), f"named events in which the line that carried the most is {what}")

    # which lines come up: the top line of each named event, and every event in which a line is listed with a range clear of zero
    tops, seen_in, dollars, days, tz = {}, {}, {}, {}, markets.MARKETS[market].tz
    leads = {"same": 0, "other": 0, "wide": int((named["peak_kind"] == "market-wide").sum())}
    for e in named.itertuples():
        mine = lines[(lines["event"] == e.event) & ~lines["rare"]]
        if e.peak_kind != "market-wide":
            first = mine.loc[mine["peak"].fillna(-np.inf).idxmax()]
            leads["same" if first["order"] == 1 else "other"] += 1
        listed = shown(mine, e.actual_paired)
        for n, line in enumerate(listed[listed["clear"]].itertuples()):
            name = line_names.bare(line.lines[0])
            tops[name] = tops.get(name, 0) + (n == 0)
            if n == 0:
                days[name] = pd.concat([days.get(name, pd.Series(dtype="datetime64[ns]")), pd.Series([e.start_utc.tz_convert(tz).tz_localize(None).normalize()])], ignore_index=True)
            seen_in[name], dollars[name] = seen_in.get(name, 0) + 1, dollars.get(name, 0.0) + line.dollars
    order = sorted((n for n in tops if tops[n]), key=lambda n: (-tops[n], -dollars[n]))
    for name in order:
        words = line_names.label(market, name)
        add(f"line.{slug(name)}.top", tops[name], f"{words}: named events in which it carried the most")
        add(f"line.{slug(name)}.in", seen_in[name], f"{words}: named events in which it is listed with a range clear of zero")
        add(f"line.{slug(name)}.dollars", dollars[name], f"{words}: its dollars in those events, added up", usd)
        n, first, last = burst(days[name])
        add(f"line.{slug(name)}.burst", n, f"{words}: the most of the events it led that began within {TOGETHER.days} days of one another")
        add(f"line.{slug(name)}.burst_days", f"{first:%Y-%m-%d}/{last:%Y-%m-%d}", f"{words}: when those began", lambda _, a=first, b=last: days_text(a, b))
    add("line.count", len(order), "different lines that carried the most in a named event")
    weighed = lines[~lines["rare"].astype(bool)]
    add("list.shared", sum(len(two(weighed[weighed["event"] == e.event], e.actual_paired)) > 1 for e in named.itertuples()),
        "named events in which a second line also carried at least a third of the charge, with a range clear of zero")
    others = sum(stands_in(e.others_alone, e.actual_paired) for e in named.itertuples())
    add("list.stand_in", others, "named events in which the other lines still come within 20% of the charge when the named one is left out of the fit")
    add("list.needed", len(named) - others, "named events in which they don't")
    first = lines[(lines["order"] == 1) & ~lines["rare"].astype(bool)].set_index("event")["dollars"].reindex(named["event"]).to_numpy()
    late = ((named["congestion"] - named["predicted"]).abs() > causes.WITHIN * named["congestion"].abs()).to_numpy() | (first < causes.TOP_SHARE * named["congestion"].to_numpy())
    add("list.full_charge", int(late.sum()), "named events that would miss the bar if it were held against their whole charge, with the intervals that have no usable line costs counted in")
    add("list.fewest_days", int(lines.loc[lines["clear"].astype(bool) & ~lines["rare"].astype(bool), "days"].min()), "the fewest other days on which a line with a range clear of zero had a cost")
    for name, what in (("same", "in which the named line also has the most dollars in the hour of the highest price"), ("other", "in which another line has the most dollars in that hour"),
                       ("wide", "in which that hour alone was market-wide")):
        add(f"list.peak.{name}", leads[name], f"named events {what}")
    if market in causes_study.SECOND:
        second_numbers(add, market, needs, lines)
    return order


def burst(days: pd.Series) -> tuple[int, pd.Timestamp, pd.Timestamp]:
    """The most events that began within TOGETHER of one another, with the first of them and the last."""
    days = days.sort_values(kind="stable")
    groups = [days[(days >= d) & (days < d + TOGETHER)] for d in days]
    most = max(groups, key=len)
    return len(most), most.iloc[0], most.iloc[-1]


def ranges_held(needs: pd.DataFrame, lines: pd.DataFrame, again: pd.DataFrame) -> tuple[int, int, float]:
    """A test of the printed ranges: of the listed lines whose weights could be read directly on other days, how many
    have the dollars that gives inside their range, and how far past the end of its range the farthest one is, as a
    share of the event's charge."""
    tried, held, past = 0, 0, 0.0
    paid = needs.set_index("event")["actual_paired"]
    for event, names, dollars, read in zip(again["event"], again["lines"], again["dollars"], again["read"]):
        direct = {name: d for name, d, r in zip(names, dollars, read) if r}
        for x in shown(lines[lines["event"] == event], paid[event]).itertuples():
            if all(name in direct for name in x.lines):
                dollars = sum(direct[name] for name in x.lines)
                tried, held = tried + 1, held + bool(x.low <= dollars <= x.high)
                past = max(past, (x.low - dollars) / abs(paid[event]), (dollars - x.high) / abs(paid[event]))
    return tried, held, past


def stands_in(others: float, paired: float) -> bool:
    """Whether the lines left in the fit without the named one still come within the miss the rule allows."""
    return bool(abs(others - paired) <= causes.WITHIN * abs(paired))


def two(weighed: pd.DataFrame, paired: float) -> pd.DataFrame:
    """The lines that meet the condition for a top line each on their own: a third of the charge and a range clear of zero."""
    return weighed[weighed["clear"].astype(bool) & (weighed["dollars"] >= causes.TOP_SHARE * paired)]


def first_held(needs: pd.DataFrame, lines: pd.DataFrame, again: pd.DataFrame) -> tuple[int, int, float, int]:
    """The same test for the line an event is named by, wherever the second reading settles on the line the first one puts on
    top. Returns how many events that is, how many have its dollars inside the range, how far past the end of its range the
    farthest one is as a share of the event's charge, and in how many of those outside it the line also had a cost under a
    failure too rare to weigh, which its range leaves out."""
    tried, held, past, partly = 0, 0, 0.0, 0
    paid = needs.set_index("event")["actual_paired"]
    for x in again[again["settled"].astype(bool)].itertuples():
        mine = lines[lines["event"] == x.event]
        weighed, rare = mine[~mine["rare"].astype(bool)].sort_values("order"), mine[mine["rare"].astype(bool)]
        direct = dict(zip(x.lines, x.dollars))
        if weighed.empty or x.lines[0] not in weighed.iloc[0]["lines"]:
            continue
        top = weighed.iloc[0]
        dollars = sum(direct.get(name, 0.0) for name in top["lines"])
        off = max(top["low"] - dollars, dollars - top["high"], 0.0) / abs(paid[x.event])
        tried, held, past = tried + 1, held + bool(off == 0), max(past, float(off))
        partly += bool(off and rare["lines"].map(lambda names: bool(set(names) & set(top["lines"]))).any())
    return tried, held, past, partly


def second_numbers(add, market: str, needs: pd.DataFrame, lines: pd.DataFrame) -> None:
    """What the second reading of the lines' weights came to, next to the first."""
    again = store.read_table(f"causes_{market}_second").merge(needs[["event", "verdict"]], on="event")
    settled = again[again["settled"]]
    was_open = settled["verdict"] == "not explained"
    tops = lines[(lines["order"] == 1) & ~lines["rare"].astype(bool)].set_index("event")["lines"]
    same = [x[0] in tops[e] for e, x in zip(settled["event"], settled["lines"])]
    add("list.second.open", int(was_open.sum()), "events not explained by the planned method in which the second reading settles on a line")
    add("list.second.both", int((~was_open).sum()), "events with a named line in which the second reading settles on one as well")
    add("list.second.same", int(np.sum(np.array(same)[~was_open.to_numpy()])), "of those, events in which it is the same line")
    tried, held, past = ranges_held(needs, lines, again)
    add("list.second.ranges", tried, "listed lines, over all events, whose weight could be read directly on other days")
    add("list.second.inside", held, "of those, lines with the dollars from the direct reading inside the printed range")
    add("list.second.past", past, "how far past the end of its range the farthest of the others lies, as a share of the event's congestion charge", lambda v: fmt_pct(v, 0))
    tried, held, past, partly = first_held(needs, lines, again)
    add("list.second.first", tried, "events in which the second reading settles on the line the first one puts on top")
    add("list.second.first_inside", held, "of those, events in which its dollars for that line are inside the printed range")
    add("list.second.first_past", past, "how far past the end of its range the farthest of the others lies, as a share of the event's congestion charge", lambda v: fmt_pct(v, 0))
    add("list.second.first_partly", partly, "of the others, events in which that line also had a cost under a failure too rare to weigh, which its range leaves out")


def fit_numbers(add, market: str) -> None:
    """How good the fits are, how the daily page's rule did, and how many intervals could be used."""
    table = lambda name: store.read_table(f"causes_{market}_{name}")        # noqa: E731
    penalty = table("penalty").sort_values("mae")
    add("fit.penalty", causes_study.penalty_of(market), "penalty picked on 2021 alone", fmt_int)
    add("fit.penalty_error", penalty["mae"].iloc[0], "mean absolute error at that penalty in 2021", fmt_usd)
    add("fit.next_error", penalty["mae"].iloc[1], "the same at the next best one tried", fmt_usd)
    scores = table("scores")
    for s in scores.itertuples():
        whole = s.zone == "all"
        if not (whole and (s.span in (MAIN_SPAN, PENALTY_SPAN) or s.fit in ("main", "forward")) or s.span == MAIN_SPAN and s.fit in ("main", "forward")):
            continue
        where = "all locations" if whole else place(market, s.zone)
        at = f"fit.{s.fit}.{s.span.replace(' ', '_')}.{'all' if whole else s.zone.replace(' ', '_')}"
        years = "2022 on" if s.span == MAIN_SPAN else s.span
        add(f"{at}.r2", s.r2, f"R-squared, {where}, {years}, {FIT_NOTE[s.fit]}", lambda v: fmt_num(v, 2))
        add(f"{at}.share", s.share, f"share of congestion dollars accounted for, {where}, {years}, {FIT_NOTE[s.fit]}", lambda v: fmt_pct(v, 0))
    worst = causes.worst_day(causes_study.load_fits(market, ("main",)))
    add("fit.worst_day.date", f"{worst['day']:%Y-%m-%d}", "the day from 2022 on that holds the most of the main fit's squared error",
        lambda _: f"{worst['day']:%B} {worst['day'].day}, {worst['day'].year}")
    add("fit.worst_day.share", worst["share"], "share of the main fit's squared error from 2022 on that is on that day", lambda v: fmt_pct(v, 0))
    add("fit.worst_day.r2", worst["r2"], "R-squared of the main fit from 2022 on, all locations, without that day", lambda v: fmt_num(v, 2))
    ahead, total = causes_study.audit(scores)
    add("fit.audit.ahead", ahead, "location-years in which the forward fit beat the main one")
    add("fit.audit.total", total, "location-years compared")
    replayed, (_, through) = table("daily"), causes_study.REPLAYED[market]
    wide = int((replayed["kind"] == "market-wide").sum())
    add("daily.through", f"{through:%Y-%m-%d}", "last day the daily page's rule was replayed on", lambda _: f"{through:%B} {through.day}, {through.year}")
    add("daily.days", len(replayed), "days with a spike from January 1, 2026 through that day")
    add("daily.wide", wide, "of those, days whose highest hour was market-wide")
    add("daily.needs", len(replayed) - wide, "the other days, which need a line")
    add("daily.named", int(replayed["named"].sum()), "of those, days on which the rule could name one")
    both = replayed.dropna(subset=["predicted", "study"])
    add("daily.compared", len(both), "of the days that need a line, those with a stored forward prediction for the hour")
    add("daily.same", int((both["predicted"] - both["study"]).abs().lt(0.01).sum()), "of those, days on which the daily code predicts the same charge to the cent")
    quick = table("shortcut").set_index("zone")
    for zone in quick.index:
        if zone == "all" or (market == "nyiso" and zone == "LONGIL"):
            s = quick.loc[zone]
            add(f"shortcut.{zone}.same", int(s["same"]), "intervals in which the costliest line also moved the price most")
            add(f"shortcut.{zone}.n", int(s["n"]), "intervals with fitted congestion of at least $200")
            add(f"shortcut.{zone}.wrong", 1 - s["same"] / s["n"], "share of those in which another line moved the price more", lambda v: fmt_pct(v, 0))
    how = table("paired")
    how = how[causes_study.in_window(how["ts_utc"], markets.MARKETS[market].tz)]["how"]
    used = how.isin(pairing.USABLE)
    add("data.intervals", len(how), "intervals of the window")
    add("data.used", int(used.sum()), "of those, intervals with a price and usable line costs")
    add("data.unused", int((~used).sum()), "the other intervals")
    add("data.used_share", float(used.mean()), "the same as a share", fmt_pct)


def split_numbers(add, market: str) -> None:
    """How good the split of a Texas price is, read where every location paid the same and so nothing was local."""
    tz = markets.MARKETS[market].tz
    parts, level = (store.read_table(f"causes_{market}_{name}") for name in ("parts", "level"))
    left = level.loc[causes_study.in_window(level["ts_utc"], tz), "left"]
    add("split.hours", int(causes_study.in_window(parts["ts_utc"], tz).sum()), "hours at one location split into the shared part of the price and the rest")
    add("split.level", len(left), "quarter hours in which every location paid the same price")
    add("split.level_close", float((left <= CLOSE).mean()), "share of those in which the split leaves at most two cents at every location", fmt_pct)
    add("split.level_over", int((left > 1).sum()), "of those, quarter hours in which it leaves more than a dollar somewhere")
    add("split.level_most", float(left.max()), "the most it leaves in any of them, dollars per megawatt-hour", fmt_usd)
    both = causes_study.runs_and_settled(store.read_table(f"causes_{market}_congestion"), parts)
    both = both[causes_study.in_window(both["ts_utc"], tz)]
    apart = (both["runs"] - both["congestion"]).abs()
    add("split.runs", len(both), "location-hours with a local part from both the dispatch runs the lines are fit on and ERCOT's settled prices")
    add("split.runs_close", float((apart <= CLOSE).mean()), "share of those in which the two are within two cents", fmt_pct)
    add("split.runs_missed", float(apart.sum() / both["congestion"].abs().sum()), "the differences added up, as a share of the congestion dollars", fmt_pct)
    by_hour = apart.groupby(both["ts_utc"]).sum()
    worst = by_hour.idxmax()
    day, clock = cases.when(worst, tz).split(" at ")
    add("split.runs_worst", f"{worst:%Y-%m-%dT%H:%MZ}", "the hour in which they differ the most, added up over the locations", lambda _: f"the one from {clock} on {day}, {worst.tz_convert(tz).year}")
    add("split.runs_worst_share", float(by_hour.max() / by_hour.sum()), "share of all the differences that is in that hour", lambda v: fmt_pct(v, 0))
    conditions = store.read_table(f"causes_{market}_conditions")
    since = conditions.loc[causes_study.in_window(conditions["ts_utc"], tz) & conditions["renewable_miss"].notna(), "ts_utc"].min().tz_convert(tz)
    add("data.renewables_from", f"{since:%Y-%m-%d}", "first day with what wind and solar could have produced", lambda _: f"{since:%B} {since.day}, {since.year}")
    added = store.read_table(f"causes_{market}_added")
    charge = added.loc[causes_study.in_window(added["ts_utc"], tz), "reserve"].dropna()
    add("charge.hours", len(charge), "hours from January 1, 2021 to December 4, 2025, when ERCOT had a charge for scarce reserves")
    add("charge.none", float((charge < 0.01).mean()), "share of those hours in which the charge was under one cent", lambda v: fmt_pct(v, 0))
    saved = store.read_table(f"causes_{market}_saved")
    gap = (saved["congestion"] - saved["settled"]).abs()
    first, last = (f"{d:%B} {d.day}" for d in causes_study.SAVED)
    add("saved.compared", len(saved), f"location-hours from {first} to {last}, 2026 with a local part from both the saved dispatch runs and ERCOT's settled prices")
    add("saved.close", float((gap <= CLOSE).mean()), "share of those in which the two are within two cents", fmt_pct)
    add("saved.most", float(gap.max()), "the most they differ in any of them", fmt_usd)


def reference_numbers(add, market: str, found: causes.Events) -> None:
    """Where the operator measures congestion from, as its prices show it: how much each part of the market counts in the
    energy part of every price, and what the split calls the events that hit one part of it and nowhere else."""
    places = markets.MARKETS[market].locations
    parts = store.read_table(f"causes_{market}_parts").astype({"zone": str})
    zones = [x.key for x in places if x.kind == "zone"] or [x.key for x in places]           # Texas's hubs are averages over the same areas as its zones
    ref, everything = causes.reference(parts[parts["zone"].isin(zones)]), store.read_table(f"causes_{market}_all")
    add("ref.miss", ref.miss, "median distance between the energy part of the price and a weighted average of the locations' prices, in hours from 2024 on with prices more than $50 apart", fmt_usd)
    add("ref.apart", ref.apart, "median distance between the highest and the lowest price in those hours", fmt_usd)
    for name, (label, inside) in causes_study.AREAS[market].items():
        add(f"ref.{name}.weight", float(ref.weights.reindex(inside).sum()), f"how much the price in {label} counts in that average, fit on March 2021 through 2023",
            lambda v: fmt_pct(round(v, 2) + 0.0, 0))
        kinds = causes.alone(found, everything, inside)
        add(f"ref.{name}.alone", sum(kinds.values()), f"events of the window that hit {label} and nowhere else")
        for kind, n in kinds.items():
            add(f"ref.{name}.alone.{kind}", n, f"of those, events that were {kind}")


def comparison(add, market: str, typical: pd.DataFrame | None) -> list[dict]:
    """The scores of Q16, and one row of words for each entry of the key."""
    table = store.read_table(f"causes_{market}_monitor")
    t, whole = causes_study.tally(table), causes_study.whole_market(market)
    reports = monitors.reports()
    add("monitor.reports", int((reports["market"] == market).sum()), "reports read")
    coded = monitors.agreement(market)
    add("monitor.coding.both", coded["both"], "mentions found by both readings of the reports")
    add("monitor.coding.same", coded["same_kind"], "of those, mentions both readings gave the same kind")
    for name, note in (("entries", "dated events with a stated cause in the reports"), ("scored", "of those, events that are scored"),
                       ("with_spike", "of those, events with a spike under this study's rule"), ("agree", "events where both give the same kind"),
                       ("common", "events the most common kind alone would get right"), ("opposite", "events where one says market-wide and the other local"),
                       ("paths", "events for which the monitor names a line or path"), ("answered", "of those, events where this method named a line"),
                       ("on_path", "of those, events where a named line is on the monitor's path"),
                       ("largest_on_path", "events with a path where the line with the most dollars, named or not, is on it"),
                       ("drivers", "drivers the monitor gives that a check here can see"), ("drivers_seen", "of those, drivers the checks saw")):
        add(f"monitor.{name}", t[name], note)
    add("monitor.partial", t["with_spike"] - t["agree"] - t["opposite"], "events where one gives both kinds and the other gives only one of them")
    given = {e.entry: e.reasons for e in monitors.key(market).itertuples()}
    if any("operator_action" in r and e not in whole for e, r in given.items()):
        add("monitor.by_area", causes_study.by_area(table, given, whole), "events where both give the same kind when a step the operator took in part of the market counts as that area's own cause")
    if t["with_spike"] >= ENOUGH:
        low, high = wilson(t["agree"], t["with_spike"])
        add("monitor.agree_share", t["agree"] / t["with_spike"], "share of scored events where both give the same kind", lambda v: fmt_pct(v, 0))
        add("monitor.agree_range", [low, high], "95% interval of that share", lambda v: f"{fmt_pct(v[0], 0)} to {fmt_pct(v[1], 0)}")
    second = pd.Series(None, index=table.index, dtype=object)
    if typical is not None:
        again = causes_study.tally_typical(table, typical, whole)
        for name, note in (("whole", "scored events with a spike where the monitor's area is the whole market"), ("whole_agree", "of those, events where both give the same kind"),
                           ("whole_typical", "the same with this study's kind taken at the typical location"),
                           ("rest", "scored events with a spike where the monitor's area is smaller"), ("rest_agree", "of those, events where both give the same kind"),
                           ("typical_agree", "events where both give the same kind when those about the whole market are read at the typical location")):
            add(f"monitor.{name}", again[name], note)
        second = causes_study.typical_kind(table, typical, whole).where(table["entry"].isin(whole))
    for reason, (got, of) in t["by_driver"].items():
        add(f"monitor.driver.{reason}.seen", got, f"events where the monitor gives {reason} and the check saw it")
        add(f"monitor.driver.{reason}.named", of, f"events where the monitor gives {reason}")
    rows, codes = [], monitors.key(market).set_index("entry")
    for n, r in enumerate(table.itertuples(), start=1):
        k = f"monitor.m{n:02d}"
        add(f"{k}.date", f"{r.first_day:%Y-%m-%d}/{r.last_day:%Y-%m-%d}", "dates the monitor gives", lambda v, r=r: days_text(r.first_day, r.last_day))
        found = isinstance(r.event, str)
        if found:
            add(f"{k}.rank", int(r.rank), "place of the matched event in this study's list, by size")
        names = causes_study.zone_codes(market, codes.loc[r.entry, "zones"])
        area = "Whole market" if r.entry in whole else ", ".join(place(market, z) for z in names)
        rows.append({"id": f"m{n:02d}", "entry": r.entry, "area": area, "use": r.use, "theirs": r.their_kind, "ours": r.our_kind if found else None,
                     "typical": second[r.Index] if isinstance(second[r.Index], str) else None,
                     "place": place(market, r.zone) if found else None, "verdict": r.verdict if found else None,
                     "path": ", ".join(r.path), "on_path": None if r.on_path is None else bool(r.on_path),
                     "largest_on_path": None if r.largest_on_path is None else bool(r.largest_on_path),
                     "seen": list(r.seen), "not_seen": list(r.not_seen), "listed": bool(found and r.rank <= causes.LIST_SIZE),
                     "event": f"e{int(r.rank):02d}" if found and r.rank <= causes.LIST_SIZE else None})
    return rows


def iso_accounts(events: pd.DataFrame, hours: pd.DataFrame) -> dict:
    """What California ISO's own table says about each event's spike hours at its main location."""
    rows, head = caiso_causes.root_causes(), hours[hours["headline"]]
    return {e: root_causes.account(pd.DatetimeIndex(head.loc[head["event"] == e, "ts_utc"]), rows) for e in events["event"]}


def iso_numbers(add, events: pd.DataFrame, lines: pd.DataFrame, accounts: dict, read: dict[str, str]) -> None:
    """How this study's answers compare with California ISO's own table. It was found after the results, so it scores nothing."""
    largest = {e: x["lines"].iloc[0][0] for e, x in lines.groupby("event", sort=False)}
    counts = root_causes.count(events, accounts, largest)
    for name, note in (("rows", "events on the list with a row in California ISO's own table of causes"),
                       ("named_row", "of the events with a line named here, those with a row"), ("named_same", "of those, events for which its table names the same line"),
                       ("unexplained_limit", "of the events not explained here, those for which its table names a limit"),
                       ("unexplained_same", "of those, events in which that is the line with the most dollars here"),
                       ("wide_row", "of the market-wide events, those with a row"), ("wide_none", "of those, events for which it names no limit")):
        add(f"iso.{name}", counts[name], note)
    rows = [e for e in read if e in accounts]
    add("iso.second_row", len(rows), "of the events the second reading settles, those with a row")
    add("iso.second_same", sum(any(root_causes.same(limit, read[e]) for limit in accounts[e]["limits"]) for e in rows), "of those, events for which its table names the same line")


def report(res: Results, market: str) -> dict:
    """Registers one market and returns the words its pages need."""
    def add(name: str, value, note: str, text=fmt_int) -> None:
        res.add(f"causes.{market}.{name}", value, text(value), SRC, note)

    hourly = causes_study.hourly(market)
    found = causes.find(market, hourly)
    hours, typical, least = found.hours, causes_study.typical(market, found.hours), causes.least(found, hourly)
    words = overall(add, market, typical, least, causes.one_other(found, hourly))
    words["monitor"] = comparison(add, market, typical)
    events, seen = (store.read_table(f"causes_{market}_{n}") for n in ("events", "checks"))
    lines = store.read_table(f"causes_{market}_lines")
    second = {} if typical is None else {t.event: (t.local_share, t.kind) for t in typical.itertuples()}
    again = {x.event: x for x in store.read_table(f"causes_{market}_second").itertuples()} if market in causes_study.SECOND else {}
    low = {x.event: (x.least, x.least_rise, x.gap, x.gap_kind) for x in least.itertuples() if x.least is not None}
    reference_numbers(add, market, found)
    accounts = iso_accounts(events, hours) if market == "caiso" else {}
    if accounts:
        iso_numbers(add, events, lines, accounts, {e: x.lines[0] for e, x in again.items() if x.settled})
    extra, told = {}, {}
    if market == "ercot":
        charges = causes.charges(found, store.read_table("causes_ercot_added"))
        charge_numbers(add, events, charges)
        limit_cap_numbers(add, store.read("ercot", "lines", "run_utc, name, contingency, cost, cap").drop_duplicates(["run_utc", "name", "contingency"], keep="last"))
        cap_numbers(add, ercot_years.quarter_hours(store.read("ercot", "system", "run_utc, energy")).merge(store.read("ercot", "adders"), on="ts_utc"))
        add("cited.new_reserve", 12e9, "what the monitor says ERCOT's new reserve product added to the cost of real-time power from June 10 through November 2023 (its 2023 report, page 57)",
            lambda v: f"${v / 1e9:.0f} billion")
        extra = {x.event: (x.reserve, x.reliability) for x in charges.itertuples()}
        storm = hours[hours["headline"] & (hours["event"] == events.loc[events["rank"] == 1, "event"].item())]
        storm_numbers(add, storm, store.read_table("causes_ercot_added"), *(res.value(f"cases.uri.ercot.ref.cap_run_{x}") for x in ("start", "end")))
        misdated_numbers(add, store.read_table("causes_ercot_misdated"), hourly)
        told = ercot_months(events, lines)
        local = hours[hours["headline"] & hours["event"].isin(told)]
        month_numbers(add, events, told, costliest(local, store.read_table("causes_ercot_costs")))
    if "reserves" in set(seen["check"]):
        high = seen[(seen["check"] == "reserves") & (seen["seen"] == True)].merge(events[["event", "peak"]], on="event")        # noqa: E712
        add("checks.reserves.small", int((high["value"] < SMALL * high["peak"]).sum()), "of the events in which the price of reserves was high for the month, those where it was under 5% of the price of power at the peak")
    if market == "nyiso":
        step_numbers(add, store.read("nyiso", "lines", "run_utc AS ts_utc, cost"))
        outage_numbers(add, causes_data.conditions(market), events)
    if market == "spp":
        breach_numbers(add, store.read_table("causes_spp_states"))
    if market == "caiso":
        relaxed_numbers(add, store.read_table("causes_caiso_costs"))
    settled, context, reports, read_through = monitors.settled(market), monitors.context(market), monitors.reports().set_index("report"), monitors.read_through(market)
    words["events"] = []
    for e in events.itertuples():
        key = f"e{e.rank:02d}"
        numbers, card_words = card(market, e, lines[lines["event"] == e.event], seen[seen["event"] == e.event], second.get(e.event), low.get(e.event), accounts.get(e.event),
                                   extra.get(e.event), again.get(e.event))
        for name, value, text, note in numbers:
            res.add(f"causes.{market}.{key}.{name}", value, text, SRC, note)
        said = mentions(market, hours[hours["event"] == e.event], settled, reports)
        words["events"].append({"id": key, **card_words, "monitor": said} | ({"month": told[e.event]} if e.event in told else {}))
        here = hours[hours["headline"] & (hours["event"] == e.event)]
        month = passages(market, here, context, reports, e.kind, top_names(lines, e.event) if e.kind != "market-wide" else set())
        if said:            # the dated cause comes first, and a passage only follows it to say that it names the same line
            month = [x for x in month if x["same"]]
        if month:
            words["events"][-1]["also" if said else "context"] = month
        elif not said and clean.local_parts(here["ts_utc"], markets.MARKETS[market].tz)["local_date"].min() > read_through:
            words["events"][-1]["unread"] = True
    left = [e for e in words["events"] if e["verdict"] == "not explained" and not (e["second"] or {}).get("settled")]
    add("list.left", len(left), "events with a local part for which no reading of the files settles on a line")
    if market == "caiso":
        add("iso.only", sum(bool((e["iso"] or {}).get("limits")) for e in left), "of those, the ones for which California ISO's own table names a limit")
    dated, month, unread = ([bool(e.get(x)) for e in words["events"]] for x in ("monitor", "context", "unread"))
    add("context.dated", sum(dated), "listed events with a dated cause in the monitor's reports")
    add("context.events", sum(month), "listed events with no dated cause for which the reports have a passage about the month, the season or the day")
    add("context.local", sum(m and e["kind"] != "market-wide" for m, e in zip(month, words["events"])), "of those, the ones with a local part")
    add("context.unread", sum(unread), "listed events later than the last report")
    add("context.none", len(dated) - sum(dated) - sum(month) - sum(unread), "listed events for which nothing was found in the reports")
    if context["lines"].map(len).any():
        same = [any(x["same"] for x in [*e.get("context", []), *e.get("also", [])]) for e in words["events"]]
        add("context.same", sum(same), "events with a local part in which the line with the most dollars, named or not, is one that a passage about that month or year names")
        add("context.named_same", sum(s and e["verdict"] != "not explained" for s, e in zip(same, words["events"])), "of those, the events with a line named here")
    return words


def rules(res: Results) -> None:
    """The plan's fixed settings for this part of the study, for the pages that state them."""
    res.drop_prefix("rules.causes.")
    whole = lambda v: fmt_pct(v, 0)        # noqa: E731
    for name, value, text, note in (
            ("list", causes.LIST_SIZE, fmt_int, "events explained in each market, the largest first"),
            ("local_low", causes.SHARED_MAX, whole, "local share at or below which an event is market-wide"),
            ("local_high", causes.LOCAL_MIN, whole, "local share at or above which an event is local"),
            ("r2", causes.MIN_R2, fmt_num, "R-squared the main fit needs at the location before a line is named"),
            ("miss", causes.WITHIN, whole, "most the lines may miss the charge by before no line is named"),
            ("days", weights.WINDOW, fmt_int, "days on each side of an event's day in the main fit"),
            ("forward_days", weights.FORWARD, fmt_int, "days before in the forward fit"),
            ("resamples", weights.RESAMPLES, fmt_int, "times the days are resampled for a line's range"),
            ("together", weights.TOGETHER, lambda v: fmt_num(v, 2), "correlation of two limits' costs, in either direction, from which they are listed as one"),
            ("shown", SHOWN, whole, "least share of the charge a listed line carried"),
            ("unsure", UNSURE, whole, "the same for a line whose range reaches zero"),
            ("alone_days", direct.ON_DAYS, fmt_int, "days on which a line has to have had the only cost before its weight is read off the price"),
            ("alone_cost", direct.SMALL, usd, "least cost of a line in an interval its weight is read from"),
            ("alone_spread", direct.STEADY, lambda v: fmt_num(v, 2), "most the 5th and 95th percentile of a line's readings may be apart"),
            ("alone_per", direct.PER_WEIGHT, fmt_int, "intervals an event needs for each weight that has to be solved from the event itself"),
            ("unusual", checks.HIGH, whole, "share of the month's hours a level has to pass to count as unusual"),
            ("rare", checks.RARE, whole, "most of the ordinary hours that may hold a new outage for one to be called likely"),
            ("kv", checks.MIN_KV, fmt_int, "lowest voltage, in kilovolts, at which a line going out is counted"),
            ("before", checks.BEFORE / pd.Timedelta(minutes=1), fmt_int, "minutes before the highest 5-minute price in which a line has to go out"),
            ("small", SMALL, whole, "share of the price of power below which a price of reserves is counted as small"),
            ("quick_floor", causes.SHORTCUT_FROM, usd, "congestion at a location before the costliest line is compared with the one that moved the price most"),
            ("apart", causes.FAR_APART, usd, "how far apart a market's prices have to be in an hour that tests the average its energy part behaves like")):
        res.add(f"rules.causes.{name}", value, text(value), "docs/plan.md, section 10", note)


def register(res: Results, log=print) -> dict[str, dict]:
    res.drop_prefix("causes.")
    rules(res)
    out = {}
    for market in causes_study.MARKETS:
        out[market] = report(res, market)
        log(f"{market}: {sum(k.startswith(f'causes.{market}.') for k in res.entries):,} numbers")
    return out


def score_table(market: str) -> dict:
    """R-squared and the share of congestion dollars accounted for, by location and span, for the main and the
    forward fit. The page's chart draws this."""
    scores = store.read_table(f"causes_{market}_scores")
    spans = [MAIN_SPAN] + sorted(s for s in scores["span"].unique() if s != MAIN_SPAN)
    zones = [x.key for x in markets.MARKETS[market].locations] + ["all"]
    out = {"spans": spans, "zones": [{"key": z, "label": "All locations" if z == "all" else place(market, z)} for z in zones]}
    for name in ("main", "forward"):
        at = scores[scores["fit"] == name].set_index(["span", "zone"])
        out[name] = {span: [[round(float(at.loc[(span, z), c]), 4) for c in ("r2", "share")] for z in zones] for span in spans}
    return out


def write(words: dict[str, dict], drawn: dict[str, dict], out: Path | None = None) -> None:
    """The words the pages print next to registered numbers, and what their charts draw."""
    out = Path(out or config.SITE_SRC / "data") / "causes"
    for name, content in {**words, **drawn, "scores": {m: score_table(m) for m in words}}.items():
        sitedata.dump(out / f"{name}.json", content)
