"""ERCOT's open files by year on what every location pays (docs/plan.md, section 10).

ERCOT's public page deletes the files of single dispatch runs within days, and older line costs need its
free account. These three series need no account and go back to 2014, one workbook a year with a sheet a month:

  system           one row per dispatch run: the price every location shares, and the emergency steps ERCOT had taken
  adders           one row per 15 minutes: what ERCOT added to the price at every location
  reserve_prices   one row per 15 minutes and product, since December 5, 2025

On that day ERCOT began to buy reserves and energy in the same run, and each series carried on in a new form.
"""
from __future__ import annotations

import io
import json
import time
import zipfile

import numpy as np
import pandas as pd

from . import ercot, http

TZ = ercot.TZ
SERIES = {"system": 13231, "adders": 13240, "reserve_prices": 25570}
OLD, NEW = range(2020, 2026), range(2025, 2027)             # the years of each form that the study reads
_NAMES = {"system": ("RTM_ORDC_REL_DPLY_PRC_ADDR_RSRV_{}", "HIST_RT_SCED_PRC_ADDR_{}"),
          "adders": ("RTM_ORDC_REL_DPLY_PRC_15MINT_{}", "HIST_RT15MPRICEADDER_{}"),
          "reserve_prices": (None, "HIST_15Min_RTM_MCPC_{}")}
TOGETHER = pd.Timestamp("2025-12-05")                       # the first day of reserves and energy in one run
CALLED = ("RTDNCLR", "RTDERS")                              # load resources and emergency response service, in megawatts
QUARTER = pd.Timedelta(minutes=15)
HOLE = pd.Timedelta(hours=2)                                # runs come every five minutes, and the longest real gap in these files is 63


def names(series: str) -> list[str]:
    """ERCOT's names for the files of a series, the older form first."""
    old, new = _NAMES[series]
    return [old.format(y) for y in OLD if old] + [new.format(y) for y in NEW]


def documents(payload: dict) -> dict[str, str]:
    """ERCOT's list for one report, as {file name: document id}. 2025 has a file of each form."""
    docs = (item["Document"] for item in payload["ListDocsByRptTypeRes"]["DocumentList"])
    return {d["FriendlyName"]: str(d["DocID"]) for d in docs}


def raw_path(series: str, name: str) -> str:
    return f"ercot/{series}/{name}.zip"


def ingest(cache, log=print, pause: float = 2.0) -> None:
    """Download the files not held yet. Each report's list is read only when one of its files is missing."""
    for series, report in SERIES.items():
        missing = [n for n in names(series) if not cache.has(raw_path(series, n))]
        log(f"ercot: {len(names(series))} files of {series.replace('_', ' ')} wanted, {len(missing)} to download")
        listed = documents(json.loads(http.fetch_url(ercot.LIST_URL.format(report=report)))) if missing else {}
        for name in missing:
            cache.get(ercot.download_url(listed[name]), raw_path(series, name))
            time.sleep(pause)


# ---------------------------------------------------------------------------------------------
# One workbook
# ---------------------------------------------------------------------------------------------

def _rows(content: bytes, need: str, also: tuple[str, ...]) -> pd.DataFrame:
    """Every month of a workbook as one table: the column that tells the report apart, and the others asked for that it
    has. The rows above the header are left out, and so is a sheet with no header, which is ERCOT's page about the report."""
    import openpyxl

    with zipfile.ZipFile(io.BytesIO(content)) as z:
        member = next(n for n in z.namelist() if n.lower().endswith(".xlsx"))
        book = openpyxl.load_workbook(io.BytesIO(z.read(member)), read_only=True)
    out, seen = [], []
    for sheet in book.worksheets:
        head, rows = None, []
        for row in sheet.iter_rows(values_only=True):
            filled = sum(v is not None for v in row)
            if head is None:
                if filled > 4:
                    head = [str(v).strip() for v in row]
                    seen += head
            elif filled > 4:
                rows.append(row)
        if head is not None and need in head:
            table = pd.DataFrame(rows, columns=head)
            out.append(table[[need] + [c for c in also if c in head]])
    book.close()
    if not out:
        raise ValueError(f"no sheet has a column called {need}: found {', '.join(dict.fromkeys(seen))[:120]}")
    return pd.concat([t for t in out if len(t)], ignore_index=True)


def _number(rows: pd.DataFrame, column: str) -> np.ndarray:
    return pd.to_numeric(rows[column], errors="coerce").to_numpy(dtype=np.float64)


def _utc(local: pd.Series, repeated: pd.Series) -> pd.DatetimeIndex:
    """Central stamps to UTC. ERCOT marks the second pass of the repeated fall-back hour."""
    first = (repeated.astype(str).str.strip() != "Y").to_numpy()
    return pd.DatetimeIndex(local).tz_localize(TZ, ambiguous=first, nonexistent="NaT").tz_convert("UTC").as_unit("ns")


def _quarters(rows: pd.DataFrame, day: str, hour: str, interval: str, repeated: str) -> pd.DatetimeIndex:
    """The start of each row's 15 minutes. Hours are numbered from 1 and end on their number."""
    minutes = (_number(rows, hour) - 1) * 60 + (_number(rows, interval) - 1) * 15
    return _utc(pd.to_datetime(rows[day]) + pd.to_timedelta(minutes, unit="m"), rows[repeated])


def _tidy(rows: pd.DataFrame, stamp: str) -> pd.DataFrame:
    return rows.dropna(subset=[stamp]).drop_duplicates(stamp, keep="last").sort_values(stamp).reset_index(drop=True)


def parse_system(content: bytes) -> pd.DataFrame:
    """Rows of (run_utc, energy, called_mw): the price every location shares in a dispatch run, and the megawatts of
    use that ERCOT had called on customers to cut. A run is stamped to the second, as in ERCOT's daily files."""
    raw = _rows(content, "System Lamda", ("SCED Timestamp", "Repeated Hour Flag", *CALLED))
    called = [_number(raw, c) for c in CALLED]
    out = pd.DataFrame({"run_utc": _utc(pd.to_datetime(raw["SCED Timestamp"]).dt.round("s"), raw["Repeated Hour Flag"]),
                        "energy": _number(raw, "System Lamda"), "called_mw": np.nan_to_num(np.sum(called, axis=0))})
    return _tidy(out, "run_utc")


def parse_adders(content: bytes) -> pd.DataFrame:
    """Rows of (ts_utc, reserve, reliability): the two amounts ERCOT added to every price in a 15-minute interval. The
    newer form has only the second, and `reserve` is zero there."""
    raw = _rows(content, "DeliveryInterval", ("DeliveryDate", "DeliveryHour", "RepeatedHourFlag", "RTRSVPOR", "RTRDP", "RTRDPA"))
    old = "RTRSVPOR" in raw.columns
    out = pd.DataFrame({"ts_utc": _quarters(raw, "DeliveryDate", "DeliveryHour", "DeliveryInterval", "RepeatedHourFlag"),
                        "reserve": _number(raw, "RTRSVPOR") if old else 0.0, "reliability": _number(raw, "RTRDP" if old else "RTRDPA")})
    return _tidy(out, "ts_utc")


def parse_reserve_prices(content: bytes) -> pd.DataFrame:
    """Rows of (ts_utc, price): the highest price of any reserve or regulation product in a 15-minute interval."""
    raw = _rows(content, "MCPC", ("Delivery Date", "Delivery Hour", "Delivery Interval", "Repeated Hour Flag"))
    rows = pd.DataFrame({"ts_utc": _quarters(raw, "Delivery Date", "Delivery Hour", "Delivery Interval", "Repeated Hour Flag"),
                         "price": _number(raw, "MCPC")})
    return rows.dropna(subset=["ts_utc"]).groupby("ts_utc", as_index=False)["price"].max()


PARSE = {"system": parse_system, "adders": parse_adders, "reserve_prices": parse_reserve_prices}


def quarter_hours(runs: pd.DataFrame) -> pd.DataFrame:
    """What each column of a table of dispatch runs comes to in every 15-minute interval, as ERCOT's protocols (6.6.1.2)
    settle a price: a run counts for as long as it was in force, which is until the next one. An interval that starts
    before the first run, or ends after the last one, is left out, and so is one that falls in a hole in the table."""
    runs = runs.sort_values("run_utc", kind="stable")
    begins = pd.DatetimeIndex(runs["run_utc"]).as_unit("ns")
    first, last = begins[0].ceil(QUARTER), begins[-1].floor(QUARTER)
    edges = begins.union(pd.date_range(first, last, freq=QUARTER))
    edges = edges[(edges >= first) & (edges <= last)]
    seconds = np.diff(edges.asi8) / 1e9
    run = np.searchsorted(begins.asi8, edges[:-1].asi8, side="right") - 1
    interval = edges[:-1].floor(QUARTER)
    whole = pd.Series(np.diff(begins.asi8)[run] <= HOLE.value).groupby(interval).all()
    out = {}
    for name in runs.columns.drop("run_utc"):
        value = runs[name].to_numpy(dtype=np.float64)[run]
        held = pd.DataFrame({"dollars": seconds * value, "seconds": np.where(np.isnan(value), 0.0, seconds)}).groupby(interval).sum()
        out[name] = held["dollars"] / held["seconds"].where(held["seconds"] > 0)
    return pd.DataFrame(out)[whole].rename_axis("ts_utc").reset_index()
