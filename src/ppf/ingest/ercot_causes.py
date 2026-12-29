"""ERCOT's public reports on why a price was what it was, cut down to what the study keeps
(docs/plan.md, section 10).

ERCOT posts every dispatch run as its own small files and deletes them within days (ercot_reports has
the list). What is kept of a finished operating day is three tables:

  runs    one row per dispatch run: the price every location shares, the price adder, the highest reserve
          price, and the price at each hub and load zone
  lines   one row per run and constraint with a cost
  hours   demand, wind, solar and plants out by hour, next to what was forecast the morning before

ERCOT's outage and forecast files run days ahead. Only hours of the finished day are ever kept.
"""
from __future__ import annotations

import io
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import numpy as np
import pandas as pd

from . import daily, ercot

TZ = ercot.TZ
RUN_REPORTS = ("lmp", "adders", "reserves", "limits")      # one file per dispatch run, or per hour of runs
READ = (*RUN_REPORTS, "wind", "solar", "load_forecast", "load", "outages")
FORECAST_BEFORE = 10            # the last forecast posted before this hour of the morning before is read
LIMITS_LATE = pd.Timedelta(minutes=30)      # line limits are posted at five past the hour for the hour before
MAX_MISSING = 5                 # more files than this not served, and the day is given up on until the next run
LINE_COLUMNS = ["run_utc", "name", "contingency", "from_station", "to_station", "from_kv", "to_kv", "cost"]
HOUR_COLUMNS = ["load", "load_forecast", "wind", "wind_could", "wind_forecast", "solar", "solar_could", "solar_forecast",
                "out", "out_renewable", "out_new"]


def frame(text: str) -> pd.DataFrame:
    raw = pd.read_csv(io.StringIO(text), skipinitialspace=True, keep_default_na=True)
    raw.columns = [c.strip() for c in raw.columns]
    return raw


# ---------------------------------------------------------------------------------------------
# One posting
# ---------------------------------------------------------------------------------------------

def _runs(raw: pd.DataFrame) -> pd.DatetimeIndex:
    """The moment of each row's dispatch run. ERCOT marks the second pass of a repeated hour."""
    stamp = raw["SCEDTimestamp"] if "SCEDTimestamp" in raw.columns else raw["SCEDTimeStamp"]
    local = pd.DatetimeIndex(pd.to_datetime(stamp, format="%m/%d/%Y %H:%M:%S"))
    first = (raw["RepeatedHourFlag"].astype(str).str.strip() != "Y").to_numpy()
    return local.tz_localize(TZ, ambiguous=first).tz_convert("UTC").as_unit("ns")


def hour_starts(days: pd.Series, endings: pd.Series, repeated: pd.Series | None) -> pd.DatetimeIndex:
    """Hour endings (1 to 24, or "01:00" to "24:00") to the UTC start of the hour. An hour that does not
    exist on the spring day comes out empty."""
    ending = endings.astype(str).str.split(":").str[0].astype(int)
    local = pd.DatetimeIndex(pd.to_datetime(days, format="%m/%d/%Y") + pd.to_timedelta(ending - 1, unit="h"))
    first = np.ones(len(local), dtype=bool) if repeated is None else (repeated.astype(str).str.strip() != "Y").to_numpy()
    return local.tz_localize(TZ, ambiguous=first, nonexistent="NaT").tz_convert("UTC").as_unit("ns")


def parse_prices(raw: pd.DataFrame) -> pd.DataFrame:
    """Rows of (run_utc, zone, price) at the hubs and load zones of the study."""
    raw = raw[raw["SettlementPoint"].isin(daily.LOCATIONS["ercot"])]
    return pd.DataFrame({"run_utc": _runs(raw), "zone": raw["SettlementPoint"].to_numpy(),
                         "price": raw["LMP"].to_numpy(dtype=np.float64)})


def parse_adders(raw: pd.DataFrame) -> pd.DataFrame:
    """Rows of (run_utc, energy, adder): the price every location shares, and what ERCOT adds to every
    price for power plants it kept on or demand it cut."""
    return pd.DataFrame({"run_utc": _runs(raw), "energy": raw["SystemLambda"].to_numpy(dtype=np.float64),
                         "adder": raw["RTRDPA"].to_numpy(dtype=np.float64)})


def parse_reserves(raw: pd.DataFrame) -> pd.DataFrame:
    """Rows of (run_utc, reserve): the highest price of any reserve or regulation product."""
    rows = pd.DataFrame({"run_utc": _runs(raw), "reserve": raw["CappedMCPC"].to_numpy(dtype=np.float64)})
    return rows.groupby("run_utc", as_index=False)["reserve"].max()


def parse_lines(raw: pd.DataFrame) -> pd.DataFrame:
    """One row per run and constraint with a cost, next to the most ERCOT lets that cost reach."""
    words = lambda c: raw[c].fillna("").astype(str).str.split().str.join(" ").to_numpy()       # noqa: E731
    out = pd.DataFrame({"run_utc": _runs(raw), "name": words("ConstraintName"), "contingency": words("ContingencyName"),
                        "from_station": words("FromStation"), "to_station": words("ToStation"),
                        "from_kv": raw["FromStationkV"].to_numpy(), "to_kv": raw["ToStationkV"].to_numpy(),
                        "cost": raw["ShadowPrice"].to_numpy(dtype=np.float64), "cap": raw["MaxShadowPrice"].to_numpy(dtype=np.float64)})
    out = out[out["cost"] != 0].drop_duplicates(["run_utc", "name", "contingency"], keep="last")
    return out.sort_values(["run_utc", "name", "contingency"], kind="stable").reset_index(drop=True)


def _hourly(raw: pd.DataFrame, day: str, ending: str, repeated: str | None, values: dict[str, np.ndarray]) -> pd.DataFrame:
    out = pd.DataFrame({"ts_utc": hour_starts(raw[day], raw[ending], raw[repeated] if repeated else None), **values})
    return out.dropna(subset=["ts_utc"]).drop_duplicates("ts_utc", keep="first").reset_index(drop=True)


def parse_load(raw: pd.DataFrame) -> pd.DataFrame:
    return _hourly(raw, "OperDay", "HourEnding", "DSTFlag", {"load": raw["TOTAL"].to_numpy(dtype=np.float64)})


def parse_load_forecast(raw: pd.DataFrame) -> pd.DataFrame:
    """The forecast of the model ERCOT marks as the one in use for each hour."""
    raw = raw[raw["InUseFlag"].astype(str).str.strip() == "Y"]
    return _hourly(raw, "DeliveryDate", "HourEnding", "DSTFlag", {"load_forecast": raw["SystemTotal"].to_numpy(dtype=np.float64)})


def parse_renewables(raw: pd.DataFrame, kind: str) -> pd.DataFrame:
    """Wind or solar by hour: what ran, what could have run, and ERCOT's forecast of it. Older files call what ran
    `ACTUAL_SYSTEM_WIDE` and have no column for what could have."""
    forecast = {"wind": "STWPF_SYSTEM_WIDE", "solar": "STPPF_SYSTEM_WIDE"}[kind]
    ran = "SYSTEM_WIDE_GEN" if "SYSTEM_WIDE_GEN" in raw else "ACTUAL_SYSTEM_WIDE"
    number = lambda c: pd.to_numeric(raw[c], errors="coerce").to_numpy(dtype=np.float64)        # noqa: E731
    could = number("SYSTEM_WIDE_HSL") if "SYSTEM_WIDE_HSL" in raw else np.full(len(raw), np.nan)
    return _hourly(raw, "DELIVERY_DATE", "HOUR_ENDING", "DSTFlag", {kind: number(ran), f"{kind}_could": could, f"{kind}_forecast": number(forecast)})


def parse_outages(raw: pd.DataFrame) -> pd.DataFrame:
    """Megawatts of plant capacity out by hour, over ERCOT's four zones, in the three groups it lists."""
    total = lambda stem: raw[[c for c in raw.columns if c.startswith(stem)]].sum(axis=1).to_numpy(dtype=np.float64)     # noqa: E731
    return _hourly(raw, "Date", "HourEnding", None, {"out": total("TotalResourceMW"), "out_renewable": total("TotalIRRMW"),
                                                     "out_new": total("TotalNewEquipResourceMW")})


# ---------------------------------------------------------------------------------------------
# One operating day
# ---------------------------------------------------------------------------------------------

def run_postings(day: date, docs: list, report: str) -> list:
    """The postings that hold a day's dispatch runs."""
    late = LIMITS_LATE if report == "limits" else pd.Timedelta(0)
    start = pd.Timestamp(day) + late
    return [d for d in docs if start <= d.posted < start + pd.Timedelta(days=1)]


def hourly_postings(day: date, listed: dict[str, list]) -> dict:
    """The one posting each hourly figure of a day is read from. None when the page no longer has it.

    A forecast is the last one posted before ten the morning before, when offers for the day close. What
    happened is read from the newest posting of the next day, and plants out from the day's own last one.
    """
    start = pd.Timestamp(day)
    newest = lambda report, first, end: next((d for d in reversed(listed[report]) if first <= d.posted < end), None)    # noqa: E731
    before, ten = start - pd.Timedelta(days=1), start - pd.Timedelta(hours=24 - FORECAST_BEFORE)
    after, end = start + pd.Timedelta(hours=24), start + pd.Timedelta(hours=48)
    return {"load": newest("load", after, end), "load_forecast": newest("load_forecast", before, ten),
            "wind": newest("wind", after + LIMITS_LATE, end), "wind_forecast": newest("wind", before, ten),
            "solar": newest("solar", after + LIMITS_LATE, end), "solar_forecast": newest("solar", before, ten),
            "outages": newest("outages", start, after)}


def _in_day(rows: pd.DataFrame, stamp: str, day: date) -> pd.DataFrame:
    first, end = daily.day_start("ercot", day), daily.day_start("ercot", (pd.Timestamp(day) + pd.Timedelta(days=1)).date())
    return rows[(rows[stamp] >= first) & (rows[stamp] < end)].reset_index(drop=True)


def _read_hours(day: date, source, listed: dict, partial: bool) -> pd.DataFrame:
    hours = pd.DataFrame({"ts_utc": pd.date_range(daily.day_start("ercot", day), periods=daily.expected_hours("ercot", day), freq="h").as_unit("ns")})
    parse = {"load": parse_load, "load_forecast": parse_load_forecast, "outages": parse_outages,
             "wind": lambda r: parse_renewables(r, "wind")[["ts_utc", "wind", "wind_could"]],
             "wind_forecast": lambda r: parse_renewables(r, "wind")[["ts_utc", "wind_forecast"]],
             "solar": lambda r: parse_renewables(r, "solar")[["ts_utc", "solar", "solar_could"]],
             "solar_forecast": lambda r: parse_renewables(r, "solar")[["ts_utc", "solar_forecast"]]}
    for name, doc in hourly_postings(day, listed).items():
        if doc is None:
            if not partial:
                raise daily.NotPosted(f"ERCOT's {name.replace('_', ' ')} for {day} is not on its page")
            continue
        report = name.removesuffix("_forecast") if name != "load_forecast" else name
        try:
            rows = parse[name](frame(source.read(report, doc).decode("utf-8-sig")))
        except RuntimeError:
            if not partial:
                raise
            continue
        hours = hours.merge(rows, on="ts_utc", how="left")
    return hours.reindex(columns=["ts_utc"] + HOUR_COLUMNS)


def read_day(day: date, source, partial: bool = False, workers: int = 8, listed: dict | None = None) -> dict[str, pd.DataFrame]:
    """A finished operating day as the three tables the study keeps. `source` is the public page or the
    files saved from it. Raises NotPosted when a file of the day cannot be had. With `partial`, a few may be missing."""
    listed = listed or {report: source.list(report) for report in READ}
    parse = {"lmp": parse_prices, "adders": parse_adders, "reserves": parse_reserves, "limits": parse_lines}
    tables, missing = {}, []

    def one(job):
        report, doc = job
        if len(missing) > MAX_MISSING:
            return None
        try:
            return parse[report](frame(source.read(report, doc).decode("utf-8-sig")))
        except RuntimeError as exc:
            missing.append(str(exc)[:80])
            return None

    for report in RUN_REPORTS:
        docs = run_postings(day, listed[report], report)
        if not docs and report != "reserves":
            raise daily.NotPosted(f"ERCOT's page has no {report} files for {day}")
        with ThreadPoolExecutor(max_workers=workers) as pool:
            got = [rows for rows in pool.map(one, [(report, d) for d in docs]) if rows is not None]
        tables[report] = _in_day(pd.concat(got, ignore_index=True), "run_utc", day) if got else None
    if len(missing) > (MAX_MISSING if partial else 0):
        raise daily.NotPosted(f"{len(missing)} or more of ERCOT's files for {day} were not served, such as {missing[0]}")
    if any(tables[r] is None or tables[r].empty for r in ("lmp", "adders")):
        raise daily.NotPosted(f"ERCOT's files for {day} hold no prices")
    prices = tables["lmp"].pivot_table(index="run_utc", columns="zone", values="price", aggfunc="last")
    runs = tables["adders"].drop_duplicates("run_utc", keep="last").set_index("run_utc").join(prices, how="inner")
    reserve = tables["reserves"]
    runs.insert(2, "reserve", np.nan if reserve is None else reserve.drop_duplicates("run_utc", keep="last").set_index("run_utc")["reserve"])
    runs = runs[["energy", "adder", "reserve"] + list(daily.LOCATIONS["ercot"])].round(2).sort_index().reset_index()
    lines = tables["limits"] if tables["limits"] is not None else pd.DataFrame(columns=LINE_COLUMNS)
    return {"runs": runs, "lines": lines[LINE_COLUMNS].assign(cost=lines["cost"].astype(float).round(2)),
            "hours": _read_hours(day, source, listed, partial)}
