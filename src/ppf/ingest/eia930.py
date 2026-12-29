"""Form EIA-930 six-month balance files: hourly demand and the day-ahead demand forecast that
each balancing authority reports to EIA (docs/plan.md, section 9).

One file holds half a year for every authority in the country. Only the seven authorities that
run this study's markets are kept. Each row is stamped with the start of its hour in UTC. The
files hold revised values and carry no publication time, so when a value counts as public is a
rule of the feature code, built on EIA's reporting deadlines.
"""
from __future__ import annotations

import functools
import io

import numpy as np
import pandas as pd

from . import http, sync

BASE = "https://www.eia.gov/electricity/gridmonitor/sixMonthFiles"
AUTHORITY = {"nyiso": "NYIS", "ercot": "ERCO", "pjm": "PJM", "miso": "MISO", "spp": "SWPP", "caiso": "CISO",
             "isone": "ISNE"}
HALVES = {1: "Jan_Jun", 2: "Jul_Dec"}
COLUMNS = ["ba", "ts_utc", "demand_mw", "forecast_mw"]
MOST_MW = 250_000       # no U.S. balancing authority has served this much; the files hold a few values in the billions
_NEEDS = {"Balancing Authority": "ba", "UTC Time at End of Hour": "end", "Demand (MW)": "demand_mw",
          "Demand Forecast (MW)": "forecast_mw"}

_fetch = functools.partial(http.fetch_url, user_agent=None)     # EIA's server turns away unknown client names


def file_name(year: int, half: int) -> str:
    return f"EIA930_BALANCE_{year}_{HALVES[half]}.csv"


def url(year: int, half: int) -> str:
    return f"{BASE}/{file_name(year, half)}"


def _number(col: pd.Series) -> pd.Series:
    """A column of megawatts. The files write thousands with commas. Blank, zero and negative
    values are treated as missing, and so is anything above `MOST_MW`."""
    values = pd.to_numeric(col.astype(str).str.replace(",", "", regex=False), errors="coerce")
    return values.where((values > 0) & (values <= MOST_MW))


def parse(text: str) -> pd.DataFrame:
    """One file to rows of (ba, ts_utc, demand_mw, forecast_mw) for the seven authorities. An hour
    listed twice keeps its last row."""
    head = pd.read_csv(io.StringIO(text), nrows=0)
    if any(name not in head.columns for name in _NEEDS):
        raise ValueError("not an EIA-930 balance file: " + ", ".join(head.columns[:6]))
    raw = pd.read_csv(io.StringIO(text), usecols=list(_NEEDS), dtype=str).rename(columns=_NEEDS)
    raw = raw[raw["ba"].isin(set(AUTHORITY.values()))]
    end = pd.to_datetime(raw["end"], format="%m/%d/%Y %I:%M:%S %p", utc=True)
    out = pd.DataFrame({"ba": raw["ba"].to_numpy(),
                        "ts_utc": (end - pd.Timedelta(hours=1)).to_numpy(),
                        "demand_mw": _number(raw["demand_mw"]).to_numpy(dtype=np.float64),
                        "forecast_mw": _number(raw["forecast_mw"]).to_numpy(dtype=np.float64)})
    out["ts_utc"] = pd.to_datetime(out["ts_utc"], utc=True).astype("datetime64[ns, UTC]")
    out = out.drop_duplicates(["ba", "ts_utc"], keep="last")
    return out.sort_values(["ba", "ts_utc"], kind="stable").reset_index(drop=True)[COLUMNS]


def parse_imports(text: str, authority: str) -> pd.Series:
    """Power into one authority less power out of it, in megawatts, by the start of the hour. The files count power
    out as positive. Zero is kept, because a day with no trade over a small tie is a real one."""
    names = ["Balancing Authority", "UTC Time at End of Hour", "Total Interchange (MW)"]
    raw = pd.read_csv(io.StringIO(text), usecols=names, dtype=str)
    raw = raw[raw[names[0]] == authority]
    end = pd.to_datetime(raw[names[1]], format="%m/%d/%Y %I:%M:%S %p", utc=True)
    out = pd.to_numeric(raw[names[2]].str.replace(",", "", regex=False), errors="coerce")
    rows = pd.DataFrame({"ts_utc": (end - pd.Timedelta(hours=1)).astype("datetime64[ns, UTC]"), "imports": 0.0 - out.astype(np.float64)})
    return rows.dropna().drop_duplicates("ts_utc", keep="last").set_index("ts_utc")["imports"].sort_index()


def _source(year: int, half: int) -> sync.Source:
    def read(content: bytes) -> sync.Parts:
        return {("eia930", year, 1 if half == 1 else 7): parse(content.decode("utf-8-sig"))}

    return sync.Source(url=url(year, half), raw=f"eia930/{file_name(year, half)}", market="us", parse=read,
                       fetch=_fetch)


def sources(first_year: int, last_year: int, first_half: int = 1, last_half: int = 2) -> list[sync.Source]:
    """Every half-year file from the first one named to the last."""
    out = []
    for year in range(first_year, last_year + 1):
        for half in (1, 2):
            if (first_year, first_half) <= (year, half) <= (last_year, last_half):
                out.append(_source(year, half))
    return out
