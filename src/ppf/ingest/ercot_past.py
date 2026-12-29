"""Past months of ERCOT's reports, from the archive behind its free account (docs/plan.md, section 10).

ERCOT packs a month as hundreds or thousands of small zips, one for each time it posted. What is kept is one zip a month with
the rows the study reads, as ERCOT wrote them:

  limits   every row of the line limits, by dispatch run
  lmp      the price at each hub and load zone, by dispatch run. The files also list about 700 plants and batteries, and
           keeping those would take 4 GB for these years
  wind     each day's hours twice: from the last report posted before ten the morning before, which has ERCOT's forecast,
  solar    and from the last one posted the day after, which has what ran
  outages  each hour's plants out, from the report posted as the hour began. In 2021 a report listed only the hours to come

ERCOT lets the same report be downloaded three times a year, so a month that is held is never asked for again.
"""
from __future__ import annotations

import io
import re
import zipfile
from datetime import date
from typing import Callable, NamedTuple

import pandas as pd

from . import ercot_causes, ercot_reports

REPORTS = {name: ercot_reports.REPORTS[name].code for name in ("limits", "lmp", "wind", "solar", "outages")}
PLACES = (b",HB_", b",LZ_")
AHEAD, AFTER = "ahead", "after"         # the two parts of a month of wind or solar


class Posting(NamedTuple):
    posted: pd.Timestamp                # on ERCOT's clock
    name: str


def raw_path(report: str, y: int, m: int) -> str:
    return f"ercot_archive/{report}/{y}{m:02d}.zip"


def _posting(name: str) -> Posting:
    """A file by its name, which gives the time to the thousandth of a second through 2024 and to the second since."""
    found = re.search(r"\.(\d{8})\.(\d{6}(?:\d{3})?)\.", name)
    if not found:
        raise ValueError(f"ERCOT file name {name!r} has no posting time")
    return Posting(pd.to_datetime(found.group(1) + found.group(2).ljust(9, "0"), format="%Y%m%d%H%M%S%f"), name)


def wanted(report: str, postings: list) -> list[tuple]:
    """What is kept of a report's postings: the posting, the part of the month's file it goes in, and what a row has to hold,
    any one of these, or None for every row."""
    postings = sorted(postings, key=lambda p: (p.posted, p.name))
    if report in ("limits", "lmp"):
        return [(p, "", PLACES if report == "lmp" else None) for p in postings]
    if report == "outages":
        return [(p, "", (f"{p.posted:%m/%d/%Y},{p.posted.hour + 1:02d},".encode(),)) for p in postings]
    day = lambda p, n: (f"{p.posted + pd.Timedelta(days=n):%m/%d/%Y},".encode(),)               # noqa: E731
    early = {p.posted.date(): p for p in postings if p.posted.hour < ercot_causes.FORECAST_BEFORE}
    last = {p.posted.date(): p for p in postings}
    return [(p, AHEAD, day(p, 1)) for p in early.values()] + [(p, AFTER, day(p, -1)) for p in last.values()]


def pack(report: str, contents: list[bytes]) -> bytes:
    """One zip from ERCOT's: the rows that are kept, in the order they were posted, under one heading. Files with other columns
    get a member of their own. The same files always make the same bytes."""
    inside = {}
    for content in contents:
        z = zipfile.ZipFile(io.BytesIO(content))
        inside |= {_posting(name): z for name in z.namelist()}
    tables: dict[tuple[str, bytes], list[bytes]] = {}
    for posting, part, holds in wanted(report, list(inside)):
        head, *rows = ercot_reports.unpack(inside[posting].read(posting.name)).splitlines()
        tables.setdefault((part, head.strip()), []).extend(r for r in rows if r.strip() and (holds is None or any(h in r for h in holds)))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for n, ((part, head), rows) in enumerate(tables.items(), start=1):
            z.writestr(zipfile.ZipInfo(f"{part}{n}.csv"), b"\n".join([head, *rows]) + b"\n", zipfile.ZIP_DEFLATED)
    return out.getvalue()


def missing(cache, months: list[tuple[int, int]]) -> dict[str, list[tuple[int, int]]]:
    """The months of each report that are not held yet."""
    return {report: [(y, m) for y, m in months if not cache.has(raw_path(report, y, m))] for report in REPORTS}


def ingest(cache, signed_in: Callable, months: list[tuple[int, int]], last: date, log=print) -> None:
    """Fetch the months not held yet. A month ERCOT has no file for yet is made from its single files, through `last`.
    `signed_in` opens the archive, and is called only when something is missing. The code for the account is loaded here
    and nowhere else, so nothing that only reads the kept months can reach it."""
    from .ercot_archive import API, MOST_FILES
    wants = missing(cache, months)
    log(f"ercot: {len(months) * len(REPORTS)} monthly files wanted from ERCOT's archive, {sum(map(len, wants.values()))} to download")
    if not any(wants.values()):
        return
    archive, end = signed_in(), pd.Timestamp(last) + pd.Timedelta(days=2)           # what a day held is posted through the day after
    for report, those in wants.items():
        code = REPORTS[report]
        monthly = {f.name[-7:]: f.doc_id for f in archive.listed(code, "bundle")} if those else {}
        for y, m in those:
            doc_id = monthly.get(f"{y}-{m:02d}")
            address = f"{API}/{'archive' if doc_id is None else 'bundle'}/{code.lower()}"

            def fetch(_: str) -> bytes:
                if doc_id is not None:
                    return pack(report, [archive.month(code, doc_id)])
                first = pd.Timestamp(y, m, 1)
                files = archive.listed(code, "archive", first, min(end, first + pd.offsets.MonthBegin(1)))
                ids = [p.doc_id for p in sorted({p for p, _, _ in wanted(report, files)}, key=lambda p: (p.posted, p.name))]
                return pack(report, [archive.download(code, ids[n:n + MOST_FILES]) for n in range(0, len(ids), MOST_FILES)])

            kept = cache.get(address if doc_id is None else f"{address}?download={doc_id}", raw_path(report, y, m), fetch=fetch)
            log(f"  {report} {y}-{m:02d}: {len(kept) / 1e6:.2f} MB kept")


def read_month(report: str, content: bytes) -> pd.DataFrame:
    """A kept month as the parsers of ERCOT's daily files give it. Wind and solar have a row an hour: what ran, what could have
    where the file says, and the forecast."""
    parse = {"limits": ercot_causes.parse_lines, "lmp": ercot_causes.parse_prices, "outages": ercot_causes.parse_outages}.get(
        report, lambda raw: ercot_causes.parse_renewables(raw, report))
    parts: dict[str, list[pd.DataFrame]] = {}
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        for name in z.namelist():
            parts.setdefault(re.sub(r"\d+\.csv$", "", name), []).append(parse(ercot_causes.frame(z.read(name).decode("utf-8-sig"))))
    tables = {part: pd.concat(t, ignore_index=True) for part, t in parts.items()}
    if AFTER not in tables:
        return tables[""]
    return tables[AFTER][["ts_utc", report, f"{report}_could"]].merge(tables[AHEAD][["ts_utc", f"{report}_forecast"]], on="ts_utc", how="outer")
