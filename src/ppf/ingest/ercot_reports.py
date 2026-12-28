"""ERCOT's short-lived public reports, saved before ERCOT deletes them.

ERCOT's public page keeps what each dispatch run did for only a few days: about five for prices
and about seven for the line limits. This module copies every file it does not have yet. ERCOT
posts each run as its own small zip, so a day of one report is kept here as a single zip of the
CSVs, unchanged, under the names ERCOT posted them with.
"""
from __future__ import annotations

import io
import json
import os
import re
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
import requests

from .. import config
from . import ercot, http

ROOT = config.RAW / "ercot_reports"


@dataclass(frozen=True)
class Report:
    code: str           # ERCOT's product number
    type_id: int        # the number its document list goes by
    holds: str


# In the order they are fetched. The first five are per dispatch run and expire soonest.
REPORTS = {
    "lmp": Report("NP6-788-CD", 12300, "prices at hubs, load zones and plants, by dispatch run"),
    "lambda": Report("NP6-322-CD", 13114, "system lambda, the price every location shares, by dispatch run"),
    "adders": Report("NP6-323-CD", 13221, "price adders by dispatch run"),
    "reserves": Report("NP6-332-CD", 24891, "reserve prices by dispatch run"),
    "limits": Report("NP6-86-CD", 12302, "line limits that were binding, with shadow prices"),
    "wind": Report("NP4-732-CD", 13028, "wind output, actual and forecast"),
    "solar": Report("NP4-737-CD", 13483, "solar output, actual and forecast"),
    "load_forecast": Report("NP3-565-CD", 14837, "load forecast by model and weather zone"),
    "load": Report("NP6-345-CD", 13101, "actual load by weather zone"),
    "outages": Report("NP3-233-CD", 13103, "plant capacity on outage by zone"),
}


@dataclass(frozen=True)
class Document:
    doc_id: str
    name: str           # the name it is kept under
    day: str            # the day ERCOT posted it, YYYYMMDD on its own clock
    posted: pd.Timestamp        # the moment, on the same clock


def _document(doc_id: str, stem: str) -> Document:
    found = re.search(r"\.(\d{8})\.(\d{9})\.", stem)
    if not found:
        raise ValueError(f"ERCOT document name {stem!r} has no posting time")
    return Document(doc_id, f"{stem}.csv", found.group(1), pd.to_datetime("".join(found.groups()), format="%Y%m%d%H%M%S%f"))


def documents(payload: dict) -> list[Document]:
    """The CSV files in a document list, oldest first. Each is also posted as XML, which is skipped."""
    out = []
    for item in payload["ListDocsByRptTypeRes"]["DocumentList"]:
        doc = item["Document"]
        if not doc["FriendlyName"].endswith("_csv"):
            continue
        out.append(_document(str(doc["DocID"]), re.sub(r"\.zip$", "", doc["ConstructedName"])))
    return sorted(out, key=lambda d: (d.posted, d.name))


def unpack(content: bytes) -> bytes:
    """The one CSV inside a posted zip."""
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        names = [n for n in z.namelist() if n.lower().endswith(".csv")]
        if len(names) != 1:
            raise ValueError(f"expected one CSV, found {z.namelist()}")
        return z.read(names[0])


def day_path(root: Path, report: str, day: str) -> Path:
    return Path(root) / report / f"{day}.zip"


def names_held(path: Path) -> set[str]:
    if not path.exists():
        return set()
    with zipfile.ZipFile(path) as z:
        return set(z.namelist())


def add_to_day(path: Path, new: dict[str, bytes]) -> None:
    """Write the day's zip again with the new files in it. The old one is swapped out only once the
    new one is whole, so a run that dies part-way loses nothing already saved."""
    held = {}
    if path.exists():
        with zipfile.ZipFile(path) as z:
            held = {n: z.read(n) for n in z.namelist()}
    held.update({n: c for n, c in new.items() if n not in held})
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_suffix(".tmp")
    with zipfile.ZipFile(scratch, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(held):
            z.writestr(name, held[name])
    os.replace(scratch, path)


_local = threading.local()


def _fetch(url: str) -> bytes:
    """`http.fetch_url` with the connection kept open, since a day is close to a thousand files."""
    if not hasattr(_local, "session"):
        _local.session = requests.Session()
        _local.session.headers["User-Agent"] = http.USER_AGENT
    try:
        r = _local.session.get(url, timeout=60)
        if r.status_code == 200:
            return r.content
    except requests.RequestException:
        pass
    return http.fetch_url(url)


class PublicPage:
    """The reports as ERCOT's public page lists and serves them today."""

    def __init__(self, fetch=_fetch):
        self.fetch = fetch

    def list(self, report: str) -> list[Document]:
        return documents(json.loads(self.fetch(ercot.LIST_URL.format(report=REPORTS[report].type_id))))

    def read(self, report: str, doc: Document) -> bytes:
        return unpack(self.fetch(ercot.download_url(doc.doc_id)))


class SavedFiles:
    """The same reports from the copies saved here. They reach back past what the page still has."""

    def __init__(self, root: Path | None = None):
        self.root = Path(root or ROOT)

    def list(self, report: str) -> list[Document]:
        names = [n for path in (self.root / report).glob("*.zip") for n in names_held(path)]
        return sorted((_document("", n.removesuffix(".csv")) for n in names), key=lambda d: (d.posted, d.name))

    def read(self, report: str, doc: Document) -> bytes:
        with zipfile.ZipFile(day_path(self.root, report, doc.day)) as z:
            return z.read(doc.name)


def collect(only: list[str] | None = None, root: Path | None = None, fetch=_fetch, workers: int = 4,
            log=print) -> dict[str, int]:
    """Save every listed file that is not held yet. Returns how many were saved per report.

    A file ERCOT lists but does not serve is named in the log and asked for again on the next run.
    """
    root, page = Path(root or ROOT), PublicPage(fetch)
    saved = {}
    for report in only or REPORTS:
        listed = page.list(report)
        by_day: dict[str, list[Document]] = {}
        for doc in listed:
            by_day.setdefault(doc.day, []).append(doc)
        saved[report], failed = 0, 0
        for day, docs in by_day.items():
            path = day_path(root, report, day)
            held = names_held(path)
            want = [d for d in docs if d.name not in held]
            if not want:
                continue

            def one(doc: Document) -> tuple[str, bytes | None]:
                try:
                    return doc.name, page.read(report, doc)
                except (RuntimeError, ValueError, zipfile.BadZipFile, requests.RequestException) as exc:
                    log(f"  {report} {doc.name}: {exc}")
                    return doc.name, None

            with ThreadPoolExecutor(max_workers=workers) as pool:
                got = {name: content for name, content in pool.map(one, want) if content is not None}
            if got:
                add_to_day(path, got)
            saved[report] += len(got)
            failed += len(want) - len(got)
        first, last = (listed[0].day, listed[-1].day) if listed else ("none", "none")
        log(f"{report}: {saved[report]} saved, {len(listed)} listed from {first} to {last}"
            + (f", {failed} not served" if failed else ""))
    return saved
