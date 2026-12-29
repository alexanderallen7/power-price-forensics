"""What the official market monitors said caused dated events (docs/plan.md, Q16).

The files in `monitors/` hold two codings of the monitors' reports, the mentions as settled, and the key
made from them. The key was committed before any event was run through the method in causes.py.
"""
from __future__ import annotations

import csv
from pathlib import Path

import pandas as pd

from . import causes, config, markets

DIR = config.ROOT / "monitors"
ON_THE_MARKET = {"reserves_short", "ramp_short", "high_demand", "demand_over_forecast", "plant_outages",
                 "fuel_cost", "low_imports", "low_wind", "operator_action"}
ON_AN_AREA = {"line_limits", "line_outages", "thunderstorm_alert", "local_shortage"}
LOCATIONS = {"nyiso": {config.zone_letter(z): config.zone_label(z) for z in config.NYISO_ZONE_ORDER},
             "spp": {"north": "North Hub", "south": "South Hub"}, "caiso": {"np15": "NP-15", "zp26": "ZP-26", "sp15": "SP-15"},
             "ercot": {x.key: x.key for x in markets.MARKETS["ercot"].locations}}
LISTS = ("zones", "effect", "reasons", "at_limit", "out", "lines")
COLUMNS = ["entry", "first_day", "last_day", "zones", "effect", "run", "reasons", "kind", "at_limit", "out", "pages", "use"]


def kind_of(reasons) -> str:
    """Market-wide, local or both, from the reasons a report gives."""
    unknown = set(reasons) - ON_THE_MARKET - ON_AN_AREA
    if unknown or not reasons:
        raise ValueError(f"unknown reasons {sorted(unknown)}")
    wide, local = bool(set(reasons) & ON_THE_MARKET), bool(set(reasons) & ON_AN_AREA)
    return "both" if wide and local else "market-wide" if wide else "local"


def _read(path: Path) -> pd.DataFrame:
    table = pd.read_csv(path, dtype=str, keep_default_na=False)
    for column in LISTS:
        if column in table.columns:
            table[column] = [tuple(x for x in text.split(";") if x) for text in table[column]]
    for column in ("first_day", "last_day"):
        table[column] = pd.to_datetime(table[column])
    return table


def reports() -> pd.DataFrame:
    return pd.read_csv(DIR / "reports.csv", dtype=str)


def _of(table: pd.DataFrame, market: str) -> pd.DataFrame:
    """Rows of one market, with "all" written out."""
    mine = set(reports().query("market == @market")["report"])
    table = table[table["report"].isin(mine)].reset_index(drop=True)
    table["zones"] = [tuple(LOCATIONS[market]) if z == ("all",) else z for z in table["zones"]]
    return table


def coding(market: str, which: int) -> pd.DataFrame:
    return _of(_read(DIR / f"coding_{which}.csv"), market)


def settled(market: str) -> pd.DataFrame:
    """The mentions that were kept."""
    table = _of(_read(DIR / f"settled_{market}.csv"), market)
    table["kind"] = [kind_of(r) for r in table["reasons"]]
    return table[table["kept"] == "yes"].reset_index(drop=True)


def context(market: str) -> pd.DataFrame:
    """Passages about a month, a season or a long outage, or about a day the report gives no cause for. They were looked
    up after the results, so they are printed and are not in the key. `about` tells one about the whole market from one
    about an area or a line. `lines` holds ERCOT's names for the lines a passage is about, and only Texas's file has it."""
    table = _of(_read(DIR / f"context_{market}.csv"), market)
    return table if "lines" in table else table.assign(lines=[()] * len(table))


def months(market: str) -> pd.DataFrame | None:
    """The limits that an operator's own report on a month gives as what drove congestion. They were looked up after the
    results, so they are printed and score nothing. Only ERCOT's are read, for the months of its events with a local part."""
    path = DIR / f"months_{market}.csv"
    return pd.read_csv(path, dtype={"month": str}, keep_default_na=False) if path.exists() else None


ENDS = {"Q1": 3, "Q2": 6, "Q3": 9, "Q4": 12, "annual": 12, "Winter": 2, "Spring": 5, "Summer": 8, "Fall": 11}


def last_day(report: str) -> pd.Timestamp | None:
    """The last day of the quarter, season or year a report is about, from its name. None for a report on one storm."""
    market, year, part = report.split("-", 2)
    return None if not year.isdigit() else pd.Timestamp(int(year), ENDS[part], 1) + pd.offsets.MonthEnd(0)


def read_through(market: str) -> pd.Timestamp:
    """The last day that any of a market's reports covers."""
    return max(day for day in reports().query("market == @market")["report"].map(last_day) if pd.notna(day))


def _overlap(a, b) -> float:
    """How much two mentions share, as a product of shares: days, locations, what was high. 0 if not the same."""
    if a.report != b.report:
        return 0.0
    first, last = max(a.first_day, b.first_day), min(a.last_day, b.last_day)
    if last < first:
        return 0.0
    days = ((last - first).days + 1) / ((max(a.last_day, b.last_day) - min(a.first_day, b.first_day)).days + 1)
    share = lambda x, y: len(set(x) & set(y)) / len(set(x) | set(y))
    return days * share(a.zones, b.zones) * share(a.effect, b.effect)


def match(one: pd.DataFrame, two: pd.DataFrame) -> list[tuple[int, int]]:
    """Which mentions of two codings are the same one. Each is used once, best overlap first."""
    pairs = sorted(((-_overlap(a, b), a.Index, b.Index) for a in one.itertuples() for b in two.itertuples()))
    used_one, used_two, out = set(), set(), []
    for size, i, j in pairs:
        if size < 0 and i not in used_one and j not in used_two:
            used_one.add(i)
            used_two.add(j)
            out.append((i, j))
    return sorted(out)


def agreement(market: str) -> dict[str, int]:
    one, two = coding(market, 1), coding(market, 2)
    pairs = match(one, two)
    return {"first": len(one), "second": len(two), "both": len(pairs),
            "same_kind": sum(one.loc[i, "kind"] == two.loc[j, "kind"] for i, j in pairs)}


def merge(market: str, mentions: pd.DataFrame) -> pd.DataFrame:
    """Mentions of the same locations whose dates overlap, as one event each."""
    groups: list[dict] = []
    for m in mentions.sort_values(["first_day", "last_day"], kind="stable").itertuples():
        here = next((g for g in groups if g["zones"] == m.zones and g["last_day"] >= m.first_day), None)
        if here is None:
            here = {"first_day": m.first_day, "last_day": m.last_day, "zones": m.zones, "runs": [],
                    "effect": [], "reasons": [], "at_limit": [], "out": [], "pages": []}
            groups.append(here)
        here["last_day"] = max(here["last_day"], m.last_day)
        here["runs"].append(m.run)
        here["pages"].append(f"{m.report} p{m.page}")
        for column in ("effect", "reasons", "at_limit", "out"):
            here[column] += [x for x in getattr(m, column) if x not in here[column]]
    rows = []
    for g in groups:
        run = g["runs"][0] if len(set(g["runs"])) == 1 else "both" if {"da", "both"} & set(g["runs"]) else "rt"
        rows.append({"entry": f"{market}-{g['first_day']:%Y%m%d}-{''.join(g['zones']) if len(g['zones']) < len(LOCATIONS[market]) else 'all'}",
                     **{c: g[c] for c in ("first_day", "last_day", "zones", "effect", "reasons", "at_limit", "out", "pages")},
                     "run": run, "kind": kind_of(g["reasons"]),
                     "use": "worked example" if causes.worked(market, g["first_day"], g["last_day"]) else "day-ahead only" if run == "da" else "scored"})
    out = pd.DataFrame(rows)[COLUMNS].sort_values(["first_day", "entry"], kind="stable").reset_index(drop=True)
    if out["entry"].duplicated().any():
        raise ValueError("two events of the key share a name")
    return out


def key(market: str) -> pd.DataFrame:
    table = _read(DIR / f"key_{market}.csv")
    table["pages"] = [tuple(p.split(";")) for p in table["pages"]]
    return table


def paths(market: str) -> dict[str, list[str]]:
    """The operator's lines on each path or line a monitor names."""
    table = pd.read_csv(DIR / "paths.csv", dtype=str)
    return table[table["market"] == market].groupby("path")["line"].agg(list).to_dict()


def write_keys() -> None:
    for market in LOCATIONS:
        table = merge(market, settled(market))
        with open(DIR / f"key_{market}.csv", "w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(COLUMNS)
            for row in table.itertuples(index=False):
                writer.writerow([";".join(v) if isinstance(v, (list, tuple)) else f"{v:%Y-%m-%d}" if isinstance(v, pd.Timestamp) else v
                                 for v in row])
