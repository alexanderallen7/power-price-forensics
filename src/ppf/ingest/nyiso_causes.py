"""NYISO's public files on why a price was what it was (docs/plan.md, section 10).

  lines           P-33   each line at its limit in a dispatch run, and what the limit cost
  line_outages    P-54B  every line and transformer out of service, listed every five minutes
  events_log      P-35   the system state and what operators did, to the second
  messages        P-25   notices operators sent out, as free text
  reserve_prices  P-6B   real-time prices of reserves and regulation by zone
  flows           P-32   scheduled and actual flow on each interface, and its limit

Each comes as one CSV a day inside a monthly zip, on the same site and under the same terms as the
prices. The cost files carry EDT or EST. The rest do not, so an hour that repeats when the clocks go
back is told apart by its order in the file.
"""
from __future__ import annotations

import csv
import io
import re
import zipfile
from datetime import date

import numpy as np
import pandas as pd

from .. import clean, config
from . import nyiso

DATASETS = {
    # name: (directory, file suffix inside the monthly zip name, folder under data/raw/nyiso)
    "lines": ("LimitingConstraints", "LimitingConstraints_csv.zip", "constraints"),
    "line_outages": ("realtimelineoutages", "RTLineOutages_csv.zip", "line_outages"),
    "events_log": ("RealTimeEvents", "RealTimeEvents_csv.zip", "events_log"),
    "messages": ("OperMessages", "OperMessages_csv.zip", "messages"),
    "reserve_prices": ("rtasp", "rtasp_csv.zip", "reserve_prices"),
    "flows": ("ExternalLimitsFlows", "ExternalLimitsFlows_csv.zip", "flows"),
    "prices": ("realtime", "realtime_zone_csv.zip", "rt5m_more"),
}
RESERVES = ["10 Min Spinning Reserve ($/MWHr)", "10 Min Non-Synchronous Reserve ($/MWHr)",
            "30 Min Operating Reserve ($/MWHr)", "NYCA Regulation Capacity ($/MWHr)"]
# NYISO lists the Quebec tie twice: once as "HQ - NY" and once as "HQ_IMPORT_EXPORT". Only the first counts.
NOT_A_TIE = {"SCH - HQ_IMPORT_EXPORT"}
# A voltage in use around New York, standing on its own between underscores. "STA_255" is a station near
# Rochester, "345KV_CAP" a capacitor, and "LIMIT_800" a limit on trading with a neighbor in megawatts.
_VOLTAGE = re.compile(r"_(69|115|120|138|161|220|230|315|345|500|735|765)[A-Z]?(?=_|$)")


def month_url(dataset: str, year: int, month: int) -> str:
    directory, suffix, _ = DATASETS[dataset]
    return f"{nyiso.BASE}/{directory}/{year:04d}{month:02d}01{suffix}"


def raw_path(dataset: str, year: int, month: int, through: date | None = None) -> str:
    """A month still under way is kept under the last day it holds, so it is never taken for the whole month."""
    partial = "" if through is None else f"_through{through:%d}"
    return f"nyiso/{DATASETS[dataset][2]}/{year:04d}{month:02d}{partial}.zip"


def days_in_zip(content: bytes) -> list[tuple[date, str]]:
    """Each day's file in a monthly zip as text, in date order."""
    out = []
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        for name in sorted(z.namelist()):
            if name.lower().endswith(".csv"):
                out.append((pd.to_datetime(name.rsplit("/", 1)[-1][:8], format="%Y%m%d").date(),
                            z.read(name).decode("utf-8-sig", errors="replace")))
    return out


def _frame(text: str) -> pd.DataFrame:
    out = pd.read_csv(io.StringIO(text), skipinitialspace=True)
    out.columns = [c.strip() for c in out.columns]
    return out


def _zoned(stamps: pd.Series, zones: pd.Series) -> pd.DatetimeIndex:
    """Stamps that say EDT or EST, to UTC."""
    ahead = zones.str.strip().map({"EDT": 4, "EST": 5})
    if ahead.isna().any():
        raise ValueError(f"unknown time zone {sorted(set(zones[ahead.isna()]))}")
    return pd.DatetimeIndex(clean.read_stamps(stamps) + pd.to_timedelta(ahead, unit="h")).tz_localize("UTC")


def parse_lines(text: str) -> pd.DataFrame:
    """Rows of (run_utc, line, ptid, contingency, cost). `cost` keeps NYISO's sign."""
    raw = _frame(text)
    if raw.empty:
        return pd.DataFrame({"run_utc": pd.Series(dtype="datetime64[ns, UTC]"), "line": pd.Series(dtype=object),
                             "ptid": pd.Series(dtype="int64"), "contingency": pd.Series(dtype=object),
                             "cost": pd.Series(dtype=float)})
    return pd.DataFrame({
        "run_utc": _zoned(raw["Time Stamp"], raw["Time Zone"]),
        "line": raw["Limiting Facility"].astype(str).str.split().str.join(" ").to_numpy(),
        "ptid": raw["Facility PTID"].to_numpy(dtype=np.int64),
        "contingency": raw["Contingency"].astype(str).str.split().str.join(" ").to_numpy(),
        "cost": raw["Constraint Cost($)"].to_numpy(dtype=np.float64),
    }).assign(run_utc=lambda d: d["run_utc"].astype("datetime64[ns, UTC]"))


def voltage(name: str) -> int | None:
    """The kilovolts of a line or transformer, from a name such as ASTORIAW-ASTORIAG_138_24124M. None for
    equipment that carries no power through, and for limits on trading."""
    if name.startswith("SCH-"):
        return None
    _, dash, rest = name.partition("-")         # a line's voltage comes after its second station
    found = [int(v) for v in _VOLTAGE.findall(rest) or _VOLTAGE.findall(name)]
    return (found[0] if dash else max(found)) if found else None


def parse_line_outages(text: str) -> pd.DataFrame:
    """Each outage once: (out_utc, ptid, equipment, kv). The file repeats every open outage in 288
    listings a day, and only the moment each one began is kept."""
    raw = _frame(text)[["PTID", "Equipment Name", "Outage Date/Time"]].dropna().drop_duplicates()
    began = clean.read_stamps(raw["Outage Date/Time"])
    raw, began = raw[began.notna()], began[began.notna()]
    # A stamp inside the repeated hour of the fall clock change is read as the first pass.
    utc = began.dt.tz_localize(config.NYISO_TZ, ambiguous=True, nonexistent="shift_forward").dt.tz_convert("UTC")
    names = raw["Equipment Name"].astype(str).str.strip()
    out = pd.DataFrame({"out_utc": utc.to_numpy(), "ptid": raw["PTID"].to_numpy(dtype=np.int64),
                        "equipment": names.to_numpy(), "kv": [voltage(n) or 0 for n in names]})
    out["out_utc"] = pd.to_datetime(out["out_utc"], utc=True).astype("datetime64[ns, UTC]")
    return out.reset_index(drop=True)


def parse_events_log(text: str) -> pd.DataFrame:
    """Rows of (ts_utc, message) from the operators' event log."""
    rows = [r for r in csv.reader(io.StringIO(text))][1:]
    rows = [(r[0].strip(), ",".join(r[1:]).strip()) for r in rows if len(r) > 1 and r[0].strip()]
    return _log_frame([r[0] for r in rows], [r[1] for r in rows], clean.read_stamps)


def parse_messages(text: str) -> pd.DataFrame:
    """Rows of (ts_utc, message) from the operators' notices. The file wraps some notices in doubled
    quotes and lets them run over several lines, which no CSV reader takes."""
    starts = list(re.finditer(r'^"(\d{2}-[A-Z][a-z]{2}-\d{4} \d{2}:\d{2})",', text, flags=re.M))
    ends = [m.start() for m in starts[1:]] + [len(text)]
    rows = [(m.group(1), " ".join(text[m.end():end].replace('"', " ").split())) for m, end in zip(starts, ends)]
    return _log_frame([r[0] for r in rows], [r[1] for r in rows], lambda w: pd.to_datetime(w, format="%d-%b-%Y %H:%M"))


def _log_frame(when: list[str], messages: list[str], read) -> pd.DataFrame:
    if not when:
        return pd.DataFrame({"ts_utc": pd.Series(dtype="datetime64[ns, UTC]"), "message": pd.Series(dtype=object)})
    utc = read(pd.Series(when)).dt.tz_localize(config.NYISO_TZ, ambiguous=True, nonexistent="shift_forward").dt.tz_convert("UTC")
    return pd.DataFrame({"ts_utc": utc.astype("datetime64[ns, UTC]"), "message": messages})


def parse_reserve_prices(text: str) -> pd.DataFrame:
    """Rows of (run_utc, price): the highest price of any reserve or regulation product in any zone."""
    raw = _frame(text)
    raw = raw[raw["Name"].isin(config.NYISO_ZONES)]
    high = raw[RESERVES].max(axis=1).to_numpy(dtype=np.float64)
    out = pd.DataFrame({"run_utc": _zoned(raw["Time Stamp"], raw["Time Zone"]), "price": high})
    out["run_utc"] = out["run_utc"].astype("datetime64[ns, UTC]")
    return out.groupby("run_utc", as_index=False)["price"].max()


def parse_flows(text: str) -> pd.DataFrame:
    """Rows of (ts_utc, imports): megawatts scheduled into New York over every outside tie."""
    raw = _frame(text)
    raw = raw[raw["Interface Name"].str.startswith("SCH - ") & ~raw["Interface Name"].isin(NOT_A_TIE)]
    naive = clean.read_stamps(raw["Timestamp"])
    utc = clean.localize(naive, raw["Interface Name"], config.NYISO_TZ)
    out = pd.DataFrame({"ts_utc": pd.to_datetime(utc.to_numpy(), utc=True),
                        "imports": raw["Flow (MWH)"].to_numpy(dtype=np.float64)})
    out["ts_utc"] = out["ts_utc"].astype("datetime64[ns, UTC]")
    return out.groupby("ts_utc", as_index=False)["imports"].sum()


def parse_prices(text: str) -> pd.DataFrame:
    """The 5-minute zonal prices with their parts, as the study's own store holds them."""
    rows = nyiso.parse_prices(_frame(text), "rt5m")
    return rows[rows["zone"].isin(config.NYISO_ZONES)].reset_index(drop=True)


PARSERS = {"lines": parse_lines, "line_outages": parse_line_outages, "events_log": parse_events_log,
           "messages": parse_messages, "reserve_prices": parse_reserve_prices, "flows": parse_flows,
           "prices": parse_prices}


def parse_month(dataset: str, content: bytes) -> pd.DataFrame:
    parts = [PARSERS[dataset](text) for _, text in days_in_zip(content) if text.strip()]
    out = pd.concat([p for p in parts if len(p)] or parts[:1], ignore_index=True)
    if dataset == "line_outages":
        out = out.drop_duplicates(["ptid", "equipment", "out_utc"]).reset_index(drop=True)
    return out
