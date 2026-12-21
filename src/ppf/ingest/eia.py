"""EIA Wholesale Electricity Market Portal bulk files: download, parse, write to the store.

Layout (docs/plan.md, section 2): three title lines, a header, then one row per interval. The
first column is the UTC time at the END of the interval. Each location has a price column named
"<location> LMP" and, where EIA carries them, "<location> (Congestion)", "(Energy)" and "(Loss)".
EIA stopped updating these files on 2025-06-24.
"""
from __future__ import annotations

import functools
import io
import re

import numpy as np
import pandas as pd

from . import http, sync

BASE = "https://www.eia.gov/electricity/wholesalemarkets/csv"

_STAMP = "UTC Timestamp (Interval Ending)"
_COLUMN = re.compile(r"^(?P<loc>.+?) (?:(?P<price>LMP)|\((?P<part>Congestion|Energy|Loss)\))$")
_PART = {"Congestion": "congestion", "Energy": "energy", "Loss": "losses"}
_LOAD = re.compile(r"^(?P<area>.+?) Actual Load \(MW\)$")


def file_name(market: str, kind: str, year: int, quarter: int | None = None) -> str:
    period = f"{year}Q{quarter}" if quarter else f"{year}"
    return f"{market}_{kind}_{period}.csv"


def url(name: str) -> str:
    return f"{BASE}/{name}"


def interval_minutes(title: str) -> int:
    """Read the interval length from the file's first line."""
    found = re.search(r"(\d+)-Minute", title)
    if found:
        return int(found.group(1))
    if "Hourly" in title:
        return 60
    raise ValueError(f"cannot tell the interval length from {title!r}")


def _read(text: str) -> tuple[str, pd.DataFrame]:
    text = text.lstrip("\ufeff")
    title = text.split("\n", 1)[0]
    raw = pd.read_csv(io.StringIO(text), skiprows=3)
    if _STAMP not in raw.columns:
        raise ValueError(f"not an EIA wholesale market file: no {_STAMP!r} column")
    return title, raw


def parse_prices(text: str) -> pd.DataFrame:
    """One price file to tidy rows: ts_utc (interval start), zone, lbmp, energy, congestion,
    losses, interval_min. Parts a file does not carry are NaN. Rows with no price are dropped."""
    title, raw = _read(text)
    minutes = interval_minutes(title)
    start = pd.to_datetime(raw[_STAMP], utc=True) - pd.Timedelta(minutes=minutes)
    columns: dict[str, dict[str, str]] = {}
    for col in raw.columns[5:]:
        found = _COLUMN.match(col)
        if not found:
            raise ValueError(f"unexpected column {col!r}")
        field = "lbmp" if found.group("price") else _PART[found.group("part")]
        columns.setdefault(found.group("loc"), {})[field] = col
    if not columns:
        raise ValueError("no price columns found")
    frames = []
    for loc, fields in columns.items():
        frame = pd.DataFrame({"ts_utc": start, "zone": loc})
        for field in ("lbmp", "energy", "congestion", "losses"):
            source = fields.get(field)
            frame[field] = (pd.to_numeric(raw[source], errors="coerce").to_numpy(dtype=np.float64)
                            if source else np.nan)
        frames.append(frame)
    out = pd.concat(frames, ignore_index=True)
    out["interval_min"] = np.int64(minutes)
    out = out[out["lbmp"].notna()].reset_index(drop=True)
    out["ts_utc"] = out["ts_utc"].astype("datetime64[ns, UTC]")
    return out


def parse_load(text: str) -> pd.DataFrame:
    """Hourly actual load by area to tidy rows: ts_utc (hour start), zone, load_mw.
    The area called "TOTAL" in ERCOT's file is kept under that name."""
    title, raw = _read(text)
    minutes = interval_minutes(title)
    start = pd.to_datetime(raw[_STAMP], utc=True) - pd.Timedelta(minutes=minutes)
    frames = []
    for col in raw.columns[5:]:
        found = _LOAD.match(col)
        if not found:
            continue
        frames.append(pd.DataFrame({
            "ts_utc": start, "zone": found.group("area"),
            "load_mw": pd.to_numeric(raw[col], errors="coerce").to_numpy(dtype=np.float64),
        }))
    if not frames:
        raise ValueError("no actual load columns found")
    out = pd.concat(frames, ignore_index=True)
    out = out[out["load_mw"].notna()].reset_index(drop=True)
    out["ts_utc"] = out["ts_utc"].astype("datetime64[ns, UTC]")
    return out


# ---------------------------------------------------------------------------------------------
# Which files this project reads
# ---------------------------------------------------------------------------------------------

# market -> file kinds. "A" files hold a calendar year, "Q" files a quarter.
PRICE_FILES = {
    "pjm": [("lmp_da_hr_hubs", "A"), ("lmp_da_hr_zones", "A"), ("lmp_rt_hr_hubs", "A"), ("lmp_rt_hr_zones", "A")],
    "miso": [("lmp_da_hr_hubs", "A"), ("lmp_rt_hr_hubs", "A")],
    "spp": [("lmp_da_hr_hubs", "A"), ("lmp_rt_5min_hubs", "Q")],
    "caiso": [("lmp_da_hr_zones", "A"), ("lmp_rt_5min_zones", "Q")],
    "isone": [("lmp_da_hr_hubs", "A"), ("lmp_da_hr_zones", "A"), ("lmp_rt_hr_hubs", "A"), ("lmp_rt_hr_zones", "A")],
    # second copies, used only to check this project's own NYISO and ERCOT data
    "nyiso": [("lmp_da_hr_zones", "A"), ("lmp_rt_hr_zones", "A")],
    "ercot": [("lmp_da_hr_hubs", "A"), ("lmp_rt_15min_hubs", "Q")],
}
# single files for the case studies: (market, kind, year, quarter)
CASE_FILES = [
    ("pjm", "lmp_rt_5min_hubs", 2022, 4), ("pjm", "lmp_rt_5min_zones", 2022, 4),
    ("pjm", "load_act_hr", 2022, None), ("ercot", "load_act_hr", 2021, None),
]
FIRST_QUARTER = (2020, 4)   # December 2020 is the warm-up month
LAST_QUARTER = (2025, 2)    # EIA stopped updating the files on 2025-06-24

_fetch = functools.partial(http.fetch_url, user_agent=None)


def dataset_name(kind: str) -> str:
    return "eia_" + kind.replace("lmp_", "")


def _source(market: str, kind: str, year: int, quarter: int | None) -> sync.Source:
    name = file_name(market, kind, year, quarter)
    key = (dataset_name(kind), year, 3 * quarter - 2 if quarter else 1)
    reader = parse_load if kind.startswith("load") else parse_prices

    def parse(content: bytes) -> sync.Parts:
        return {key: reader(content.decode("utf-8-sig"))}

    return sync.Source(url=url(name), raw=f"eia/{name}", market=market, parse=parse, fetch=_fetch)


def sources(first_year: int, last_year: int) -> list[sync.Source]:
    out = []
    for market, kinds in PRICE_FILES.items():
        for kind, period in kinds:
            for year in range(first_year, last_year + 1):
                if period == "A":
                    out.append(_source(market, kind, year, None))
                    continue
                for quarter in (1, 2, 3, 4):
                    if FIRST_QUARTER <= (year, quarter) <= LAST_QUARTER:
                        out.append(_source(market, kind, year, quarter))
    out += [_source(*case) for case in CASE_FILES if first_year <= case[2] <= last_year]
    return out
