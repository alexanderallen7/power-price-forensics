"""What California ISO itself said about the biggest events, set next to this study's answers.

The ISO's market performance reports list the hours with an extreme real-time price and the cause of each. That is
the operator's own account and not the monitor's. A separate review of this study found it after the results were in,
so it's shown and counted, and it scores nothing (docs/plan.md, section 10).
"""
from __future__ import annotations

import pandas as pd

from . import line_names
from .ingest.caiso_causes import REASONS


def same(a: str, b: str) -> bool:
    """Whether two names are of one line. The part of it that was at its limit can differ."""
    return line_names.label("caiso", a) == line_names.label("caiso", b)


def account(hours: pd.DatetimeIndex, rows: pd.DataFrame) -> dict | None:
    """What the ISO's table says about an event's spike hours, or None when it has no row for any of them: how many of
    the hours it covers, the reasons, and the limits with the one named for the most of those hours first."""
    held = set(hours)
    met = [(held & set(r.hours), r) for r in rows.itertuples()]
    met = [(h, r) for h, r in met if h]
    if not met:
        return None
    named: dict[str, int] = {}
    for h, r in met:
        for limit in r.limits:
            named[limit] = named.get(limit, 0) + len(h)
    given = {reason for _, r in met for reason in r.reasons}
    return {"hours": len(set().union(*(h for h, _ in met))), "reports": list(dict.fromkeys(r.report for _, r in met)),
            "reasons": [x for x in REASONS if x in given], "limits": sorted(named, key=lambda x: -named[x])}


def count(events: pd.DataFrame, accounts: dict, largest: dict) -> dict:
    """How the two compare over a list of events. `largest` is the line with the most dollars in this study's fit, named
    here or not."""
    has = lambda e: accounts.get(e) is not None                                                     # noqa: E731
    limit = lambda e: has(e) and bool(accounts[e]["limits"])                                        # noqa: E731
    agree = lambda e: limit(e) and any(same(x, largest[e]) for x in accounts[e]["limits"])          # noqa: E731
    wide, missing = events["kind"] == "market-wide", events["verdict"] == "not explained"
    groups = {"named": events.loc[~wide & ~missing, "event"], "unexplained": events.loc[missing, "event"], "wide": events.loc[wide, "event"]}
    return {"rows": sum(map(has, events["event"])),
            "named": len(groups["named"]), "named_row": sum(map(has, groups["named"])), "named_same": sum(map(agree, groups["named"])),
            "unexplained": len(groups["unexplained"]), "unexplained_limit": sum(map(limit, groups["unexplained"])), "unexplained_same": sum(map(agree, groups["unexplained"])),
            "wide": len(groups["wide"]), "wide_row": sum(map(has, groups["wide"])), "wide_none": sum(has(e) and not limit(e) for e in groups["wide"])}


def sentence(reasons: list[str]) -> str:
    words = [REASONS[r] for r in reasons]
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"
