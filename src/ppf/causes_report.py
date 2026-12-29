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

from . import (cases, causes, causes_study, checks, clean, compare, config, line_names, markets, monitors, pairing, root_causes, sitedata,
               store, weights)
from .ingest import caiso_causes, ercot_years
from .ingest.caiso_causes import set_for_outage
from .results import Results, fmt_int, fmt_num, fmt_pct, fmt_usd

SRC = "ppf.causes_report.register"
SHOWN = 0.03                # a line is listed when it carried at least this share of the charge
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
SMALL = 0.05                # a price of reserves below this share of the price of power is counted as small
# When the last order to cut customers off in the February 2021 storm had been called back. That was just before midnight (2021 report, page 11).
CUTS_END = pd.Timestamp("2021-02-18", tz="America/Chicago")
# ERCOT's highest price cap, $9,000 through 2021 and $5,000 from January 1, 2022 (2022 report, page 51)
CAP, CAP_CUT = (9000.0, 5000.0), pd.Timestamp("2022-01-01", tz="America/Chicago")
# The periods ERCOT's charge for scarce reserves is summed over, apart from the February 2021 storm. "new" is the months for which
# the monitor puts a cost on ERCOT's new reserve product (2023 report, page 57). On January 1, 2022 the charge was reset to start
# while more power is in reserve (2022 report, page 51), and it ended when December 5, 2025 began.
CHARGE_PERIODS = {"2021": ("2021-02-21", "2021-12-31"), "2022": ("2022-01-01", "2022-12-31"), "early_2023": ("2023-01-01", "2023-06-09"),
                  "new": ("2023-06-10", "2023-11-30"), "later": ("2023-12-01", "2025-12-04")}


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
    """The lines an event's page lists: a range clear of zero, and enough of the charge to matter."""
    return lines[~lines["rare"] & lines["clear"] & (lines["dollars"] > 0) & (lines["dollars"] >= SHOWN * paired)]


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


def passages(market: str, hours: pd.DataFrame, table: pd.DataFrame, reports: pd.DataFrame) -> list[dict]:
    """The passages of monitors.context whose dates and area hold one of these spike hours."""
    days = clean.local_parts(hours["ts_utc"], markets.MARKETS[market].tz)["local_date"].to_numpy()
    zones = hours["zone"].to_numpy()
    return [cited(m, reports) for m in table.itertuples()
            if (np.isin(zones, causes_study.zone_codes(market, m.zones)) & (days >= m.first_day) & (days <= m.last_day)).any()]


def said_by_iso(account: dict | None, lines: pd.DataFrame | None, hours: int) -> dict | None:
    """What California ISO's own table says about an event, in words. `same` tells whether a limit it names is the line
    with the most dollars in this study's fit, for an event that has one."""
    if account is None:
        return None
    named = [{"plain": line_names.plain("caiso", x), "label": line_names.label("caiso", x)} for x in account["limits"]]
    same = any(root_causes.same(x, lines.iloc[0]["lines"][0]) for x in account["limits"]) if named and lines is not None and len(lines) else None
    return {"links": [f"{caiso_causes.REPORTS}{x}.html" for x in account["reports"]], "all": account["hours"] == hours,
            "reasons": root_causes.sentence(account["reasons"]), "limits": named, "same": same}


def card(market: str, e, lines: pd.DataFrame, seen: pd.DataFrame, typical: tuple[float, str] | None = None, least: tuple[str, float, float, str] | None = None,
         account: dict | None = None, added: tuple[float, float] | None = None) -> tuple[list[tuple], dict]:
    """One event as (numbers, words). A number is (name, value, text, note). `typical` is the local share and the kind
    at the event's typical location, in a market that has the second count. `least` is the location that rose the
    least over the same hours, by how much, the share of the rise it was spared and the kind that share gives. `account` is what California ISO's own table says, and `added` is what
    ERCOT added to every price for scarce reserves and for reliability. The pages these words go to say which cable from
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
             "typical": None, "lines": [], "others": False, "rare": [], "checks": [], "log": [], "out": [], "likely": False}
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
    if e.verdict == causes_study.NOT_CHECKED:
        numbers.append(("congestion", e.congestion, usd(e.congestion), "the part of the price that belongs to the location, added up over the spike hours"))
    elif e.kind in ("local", "both"):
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
            words["top_fail"] = "share" if len(weighed) and weighed.iloc[0]["clear"] else "range"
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
            words["lines"].append({"id": f"l{n}", "name": slug(line.lines[0]), "plain": line_names.plain(market, line.lines[0], after=True), "label": names}
                                  | ({"outage": True} if market == "caiso" and set_for_outage(line.lines[0]) else {}))
        others = len(weighed) - len(listed)
        if others:
            left = e.predicted - listed["dollars"].sum()
            numbers += [("others", others, fmt_int(others), "other lines at their limit with a weight"),
                        ("other_dollars", left, usd(left), "what those lines add up to")]
            words["others"] = True
        if len(rare):
            numbers.append(("rare", len(rare), fmt_int(len(rare)), "lines at their limit on too few days to weigh"))
            top = rare.sort_values("cost", ascending=False, kind="stable")["lines"].map(lambda x: line_names.label(market, x[0]))
            words["rare"] = list(dict.fromkeys(top))[:RARE_NAMED]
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
                        ("out_share", c.value, fmt_pct(c.value), "share of the previous 30 days' hours with a new outage at that voltage")]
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


def overall(add, market: str, typical: pd.DataFrame | None, least: pd.DataFrame) -> dict:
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
    order = []
    if market in causes_study.LINED:
        order = lines_named(add, market, needs)
        fit_numbers(add, market)
    else:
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


def cap_numbers(add, quarters: pd.DataFrame) -> None:
    """ERCOT's charge for scarce reserves in the quarter hours when the price of power itself was at its cap."""
    at, end = quarters["ts_utc"], ercot_years.TOGETHER.tz_localize("America/Chicago")
    full = quarters[(at < end) & (quarters["energy"] >= np.where(at < CAP_CUT, *CAP) - 1)]
    add("charge.cap.n", len(full), "quarter hours from January 1, 2021 to December 4, 2025 in which ERCOT's system price was within a dollar of its highest cap")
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
        leads = [line_names.group(market, x["lines"].iloc[0][0]) for _, x in lines[lines["event"].isin(needs["event"])].groupby("event")]
        for name, what in (("north_south", "one of the three main lines between northern and southern California or the limit set in case two of them trip"), ("oregon", "the limit on the lines from Oregon")):
            add(f"list.top.{name}", leads.count(name), f"events with a local part in which the line with the most dollars, named or not, is {what}")

    # which lines come up: the top line of each named event, and every event in which a line is listed
    tops, seen_in, dollars = {}, {}, {}
    for e in named.itertuples():
        listed = shown(lines[lines["event"] == e.event], e.actual_paired)
        for n, line in enumerate(listed.itertuples()):
            name = line_names.bare(line.lines[0])
            tops[name] = tops.get(name, 0) + (n == 0)
            seen_in[name], dollars[name] = seen_in.get(name, 0) + 1, dollars.get(name, 0.0) + line.dollars
    order = sorted((n for n in tops if tops[n]), key=lambda n: (-tops[n], -dollars[n]))
    for name in order:
        words = line_names.label(market, name)
        add(f"line.{slug(name)}.top", tops[name], f"{words}: named events in which it carried the most")
        add(f"line.{slug(name)}.in", seen_in[name], f"{words}: named events in which it is listed")
        add(f"line.{slug(name)}.dollars", dollars[name], f"{words}: its dollars in those events, added up", usd)
    add("line.count", len(order), "different lines that carried the most in a named event")
    return order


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
    replayed = replay_numbers(add, market)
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
    add("data.used_share", float(used.mean()), "the same as a share", fmt_pct)


def replay_numbers(add, market: str) -> pd.DataFrame:
    """The daily page's rule on every spike day of 2026: how often the highest hour was market-wide."""
    replayed, (_, through) = store.read_table(f"causes_{market}_daily"), causes_study.REPLAYED[market]
    wide = int((replayed["kind"] == "market-wide").sum())
    add("daily.through", f"{through:%Y-%m-%d}", "last day the daily page's rule was replayed on", lambda _: f"{through:%B} {through.day}, {through.year}")
    add("daily.days", len(replayed), "days with a spike from January 1, 2026 through that day")
    add("daily.wide", wide, "of those, days whose highest hour was market-wide")
    add("daily.needs", len(replayed) - wide, "the other days, which need a line")
    return replayed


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
    added = store.read_table(f"causes_{market}_added")
    charge = added.loc[causes_study.in_window(added["ts_utc"], tz), "reserve"].dropna()
    add("charge.hours", len(charge), "hours from January 1, 2021 to December 4, 2025, when ERCOT had a charge for scarce reserves")
    add("charge.none", float((charge < 0.01).mean()), "share of those hours in which the charge was under one cent", lambda v: fmt_pct(v, 0))
    replay_numbers(add, market)
    saved = store.read_table(f"causes_{market}_saved")
    gap = (saved["congestion"] - saved["settled"]).abs()
    first, last = (f"{d:%B} {d.day}" for d in causes_study.SAVED)
    add("daily.compared", len(saved), f"location-hours from {first} to {last}, 2026 with a local part from both the saved dispatch runs and ERCOT's settled prices")
    add("daily.close", float((gap <= CLOSE).mean()), "share of those in which the two are within two cents", fmt_pct)
    add("daily.most", float(gap.max()), "the most they differ in any of them", fmt_usd)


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
        if market in causes_study.LINED or name not in ("answered", "on_path", "largest_on_path"):
            add(f"monitor.{name}", t[name], note)
    add("monitor.partial", t["with_spike"] - t["agree"] - t["opposite"], "events where one gives both kinds and the other gives only one of them")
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


def iso_numbers(add, events: pd.DataFrame, lines: pd.DataFrame, accounts: dict) -> None:
    """How this study's answers compare with California ISO's own table. It was found after the results, so it scores nothing."""
    largest = {e: x["lines"].iloc[0][0] for e, x in lines.groupby("event", sort=False)}
    counts = root_causes.count(events, accounts, largest)
    for name, note in (("rows", "events on the list with a row in California ISO's own table of causes"),
                       ("named_row", "of the events with a line named here, those with a row"), ("named_same", "of those, events for which its table names the same line"),
                       ("unexplained_limit", "of the events not explained here, those for which its table names a limit"),
                       ("unexplained_same", "of those, events in which that is the line with the most dollars here"),
                       ("wide_row", "of the market-wide events, those with a row"), ("wide_none", "of those, events for which it names no limit")):
        add(f"iso.{name}", counts[name], note)


def report(res: Results, market: str) -> dict:
    """Registers one market and returns the words its pages need."""
    def add(name: str, value, note: str, text=fmt_int) -> None:
        res.add(f"causes.{market}.{name}", value, text(value), SRC, note)

    hourly = causes_study.hourly(market)
    found = causes.find(market, hourly)
    hours, typical, least = found.hours, causes_study.typical(market, found.hours), causes.least(found, hourly)
    words = overall(add, market, typical, least)
    words["monitor"] = comparison(add, market, typical)
    events, seen = (store.read_table(f"causes_{market}_{n}") for n in ("events", "checks"))
    lines = store.read_table(f"causes_{market}_lines") if market in causes_study.LINED else pd.DataFrame(columns=["event", "lines"])
    second = {} if typical is None else {t.event: (t.local_share, t.kind) for t in typical.itertuples()}
    low = {x.event: (x.least, x.least_rise, x.gap, x.gap_kind) for x in least.itertuples() if x.least is not None}
    reference_numbers(add, market, found)
    accounts = iso_accounts(events, hours) if market == "caiso" else {}
    if accounts:
        iso_numbers(add, events, lines, accounts)
    extra = {}
    if market == "ercot":
        charges = causes.charges(found, store.read_table("causes_ercot_added"))
        charge_numbers(add, events, charges)
        cap_numbers(add, ercot_years.quarter_hours(store.read("ercot", "system", "run_utc, energy")).merge(store.read("ercot", "adders"), on="ts_utc"))
        add("cited.new_reserve", 12e9, "what the monitor says ERCOT's new reserve product added to the cost of real-time power from June 10 through November 2023 (its 2023 report, page 57)",
            lambda v: f"${v / 1e9:.0f} billion")
        extra = {x.event: (x.reserve, x.reliability) for x in charges.itertuples()}
        storm = hours[hours["headline"] & (hours["event"] == events.loc[events["rank"] == 1, "event"].item())]
        storm_numbers(add, storm, store.read_table("causes_ercot_added"), *(res.value(f"cases.uri.ercot.ref.cap_run_{x}") for x in ("start", "end")))
        misdated_numbers(add, store.read_table("causes_ercot_misdated"), hourly)
    if "reserves" in set(seen["check"]):
        high = seen[(seen["check"] == "reserves") & (seen["seen"] == True)].merge(events[["event", "peak"]], on="event")        # noqa: E712
        add("checks.reserves.small", int((high["value"] < SMALL * high["peak"]).sum()), "of the events in which the price of reserves was high for the month, those where it was under 5% of the price of power at the peak")
    settled, context, reports = monitors.settled(market), monitors.context(market), monitors.reports().set_index("report")
    words["events"] = []
    for e in events.itertuples():
        key = f"e{e.rank:02d}"
        numbers, card_words = card(market, e, lines[lines["event"] == e.event], seen[seen["event"] == e.event], second.get(e.event), low.get(e.event), accounts.get(e.event),
                                   extra.get(e.event))
        for name, value, text, note in numbers:
            res.add(f"causes.{market}.{key}.{name}", value, text, SRC, note)
        said = mentions(market, hours[hours["event"] == e.event], settled, reports)
        words["events"].append({"id": key, **card_words, "monitor": said})
        month = passages(market, hours[hours["headline"] & (hours["event"] == e.event)], context, reports) if e.kind != "market-wide" else []
        if month:
            words["events"][-1]["context"] = month
    if len(context):
        add("context.events", sum("context" in e for e in words["events"]), "events with a local part for which the monitor's reports have a passage about the month or the day, and which are not in the key for it")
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
            ("shown", SHOWN, whole, "least share of the charge a listed line carried"),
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
    for name, content in {**words, **drawn, "scores": {m: score_table(m) for m in words if m in causes_study.LINED}}.items():
        sitedata.dump(out / f"{name}.json", content)
