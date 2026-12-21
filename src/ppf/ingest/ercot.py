"""ERCOT yearly settlement point price files (report types 13060 and 13061).

One spreadsheet per year with a sheet per month. Day-ahead rows are hourly, real-time rows are
15-minute. Settlement point prices include the real-time scarcity adders and have no congestion
or loss parts. Stamps are Central prevailing time with a flag on the repeated fall-back hour.
"""
from __future__ import annotations

import io
import re
import zipfile
from typing import Iterable

import numpy as np
import pandas as pd

from .. import clean
from . import http, sync

TZ = "America/Chicago"
LIST_URL = "https://www.ercot.com/misapp/servlets/IceDocListJsonWS?reportTypeId={report}"
REPORTS = {"da": 13060, "rt15": 13061}
MINUTES = {"da": 60, "rt15": 15}
_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

# settlement point -> kind. The two averages are published next to the hubs and are kept in the
# store for checks, but they are not locations in the comparison.
POINTS = {
    "HB_HOUSTON": "hub", "HB_NORTH": "hub", "HB_SOUTH": "hub", "HB_WEST": "hub", "HB_PAN": "hub",
    "LZ_AEN": "zone", "LZ_CPS": "zone", "LZ_HOUSTON": "zone", "LZ_LCRA": "zone",
    "LZ_NORTH": "zone", "LZ_RAYBN": "zone", "LZ_SOUTH": "zone", "LZ_WEST": "zone",
    "HB_BUSAVG": "average", "HB_HUBAVG": "average",
}


def documents(payload: dict) -> dict[int, str]:
    """ERCOT's document list for one report type, as {year: document id}."""
    out = {}
    for item in payload["ListDocsByRptTypeRes"]["DocumentList"]:
        doc = item["Document"]
        found = re.search(r"_(\d{4})$", doc["FriendlyName"])
        if found:
            out[int(found.group(1))] = str(doc["DocID"])
    return out


def download_url(doc_id: str) -> str:
    return f"https://www.ercot.com/misdownload/servlets/mirDownload?doclookupId={doc_id}"


def _sheet_frame(ws) -> pd.DataFrame:
    rows = ws.iter_rows(values_only=True)
    header = [str(h).strip() for h in next(rows)]
    return pd.DataFrame(list(rows), columns=header)


def parse_sheet(raw: pd.DataFrame, kind: str) -> pd.DataFrame:
    """One month sheet to tidy rows: ts_utc (interval start), zone, lbmp, parts (all NaN),
    interval_min."""
    minutes = MINUTES[kind]
    # a price row has a date written as text and a price. Anything else is a stray footer row.
    raw = raw[raw["Delivery Date"].map(lambda v: isinstance(v, str)) & raw["Settlement Point Price"].notna()]
    if kind == "da":
        hour = raw["Hour Ending"].astype(str).str.slice(0, 2).astype(int)
        offset = pd.to_timedelta(hour - 1, unit="h")
        point = raw["Settlement Point"]
    else:
        raw = raw[raw["Settlement Point Type"] != "LZEW"]
        hour = raw["Delivery Hour"].astype(int)
        offset = (pd.to_timedelta(hour - 1, unit="h")
                  + pd.to_timedelta((raw["Delivery Interval"].astype(int) - 1) * minutes, unit="m"))
        point = raw["Settlement Point Name"]
    naive = pd.to_datetime(raw["Delivery Date"], format="%m/%d/%Y") + offset
    utc = clean.localize(naive, point, TZ, is_dst=raw["Repeated Hour Flag"] != "Y")
    out = pd.DataFrame({
        "ts_utc": pd.to_datetime(utc.to_numpy(), utc=True),
        "zone": point.to_numpy(),
        "lbmp": raw["Settlement Point Price"].to_numpy(dtype=np.float64),
        "energy": np.nan, "congestion": np.nan, "losses": np.nan,
        "interval_min": np.int64(minutes),
    })
    out["ts_utc"] = out["ts_utc"].astype("datetime64[ns, UTC]")
    return out


def parse_year(content: bytes, kind: str, months: Iterable[int] | None = None) -> dict[int, pd.DataFrame]:
    """A yearly zip to {month number: tidy frame}, reading only `months` when given."""
    import openpyxl

    wanted = set(months) if months is not None else None
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        member = next(n for n in z.namelist() if n.lower().endswith(".xlsx"))
        book = openpyxl.load_workbook(io.BytesIO(z.read(member)), read_only=True)
    out = {}
    for name in book.sheetnames:
        month = _MONTHS.index(name[:3].title()) + 1
        if wanted is not None and month not in wanted:
            continue
        out[month] = parse_sheet(_sheet_frame(book[name]), kind)
    book.close()
    return out


def fetch_listing(kind: str) -> dict[int, str]:
    import json
    return documents(json.loads(http.fetch_url(LIST_URL.format(report=REPORTS[kind]))))


def sources(first_year: int, last_year: int, warmup_year: int | None = None,
            listing=fetch_listing) -> list[sync.Source]:
    """One source per kind and year. Only December is read from the warm-up year. ERCOT's
    document list is asked for only when a file has to be downloaded."""
    found: dict[str, dict[int, str]] = {}

    def lookup(kind: str, year: int):
        def address() -> str:
            if kind not in found:
                found[kind] = listing(kind)
            return download_url(found[kind][year])
        return address

    def parser(kind: str, year: int):
        months = [12] if year == warmup_year else None

        def parse(content: bytes) -> sync.Parts:
            return {(kind, year, month): df for month, df in parse_year(content, kind, months).items()}
        return parse

    return [sync.Source(url=lookup(kind, year), raw=f"ercot/{kind}/{year}.zip", market="ercot",
                        parse=parser(kind, year))
            for kind in REPORTS for year in range(first_year, last_year + 1)]
