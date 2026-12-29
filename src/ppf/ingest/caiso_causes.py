"""California ISO's public files on why a price was what it was (docs/plan.md, section 10).

OASIS, its public data service, answers for up to a month at a time:

  nomograms         PRC_RTM_NOMOGRAM   lines, and groups of lines, at their limit in a 5-minute run, and the cost
  flowgates         PRC_RTM_FLOWGATE   the same for ties to neighbors, paths and some transformers
  prices            PRC_INTVL_LMP      5-minute hub prices with their parts
  reserves          AS_OP_RSRV         operating reserves held, in percent of demand
  demand            SLD_FCST           hourly demand, and the forecast made the day before
  renewables        SLD_REN_FCST       the same for wind and solar

Plants on outage come from the ISO's main site, as one workbook a day that begins on June 18, 2021. The
service keeps line costs, demand and reserves for the whole study, and prices and wind and solar for a
little over three years.

`caiso_notices.csv` lists the ISO's emergency notices, read from its own history of them: what was called,
where, from when to when on Pacific clocks, and the page. Notices that only put off maintenance are left out.

`caiso_root_causes.csv` holds what the ISO's market performance reports say about the days of the biggest events. Every
week or two they list the hours with an extreme real-time price and the cause. Hours are the ones that end at that
number on Pacific clocks. A row without hours means the report lists no cause for that day.
"""
from __future__ import annotations

import io
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from . import daily, http

TZ = "America/Los_Angeles"
OASIS = "https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&queryname={query}&version={version}&startdatetime={start}&enddatetime={end}"
SERIES = {
    # name: (report, version, what else the request says)
    "nomograms": ("PRC_RTM_NOMOGRAM", 1, "&market_run_id=RTM"),
    "flowgates": ("PRC_RTM_FLOWGATE", 1, "&market_run_id=RTM"),
    "prices": ("PRC_INTVL_LMP", 3, "&market_run_id=RTM&node=" + ",".join(daily.CAISO_HUBS)),
    "reserves": ("AS_OP_RSRV", 1, ""),
    "demand": ("SLD_FCST", 1, "&market_run_id=ACTUAL"),
    "demand_ahead": ("SLD_FCST", 1, "&market_run_id=DAM"),
    "renewables": ("SLD_REN_FCST", 1, "&market_run_id=ACTUAL"),
    "renewables_ahead": ("SLD_REN_FCST", 1, "&market_run_id=DAM"),
}
LINES = ("nomograms", "flowgates")
KEPT_FROM = {"prices": (2023, 9), "renewables": (2023, 9), "renewables_ahead": (2023, 9)}     # the first month OASIS answered for in December 2026
PLANTS_FROM = date(2021, 6, 18)
PLANTS = "https://www.caiso.com/documents/curtailed-non-operational-generator-prior-trade-date-report-{day}.xlsx"
PLANTS_NAMES = ("%Y%m%d", "%b-%d-%Y", "%Y-%m-%d")       # how the day is written in the name. The last two only in 2024
NOTICES = "https://www.caiso.com/documents/grid-emergencies-history-report-1998-to-present.pdf"
NOTICES_THROUGH = date(2026, 10, 9)     # the revision that was read
AREAS = {"iso": ("NP-15", "ZP-26", "SP-15"), "north": ("NP-15", "ZP-26"), "south": ("SP-15",)}     # Path 26 divides north from south
WHOLE_ISO = "CA ISO-TAC"            # the demand rows for everything California ISO runs
HUBS = ("NP15", "ZP26", "SP15")     # how the wind and solar report writes the three hubs. It lists a neighbor too since 2026
PAIRS = 5                           # wind and solar at the three hubs, less wind at ZP-26: a row since February 2024 that has never reached 100 MW
DIRECTION = {"I": "import", "E": "export"}
TIE_ENDINGS = ("_ITC", "_ISL")      # limits on how much may be scheduled over a tie to a neighbor
OUTAGE_LIMIT = "OMS"                # begins the name of a limit set for an outage, after the ISO's outage system
PARTS = {"LMP": "price", "MCE": "energy", "MCL": "losses", "MCC": "congestion", "MGHG": "greenhouse"}
FIVE, HOUR = pd.Timedelta(minutes=5), pd.Timedelta(hours=1)


# ---------------------------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------------------------

def month_url(series: str, first: date, last: date) -> str:
    """A run of operating days, midnight to midnight Pacific. OASIS turns away more than 31."""
    query, version, more = SERIES[series]
    start, end = daily.day_start("caiso", first), daily.day_start("caiso", last + timedelta(days=1))
    return OASIS.format(query=query, version=version, start=f"{start:%Y%m%dT%H:%M}-0000", end=f"{end:%Y%m%dT%H:%M}-0000") + more


def month_path(series: str, year: int, month: int, through: date | None = None) -> str:
    """A month still under way is kept under the last day it holds, so it is never taken for the whole month."""
    return f"caiso/{series}/{year:04d}{month:02d}{'' if through is None else f'_through{through:%d}'}.zip"


def plants_path(day: date) -> str:
    return f"caiso/plants/{day:%Y}/{day:%Y%m%d}.xlsx"


def month_days(year: int, month: int, last_day: date) -> tuple[date, date, date | None]:
    """(first day, last day, the last day again when the month is not over)."""
    first = date(year, month, 1)
    last = (pd.Timestamp(first) + pd.offsets.MonthEnd(0)).date()
    return (first, last, None) if last <= last_day else (first, last_day, last_day)


def lacking(series: str, year: int, month: int) -> date | None:
    """The one day of a month that OASIS has no data for. It has no day-ahead forecast of wind and solar for the day
    before the spring clock change, and it answers any request that takes that day in with nothing at all."""
    if series != "renewables_ahead" or month != 3:
        return None
    return next(date(year, 3, d) for d in range(7, 14) if date(year, 3, d).weekday() == 5)      # clocks change on the second Sunday


def month_files(series: str, year: int, month: int, last_day: date) -> list[tuple[str, date, date]]:
    """The files a month of a series is kept in, each with its first and last day. It is one, or two around a day
    the service lacks."""
    first, last, through = month_days(year, month, last_day)
    whole, gap = month_path(series, year, month, through), lacking(series, year, month)
    if gap is None or not first <= gap <= last:
        return [(whole, first, last)]
    parts = [(first, gap - timedelta(days=1)), (gap + timedelta(days=1), last)]
    return [(whole.replace(".zip", f"_{a:%d}to{b:%d}.zip"), a, b) for a, b in parts if a <= b]


def pull(url: str, get=http.fetch_url, sleep=time.sleep, tries: int = 4) -> bytes:
    """One OASIS answer that really holds rows. The service drops connections now and then, and asks for a pause of
    about five seconds between requests, so every try waits that long first."""
    for left in range(tries - 1, -1, -1):
        sleep(daily.OASIS_PAUSE)
        try:
            content = get(url, retries=1)
            frame(content)                      # a zip that holds an error message is not an answer
            return content
        except daily.NotPosted:
            raise
        except (RuntimeError, OSError):         # a dropped connection is an OSError in the requests library
            if not left:
                raise


def ingest(cache, months: list[tuple[int, int]], last_day: date, series=tuple(SERIES), log=print, sleep=time.sleep) -> list[str]:
    """Download every OASIS file of these series that is not held yet, one request at a time. Returns the ones the
    service does not have."""
    missing: list[str] = []
    wanted = [(s, y, m) for s in series for y, m in months if (y, m) >= KEPT_FROM.get(s, (y, m))]
    jobs = []
    for name, y, m in wanted:
        jobs += [(month_url(name, first, last), rel) for rel, first, last in month_files(name, y, m, last_day) if not cache.has(rel)]
    log(f"  caiso: {len(wanted)} months of files wanted from OASIS, {len(jobs)} to download")
    for n, (url, rel) in enumerate(jobs, 1):
        try:
            cache.get(url, rel, fetch=lambda u: pull(u, sleep=sleep))
        except (RuntimeError, OSError, daily.NotPosted) as exc:
            missing.append(f"{rel}: {str(exc)[:90]}")
        if n % 25 == 0 or n == len(jobs):
            log(f"  downloaded {n}/{len(jobs)}")
    return missing


def ingest_plants(cache, days: list[date], workers: int = 3, log=print) -> list[str]:
    """Download the workbooks of plants on outage for these days. Returns the ones the ISO does not have."""
    todo = [d for d in sorted(set(days)) if d >= PLANTS_FROM and not cache.has(plants_path(d))]
    log(f"  caiso: {len(set(days))} days of plant outages wanted, {len(todo)} to download")

    def one(day: date) -> str | None:
        for name in PLANTS_NAMES:
            try:
                cache.get(PLANTS.format(day=day.strftime(name).lower()), plants_path(day))
                return None
            except (RuntimeError, OSError) as exc:
                problem = f"{plants_path(day)}: {str(exc)[:60]}"
        return problem

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return [p for p in pool.map(one, todo) if p]


# ---------------------------------------------------------------------------------------------
# Readers
# ---------------------------------------------------------------------------------------------

def frame(content: bytes) -> pd.DataFrame:
    """The rows of an OASIS answer. A request it cannot fill comes back as a zip with a note in it."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            names = [n for n in z.namelist() if n.lower().endswith(".csv")]
            if not names:
                raise daily.NotPosted(f"OASIS sent no data: {z.namelist()}")
            return pd.concat([pd.read_csv(z.open(n)) for n in names], ignore_index=True)
    except zipfile.BadZipFile:
        raise daily.NotPosted("OASIS answer is not a zip file") from None


def _starts(raw: pd.DataFrame) -> pd.Series:
    """The moment each row's interval began. A month holds few different ones, so each is read once."""
    texts = raw["INTERVALSTARTTIME_GMT"]
    at = pd.Series(pd.to_datetime(texts.unique(), utc=True), index=texts.unique())
    return texts.map(at).astype("datetime64[ns, UTC]")


def _tidy(name: str) -> str:
    return " ".join(str(name).split())


def is_tie_limit(line: str) -> bool:
    """Whether a limit is one on schedules over a tie. The tariff puts its cost in the price at the tie, not at a hub."""
    return line.removesuffix(" import").removesuffix(" export").endswith(TIE_ENDINGS)


def set_for_outage(line: str) -> bool:
    return line.startswith(OUTAGE_LIMIT)


def parse_lines(content: bytes) -> pd.DataFrame:
    """Rows of (ts_utc, line, contingency, cost) from either report on line costs. A tie or path is limited one way
    at a time, so its name carries the way: into the ISO or out of it. `cost` keeps the ISO's sign."""
    raw = frame(content)
    if "TI_ID" in raw.columns:
        names = raw["TI_ID"].astype(str) + " " + raw["TI_DIRECTION"].map(DIRECTION)
    else:
        names = raw["NOMOGRAM_ID"].astype(str)
    out = pd.DataFrame({"ts_utc": _starts(raw), "line": names.map({n: _tidy(n) for n in names.unique()}),
                        "contingency": raw["CONSTRAINT_CAUSE"].map({c: _tidy(c) for c in raw["CONSTRAINT_CAUSE"].unique()}),
                        "cost": raw["PRC"].to_numpy(dtype=np.float64)})
    out = out[out["cost"] != 0]
    return out.drop_duplicates(["ts_utc", "line", "contingency"], keep="last").sort_values(["ts_utc", "line", "contingency"], kind="stable").reset_index(drop=True)


def parse_prices(content: bytes) -> pd.DataFrame:
    """5-minute hub prices: (zone, ts_utc, price, energy, losses, congestion, greenhouse). The last part, what the
    power's greenhouse gas emissions cost, is the same at every hub and was zero until May 2026."""
    raw = frame(content)
    raw = raw[raw["LMP_TYPE"].isin(PARTS) & raw["NODE"].isin(daily.CAISO_HUBS)]
    long = pd.DataFrame({"zone": raw["NODE"].map(daily.CAISO_HUBS), "ts_utc": _starts(raw), "part": raw["LMP_TYPE"].map(PARTS),
                         "value": raw["MW" if "MW" in raw.columns else "VALUE"].to_numpy(dtype=np.float64)})
    wide = long.drop_duplicates(["zone", "ts_utc", "part"], keep="last").pivot(index=["zone", "ts_utc"], columns="part", values="value").reset_index()
    wide.columns.name = None
    return wide[["zone", "ts_utc", *PARTS.values()]].sort_values(["zone", "ts_utc"], kind="stable").reset_index(drop=True)


def parse_reserves(content: bytes) -> pd.DataFrame:
    """Rows of (ts_utc, held): the operating reserves the ISO really held, in percent of demand, every five minutes.
    The column is headed MW and holds a percentage."""
    raw = frame(content)
    return (pd.DataFrame({"ts_utc": _starts(raw), "held": raw["MW"].to_numpy(dtype=np.float64)})
            .drop_duplicates("ts_utc", keep="last").sort_values("ts_utc").reset_index(drop=True))


def parse_demand(content: bytes) -> pd.DataFrame:
    """Hourly rows of (ts_utc, mw) for everything the ISO runs, from the file of demand or of its forecast."""
    raw = frame(content)
    raw = raw[raw["TAC_AREA_NAME"] == WHOLE_ISO]
    return (pd.DataFrame({"ts_utc": _starts(raw), "mw": raw["MW"].to_numpy(dtype=np.float64)})
            .drop_duplicates("ts_utc", keep="last").sort_values("ts_utc").reset_index(drop=True))


def parse_renewables(content: bytes) -> pd.DataFrame:
    """Hourly rows of (ts_utc, mw, parts): wind and solar together over the three hubs, and how many of the hub and fuel
    pairs every hour has to have were there. Wind at ZP-26 counts when it has a row and is not one of those."""
    raw = frame(content)
    rows = pd.DataFrame({"ts_utc": _starts(raw), "hub": raw["TRADING_HUB"], "fuel": raw["RENEWABLE_TYPE"], "mw": pd.to_numeric(raw["MW"], errors="coerce")})
    rows = rows[rows["hub"].isin(HUBS)].dropna(subset=["mw"]).drop_duplicates(["ts_utc", "hub", "fuel"], keep="last")
    rows["needed"] = ~((rows["hub"] == "ZP26") & (rows["fuel"] == "Wind"))
    return rows.groupby("ts_utc", as_index=False).agg(mw=("mw", "sum"), parts=("needed", "sum"))


def parse_plants(content: bytes, day: date) -> pd.DataFrame:
    """Hourly rows of (ts_utc, out): megawatts of plant capacity out in the ISO's own area, for one day.

    The workbook has a row for each stretch of an outage with a steady number of megawatts, on Pacific clock time.
    An outage that runs past the day has no end. A plant's outages can overlap, so they are added up and capped at
    the plant's size, as the ISO's glossary says to read them."""
    raw = pd.read_excel(io.BytesIO(content), header=None, dtype=object)
    at = next(i for i, row in enumerate(raw.itertuples(index=False)) if any(str(c).strip().upper() == "OUTAGE MRID" for c in row))
    names = [str(c).strip().upper() for c in raw.iloc[at]]
    rows = raw.iloc[at + 1:].set_axis(names, axis=1)
    rows = rows.loc[rows["OUTAGE MRID"].notna(), ~pd.Index(names).isin(["NAN", ""])]
    if "BAA" in rows.columns:
        rows = rows[rows["BAA"].isna() | (rows["BAA"].astype(str).str.strip() == "CISO")]
    clock = lambda c: pd.to_datetime(rows[c], errors="coerce")                                  # noqa: E731
    begin, end = clock("CURTAILMENT START DATE TIME"), clock("CURTAILMENT END DATE TIME").fillna(pd.Timestamp.max)
    megawatts, size = (pd.to_numeric(rows[c], errors="coerce").to_numpy(dtype=np.float64) for c in ("CURTAILMENT MW", "RESOURCE PMAX MW"))
    plant = rows["RESOURCE ID"].astype(str).str.strip().to_numpy()
    hours = pd.date_range(daily.day_start("caiso", day), periods=daily.expected_hours("caiso", day), freq="h")
    middle = (hours + HOUR / 2).tz_convert(TZ).tz_localize(None)            # what is out halfway through the hour
    out = []
    for moment in middle:
        on = ((begin <= moment) & (moment < end)).to_numpy()
        each = pd.DataFrame({"plant": plant[on], "mw": megawatts[on], "size": size[on]}).groupby("plant").agg(mw=("mw", "sum"), size=("size", "max"))
        out.append(float(np.fmin(each["mw"], each["size"]).sum()))
    return pd.DataFrame({"ts_utc": hours.as_unit("ns"), "out": out})


REPORTS = "https://www.caiso.com/documents/"
# the reasons the ISO's table gives, and the words for them here
REASONS = {"fuel_cost": "high natural gas prices", "load_changes": "changes in demand", "renewable_deviation": "changes in wind and solar output",
           "plant_outages": "power plant outages", "low_imports": "less power coming in from other grids",
           "redispatch": "changes in which plants were told to run", "line_limits": "congestion"}


def root_causes() -> pd.DataFrame:
    """The ISO's own table of causes on the days of the biggest events: (report, day, hours, reasons, limits), with the
    start of each hour a row is about."""
    rows = pd.read_csv(Path(__file__).with_name("caiso_root_causes.csv"), dtype=str, keep_default_na=False)
    many = {c: [[x for x in v.split(";") if x] for v in rows[c]] for c in ("hours", "reasons", "limits")}
    begins = [[(pd.Timestamp(f"{day} {int(h) - 1:02d}:00", tz=TZ)).tz_convert("UTC") for h in hours] for day, hours in zip(rows["day"], many["hours"])]
    return pd.DataFrame({"report": rows["report"], "day": pd.to_datetime(rows["day"]), "hours": begins, "reasons": many["reasons"], "limits": many["limits"]})


def notices() -> pd.DataFrame:
    """The ISO's emergency notices from October 2020 on: (ts_utc, end_utc, kind, zones, page), in effect from the
    first moment to the second at the hubs named."""
    rows = pd.read_csv(Path(__file__).with_name("caiso_notices.csv"))
    clock = lambda c: pd.to_datetime(rows[c]).dt.tz_localize(TZ).dt.tz_convert("UTC").astype("datetime64[ns, UTC]")      # noqa: E731
    return pd.DataFrame({"ts_utc": clock("start"), "end_utc": clock("end"), "kind": rows["kind"], "zones": rows["area"].map(AREAS), "page": rows["page"]})
