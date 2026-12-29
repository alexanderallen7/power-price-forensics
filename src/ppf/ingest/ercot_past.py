"""Past months of ERCOT's reports by dispatch run, from the archive behind its free account (docs/plan.md, section 10).

ERCOT packs a month as thousands of small zips, one for each time it posted. What is kept is one zip a month with the rows
the study reads, as ERCOT wrote them: every row of the line limits, and the price at each hub and load zone. The price
files also list about 700 plants and batteries, and keeping those would take 4 GB for these years. ERCOT lets the same
report be downloaded three times a year, so a month that is held is never asked for again.
"""
from __future__ import annotations

import io
import re
import zipfile
from datetime import date
from typing import Callable

import pandas as pd

from . import ercot_causes, ercot_reports

REPORTS = {name: ercot_reports.REPORTS[name].code for name in ("limits", "lmp")}
KEEP = {"limits": None, "lmp": (b",HB_", b",LZ_")}         # what a row has to hold to be kept
PARSE = {"limits": ercot_causes.parse_lines, "lmp": ercot_causes.parse_prices}


def raw_path(report: str, y: int, m: int) -> str:
    return f"ercot_archive/{report}/{y}{m:02d}.zip"


def _posted(name: str) -> str:
    """When a file was posted, from its name: to the thousandth of a second through 2024, and to the second since."""
    found = re.search(r"\.(\d{8})\.(\d{6}(?:\d{3})?)\.", name)
    if not found:
        raise ValueError(f"ERCOT file name {name!r} has no posting time")
    return found.group(1) + found.group(2).ljust(9, "0")


def pack(contents: list[bytes], keep: tuple[bytes, ...] | None) -> bytes:
    """One zip from ERCOT's: the rows of every file in the order they were posted, under one heading. Files with other
    columns get a member of their own. The same files always make the same bytes."""
    posted = []
    for content in contents:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            posted += [(_posted(name), name, ercot_reports.unpack(z.read(name))) for name in z.namelist()]
    tables: dict[bytes, list[bytes]] = {}
    for _, _, body in sorted(posted):
        head, *rows = body.splitlines()
        tables.setdefault(head.strip(), []).extend(r for r in rows if r.strip() and (keep is None or any(k in r for k in keep)))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for n, (head, rows) in enumerate(tables.items(), start=1):
            z.writestr(zipfile.ZipInfo(f"{n}.csv"), b"\n".join([head, *rows]) + b"\n", zipfile.ZIP_DEFLATED)
    return out.getvalue()


def ingest(cache, signed_in: Callable, months: list[tuple[int, int]], last: date, log=print) -> None:
    """Fetch the months not held yet. A month ERCOT has no file for yet is made from its single files, through `last`.
    `signed_in` opens the archive, and is called only when something is missing. The code for the account is loaded here
    and nowhere else, so nothing that only reads the kept months can reach it."""
    from .ercot_archive import API, MOST_FILES
    missing = {report: [(y, m) for y, m in months if not cache.has(raw_path(report, y, m))] for report in REPORTS}
    log(f"ercot: {len(months) * len(REPORTS)} monthly files by dispatch run wanted, {sum(map(len, missing.values()))} to download")
    if not any(missing.values()):
        return
    archive, end = signed_in(), pd.Timestamp(last) + pd.Timedelta(hours=25)         # an hour's limits are posted after it ends
    for report, wanted in missing.items():
        code = REPORTS[report]
        monthly = {f.name[-7:]: f.doc_id for f in archive.listed(code, "bundle")} if wanted else {}
        for y, m in wanted:
            doc_id = monthly.get(f"{y}-{m:02d}")
            address = f"{API}/{'archive' if doc_id is None else 'bundle'}/{code.lower()}"

            def fetch(_: str) -> bytes:
                if doc_id is not None:
                    return pack([archive.month(code, doc_id)], KEEP[report])
                first = pd.Timestamp(y, m, 1)
                ids = [f.doc_id for f in archive.listed(code, "archive", first, min(end, first + pd.offsets.MonthBegin(1)))]
                return pack([archive.download(code, ids[n:n + MOST_FILES]) for n in range(0, len(ids), MOST_FILES)], KEEP[report])

            kept = cache.get(address if doc_id is None else f"{address}?download={doc_id}", raw_path(report, y, m), fetch=fetch)
            log(f"  {report} {y}-{m:02d}: {len(kept) / 1e6:.1f} MB kept")


def read_month(report: str, content: bytes) -> pd.DataFrame:
    """A kept month as the parsers of ERCOT's daily files give it."""
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        return pd.concat([PARSE[report](ercot_causes.frame(z.read(n).decode("utf-8-sig"))) for n in z.namelist()], ignore_index=True)
