"""SPP's public files on why a price was what it was (docs/plan.md, section 10).

Line limits and their cost, reserve prices, forecasts, plants on outage and flows to neighbors. SPP
keeps each past year in one zip per series. The study asks for that zip's index and then only the
rollup files inside it, so a year of line limits is about 30 MB and not several gigabytes.

SPP opened a second balancing area for its western grid in 2026. Everything here keeps the eastern
one, where the two hubs of this study are.
"""
from __future__ import annotations

import io
import json
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import numpy as np
import pandas as pd

from .. import clean
from . import spp, zipfetch

FIRST_MONTH = (2020, 10)            # the 90 days before the first study day start here
ZIPPED_THROUGH = 2024               # years SPP keeps as a single zip
FORECAST_HOUR = 9                   # the forecast file of the morning before that is read
TWO_GRIDS_FROM = (2026, 4)          # the first whole month with a file for each of SPP's two grids
TZ = "America/Chicago"
FOLDER = {
    "lines": "rtbm-binding-constraints",
    "reserves": "rtbm-mcp",
    "prices": "rtbm-lmp-by-location",
    "load": "mtlf-vs-actual",
    "renewables": "midterm-resource-forecast",
    "outages": "capacity-of-generation-on-outage",
    "mix": "generation-mix-historical",
    "ties": "historical-tie-flow",
}
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def file_url(series: str, path: str) -> str:
    return f"{spp.API}/download/{FOLDER[series]}?path={path.replace('/', '%2F')}"


def months(first: tuple[int, int], last: tuple[int, int]) -> list[tuple[int, int]]:
    out, (y, m) = [], first
    while (y, m) <= last:
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def from_archive(cache, series: str, year: int, members: dict[str, str]) -> None:
    """Named files out of one year's zip, each kept under its own path. The zip's index is read once."""
    want = {rel: name for rel, name in members.items() if not cache.has(rel)}
    if not want:
        return
    url = file_url(series, f"/{year}/{year}.zip")
    with zipfetch._open(url, zipfetch.fetch_range, zipfetch.BLOCK) as z:
        for rel, name in want.items():
            content = z.read(name)
            cache.get(f"{url}#{name}", rel, fetch=lambda _, c=content: c)


def wanted(last_day: date) -> tuple[dict[tuple[str, int], dict[str, str]], list[tuple[str, str]]]:
    """What the study reads: files inside yearly zips, and files with an address of their own."""
    inside: dict[tuple[str, int], dict[str, str]] = {}
    alone: list[tuple[str, str]] = []
    first_year = FIRST_MONTH[0]
    for year in range(first_year, last_day.year + 1):
        zipped = year <= ZIPPED_THROUGH
        lines, reserves = f"RTBM-BC-YEARLY-{year}.csv.zip", f"RTBM_MCP_{year}.csv.zip"
        if zipped:
            # the 2022 archive leaves ".csv" out of this one name
            inside[("lines", year)] = {f"spp/lines/{lines}": f"{year}/{lines if year != 2022 else lines.replace('.csv', '')}"}
            inside[("reserves", year)] = {f"spp/reserves/{reserves}": f"{year}/{year}AnnualRollup/{reserves}"}
            inside[("prices", year)] = {
                f"spp/archive/rt/RTBM-LMP-MONTHLY-SL-{y:04d}{m:02d}.csv": f"{y:04d}/{m:02d}/RTBM-LMP-MONTHLY-SL-{y:04d}{m:02d}.csv"
                for y, m in months(max(FIRST_MONTH, (year, 1)), (year, 12))}
            for series in ("load", "renewables", "outages"):
                alone.append((file_url(series, f"/{year}/{year}.zip"), f"spp/{series}/{year}.zip"))
        elif year < last_day.year:
            alone.append((file_url("lines", f"/{year}/{lines}"), f"spp/lines/{lines}"))
            alone.append((file_url("reserves", f"/{year}/{year}AnnualRollup/{reserves}"), f"spp/reserves/{reserves}"))
        if year < last_day.year:
            alone.append((file_url("mix", f"/GenMix_{year}.csv"), f"spp/mix/GenMix_{year}.csv"))
        else:
            alone.append((file_url("mix", "/SPP/GenMixYTD_SPP.csv"), f"spp/mix/GenMix_{year}_through{last_day:%m%d}.csv"))
    for y, m in months(FIRST_MONTH, (last_day.year, last_day.month)):
        closed = (y, m) < (last_day.year, last_day.month)
        # SPP split its tie-flow file between its two grids late in March 2026, so that month has both kinds.
        stem = f"{MONTHS[m - 1]}{y}.csv"
        names = [f"TieFlows_{stem}"] if (y, m) < TWO_GRIDS_FROM else [f"TieFlows_SPP_{stem}"]
        if (y, m) == (2026, 3):
            names.append(f"TieFlows_SPP_{stem}")
        for name in names:
            rel = name if closed else name.replace(".csv", f"_through{last_day:%d}.csv")
            alone.append((file_url("ties", f"/{name}"), f"spp/ties/{rel}"))
        if y == last_day.year and closed:
            name = f"RTBM-BC-MONTHLY-{y}{m:02d}.csv.zip"
            alone.append((file_url("lines", f"/{y}/{m:02d}/{name}"), f"spp/lines/{name}"))
    day = date(ZIPPED_THROUGH + 1, 1, 1)
    while day <= last_day:
        stamp, folder = f"{day:%Y%m%d}", f"/{day:%Y}/{day:%m}"
        alone.append((file_url("outages", f"{folder}/Capacity-Gen-Outage-{stamp}.csv"), f"spp/outages/{day:%Y}/{stamp}.csv"))
        for series, code in (("load", "MTLF"), ("renewables", "MTRF")):
            alone.append((file_url(series, f"{folder}/{day:%d}/OP-{code}-{stamp}{FORECAST_HOUR:02d}00.csv"),
                          f"spp/{series}/{day:%Y}/{stamp}.csv"))
        if day.year == last_day.year:
            alone.append((file_url("reserves", f"{folder}/By_Day/RTBM-MCP-DAILY-{stamp}.csv"), f"spp/reserves/{day:%Y}/{stamp}.csv"))
            if (day.year, day.month) == (last_day.year, last_day.month):
                alone.append((file_url("lines", f"{folder}/By_Day/RTBM-DAILY-BC-{stamp}.csv"), f"spp/lines/{day:%Y}/{stamp}.csv"))
        day += timedelta(days=1)
    return inside, alone


def ingest(cache, last_day: date, workers: int = 4, log=print) -> list[str]:
    """Download every file the study reads that is not held yet. Returns the ones SPP does not have."""
    inside, alone = wanted(last_day)
    missing: list[str] = []
    for (series, year), members in inside.items():
        try:
            from_archive(cache, series, year, members)
        except (KeyError, RuntimeError) as exc:
            missing.append(f"{series} {year}: {exc}")
        log(f"  spp {series} {year}: {sum(cache.has(rel) for rel in members)} of {len(members)} files held")
    todo = [(url, rel) for url, rel in alone if not cache.has(rel)]
    log(f"  spp: {len(alone)} single files wanted, {len(todo)} to download")

    def pull(job):
        try:
            cache.get(*job)
        except RuntimeError as exc:
            return f"{job[1]}: {str(exc)[:60]}"
        return None

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i, problem in enumerate(pool.map(pull, todo), 1):
            if problem:
                missing.append(problem)
            if i % 250 == 0 or i == len(todo):
                log(f"  downloaded {i}/{len(todo)}")
    return missing


# ---------------------------------------------------------------------------------------------
# Readers
# ---------------------------------------------------------------------------------------------

PRODUCTS = ["RegUPService", "RegDNService", "RampUP", "RampDN", "Spin", "Supp", "UncUP"]
RENEWABLE = ("Wind", "Solar")
HOUR, FIVE = pd.Timedelta(hours=1), pd.Timedelta(minutes=5)
MANY = "Multi-Element Constraint"           # SPP's text for a limit on several lines at once


def only_file(z: zipfile.ZipFile) -> zipfile.ZipInfo:
    """The csv in a zip that holds one. SPP's 2022 archive lists its folder first."""
    return next(i for i in z.infolist() if not i.is_dir())


def text_of(content: bytes) -> str:
    """A csv, alone or as the only file of a zip."""
    if content[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            content = z.read(only_file(z))
    return content.decode("utf-8-sig")


def east(raw: pd.DataFrame) -> pd.DataFrame:
    """The grid the study covers. Since April 2026 SPP also runs a separate western one, and lists it
    in the same files. For a few days before that the column was there and blank."""
    for column, name in (("BAA", "SPP"), ("Interconnect", "E")):
        if column in raw.columns and raw[column].notna().any():
            raw = raw[raw[column].str.strip() == name]
    return raw


def _frame(source, **kwargs) -> pd.DataFrame:
    raw = pd.read_csv(io.StringIO(source) if isinstance(source, str) else source, **kwargs)
    raw.columns = [c.strip() for c in raw.columns]
    return raw


def _gmt(stamps: pd.Series, before: pd.Timedelta) -> pd.DatetimeIndex:
    """GMT stamps of an interval's end to the start of the interval."""
    ends = clean.read_stamps(pd.Series(stamps.unique())).dt.tz_localize("UTC")
    at = dict(zip(stamps.unique(), ends - before))
    return pd.DatetimeIndex(stamps.map(at)).as_unit("ns")


def facility(name: str) -> str:
    """One spelling for a line: SPP lists some with their two ends in either order."""
    kind, _, rest = " ".join(str(name).split()).partition(" ")
    a, dash, b = rest.partition(" - ")
    return f"{kind} {min(a, b)} - {max(a, b)}" if dash else f"{kind} {rest}".strip()


def parse_lines(raw: pd.DataFrame) -> pd.DataFrame:
    """Rows of (ts_utc, name, facility, contingency, cost), one per constraint with a cost in each
    5-minute interval, plus one row with an empty name for every interval the file covers, so an
    interval with nothing at its limit can be told from one the file leaves out."""
    raw = east(raw)
    ts = _gmt(raw["GMTIntervalEnd"], FIVE)
    cost = raw["Shadow Price"].to_numpy(dtype=np.float64)
    out = pd.DataFrame({"ts_utc": ts, "name": raw["Constraint Name"].str.strip().to_numpy(),
                        "facility": raw["Monitored Facility"].to_numpy(),
                        "contingency": raw["Contingent Facility"].fillna("BASE").str.strip().to_numpy(), "cost": cost})
    out = out[out["cost"] != 0]
    # the file repeats some rows, with the line's ends swapped in a few of them
    out = (out.assign(size=out["cost"].abs()).sort_values(["ts_utc", "name", "size"], kind="stable")
           .drop_duplicates(["ts_utc", "name"], keep="last").drop(columns="size"))
    out["facility"] = out["facility"].map({f: facility(f) for f in out["facility"].unique()})
    seen = pd.DataFrame({"ts_utc": ts.unique(), "name": "", "facility": "", "contingency": "", "cost": 0.0})
    return pd.concat([out, seen], ignore_index=True).sort_values(["ts_utc", "name"], kind="stable").reset_index(drop=True)


def by_state(raw: pd.DataFrame) -> pd.DataFrame:
    """The size of every cost, with SPP's own mark for whether the line was at its limit (BINDING) or over it (BREACHED)
    and whether the limit is SPP's own (FG) or one it shares with MISO (M2M)."""
    raw = east(raw)
    out = pd.DataFrame({"ts_utc": _gmt(raw["GMTIntervalEnd"], FIVE), "name": raw["Constraint Name"].str.strip().to_numpy(),
                        "state": raw["State"].str.strip().to_numpy(), "kind": raw["Constraint Type"].str.strip().to_numpy(),
                        "cost": raw["Shadow Price"].abs().to_numpy(dtype=np.float64)})
    out = out[out["cost"] != 0].sort_values(["ts_utc", "name", "cost"], kind="stable").drop_duplicates(["ts_utc", "name"], keep="last")
    return out.sort_values(["state", "kind", "cost"], kind="stable").reset_index(drop=True)


def hourly_lines(rows: pd.DataFrame) -> pd.DataFrame:
    """Hourly costs: the mean of an hour's twelve 5-minute costs, an interval without one as zero. The
    rows with an empty name carry how many of the twelve intervals the file covers."""
    rows = rows.assign(ts_utc=rows["ts_utc"].dt.floor("h"))
    g = rows.groupby(["ts_utc", "name"], as_index=False, sort=True).agg(
        cost=("cost", "sum"), n=("cost", "size"), facility=("facility", "last"), contingency=("contingency", "last"))
    g["cost"] = g["cost"] / 12
    return g


def parse_reserves(raw: pd.DataFrame) -> pd.DataFrame:
    """Rows of (ts_utc, price): the highest price of any reserve, ramp or regulation product in any
    zone. Payments per megawatt of regulation movement are a different kind of price and left out."""
    # the 2022 archive writes the same column names in capitals
    names = {n.lower(): n for n in ("GMTIntervalEnd", "BAA", *PRODUCTS)}
    raw = east(raw.rename(columns=lambda c: names.get(c.strip().lower(), c.strip())))
    held = [c for c in PRODUCTS if c in raw.columns]
    high = raw[held].apply(pd.to_numeric, errors="coerce").max(axis=1).to_numpy(dtype=np.float64)
    return (pd.DataFrame({"ts_utc": _gmt(raw["GMTIntervalEnd"], FIVE), "price": high})
            .groupby("ts_utc", as_index=False)["price"].max())


PARTS = {"LMP": "price", "MLC": "losses", "MCC": "congestion"}


def parse_parts_month(text: str) -> pd.DataFrame:
    """A monthly file of hourly prices, with their parts. Its date and hour columns count on the GMT clock.
    The energy part is the price less the other two."""
    raw = _frame(text)
    raw = raw[raw["Settlement Location Name"].isin(spp.HUBS)]
    hours = [c for c in raw.columns if c.startswith("HE")]
    long = raw.melt(id_vars=["Date", "Settlement Location Name", "Price Type"], value_vars=hours, var_name="he")
    month_first = long["Date"].astype(str).str.match(r"\d{1,2}/\d{1,2}/\d{4}$").all()
    day = pd.to_datetime(long["Date"], format="%m/%d/%Y" if month_first else "%Y/%m/%d", utc=True)
    long["ts_utc"] = (day + pd.to_timedelta(long["he"].str[2:].astype(int) - 1, unit="h")).astype("datetime64[ns, UTC]")
    long["zone"] = long["Settlement Location Name"].map(spp.HUBS)
    long["part"] = long["Price Type"].str.strip().map(PARTS)
    wide = long.dropna(subset=["value", "part"]).pivot_table(index=["zone", "ts_utc"], columns="part", values="value").reset_index()
    wide.columns.name = None
    wide["energy"] = wide["price"] - wide["losses"] - wide["congestion"]        # most of these files leave it out
    return wide[["zone", "ts_utc", "price", "energy", "losses", "congestion"]]


def parse_parts_day(text: str) -> pd.DataFrame:
    """A by-day or by-interval price file, 5-minute, in the same shape."""
    from . import daily
    head, _, body = text.partition("\n")
    names = [daily._SPP_NAMES.get(c.strip(), c.strip()) for c in head.split(",")]
    tidy = spp.parse_reprice(",".join(names) + "\n" + body, "rt")
    return tidy.rename(columns={"lbmp": "price"})[["zone", "ts_utc", "price", "energy", "losses", "congestion"]]


def parse_load(text: str) -> pd.DataFrame:
    """Rows of (ts_utc, forecast, actual) from one hourly posting. The hour under way when it was made
    carries an average of the minutes so far, which a later posting replaces."""
    raw = east(_frame(text))
    return pd.DataFrame({"ts_utc": _gmt(raw["GMTIntervalEnd"], HOUR),
                         "forecast": pd.to_numeric(raw["MTLF"], errors="coerce").to_numpy(dtype=np.float64),
                         "actual": pd.to_numeric(raw["Averaged Actual"], errors="coerce").to_numpy(dtype=np.float64)})


def parse_renewables(text: str) -> pd.DataFrame:
    """Rows of (ts_utc, forecast): wind and solar together, from one hourly posting."""
    raw = east(_frame(text))
    both = raw[["Wind Forecast MW", "Solar Forecast MW"]].apply(pd.to_numeric, errors="coerce")
    return pd.DataFrame({"ts_utc": _gmt(raw["GMTIntervalEnd"], HOUR),
                         "forecast": both.sum(axis=1, min_count=2).to_numpy(dtype=np.float64)})


def parse_outages(text: str) -> pd.DataFrame:
    """Rows of (ts_utc, out): megawatts of plant capacity out, by hour, as known the morning the file
    was made. The file runs a week ahead. Hours still to come are dropped by whoever reads it. Its clock
    never changes for daylight time: it lists 2:00 a.m. on the spring day that has none, which is
    dropped, and 1:00 a.m. once on the fall day that has two, which is read as the first."""
    raw = east(_frame(text))
    ends = clean.read_stamps(raw["Market Hour"])
    utc = ends.dt.tz_localize(TZ, ambiguous=np.ones(len(ends), dtype=bool), nonexistent="NaT").dt.tz_convert("UTC")
    out = pd.DataFrame({"ts_utc": utc - HOUR, "out": pd.to_numeric(raw["Outaged MW"], errors="coerce").to_numpy(dtype=np.float64)})
    out["ts_utc"] = out["ts_utc"].astype("datetime64[ns, UTC]")
    return out.dropna().reset_index(drop=True)


def parse_mix(text: str) -> pd.DataFrame:
    """Hourly rows of (ts_utc, renewables): wind and solar generation, averaged over the hour."""
    raw = east(_frame(text))
    stamps = pd.to_datetime(raw["GMT MKT Interval"], utc=True)
    ends = stamps.iloc[0].tz_convert(TZ).minute == 5       # most years stamp the interval's end, one its start
    made = raw[[c for c in raw.columns if c.startswith(RENEWABLE)]].apply(pd.to_numeric, errors="coerce").sum(axis=1, min_count=1)
    out = pd.DataFrame({"ts_utc": (stamps - FIVE if ends else stamps).dt.floor("h").astype("datetime64[ns, UTC]"),
                        "renewables": made.to_numpy(dtype=np.float64)})
    return out.dropna().groupby("ts_utc", as_index=False)["renewables"].mean()        # some end in blank rows


def parse_ties(text: str) -> pd.DataFrame:
    """Hourly rows of (ts_utc, imports): megawatts scheduled in from every neighbor. SPP counts a sale
    to a neighbor as positive, so the sign is turned around."""
    raw = _frame(text)
    out = pd.DataFrame({"ts_utc": pd.to_datetime(raw["GMTTIME"], utc=True).dt.floor("h").astype("datetime64[ns, UTC]"),
                        "imports": -pd.to_numeric(raw["SPP_NSI"], errors="coerce").to_numpy(dtype=np.float64)})
    return out.dropna().groupby("ts_utc", as_index=False)["imports"].mean()


def repriced(names: list[str]) -> pd.DatetimeIndex:
    """The hours that hold an interval SPP repriced, from the names of its repricing files. A name
    carries the Central end of the interval. In the hour a clock repeats, both hours are returned."""
    ends = pd.to_datetime(pd.Series([n.split("-")[3] for n in names if (spp.parse_name(n) or ("",))[0] == "rt"]),
                          format="%Y%m%d%H%M")
    both = [ends.dt.tz_localize(TZ, ambiguous=np.full(len(ends), first), nonexistent="shift_forward").dt.tz_convert("UTC")
            for first in (True, False)]
    return pd.DatetimeIndex((pd.concat(both) - FIVE).dt.floor("h").unique()).sort_values().as_unit("ns")


def reprice_names(cache, as_of: date) -> list[str]:
    """SPP's list of repricing files on a given day, kept so the study does not move when it grows."""
    content = cache.get(spp.list_url("rt"), f"spp/reprice_list/{as_of:%Y%m%d}.json")
    content = content if isinstance(content, bytes) else (cache.raw_dir / f"spp/reprice_list/{as_of:%Y%m%d}.json").read_bytes()
    return [row["name"] for row in json.loads(content)]
