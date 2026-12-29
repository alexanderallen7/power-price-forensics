"""Each operator's own daily price files, read into one shape (docs/plan.md, sections 7 and 9).

EIA's portal stopped updating in June 2025, so anything after that comes from the operators
themselves. Four of them publish without an account under terms that let a study republish the
prices: NYISO, ERCOT, SPP and CAISO. PJM's data needs an account, and MISO's and ISO-NE's terms
do not allow republication, so those three are not read here. Every parser returns rows of
(zone, ts_utc, price, minutes): the project's name for the location, the UTC start of the
interval, the price in $/MWh and the length of the interval. `hourly` then turns them into the
hourly prices the rest of the project uses, by the rule of Q6.
"""
from __future__ import annotations

import io
import re
import zipfile
from datetime import date, datetime, timedelta
from html.parser import HTMLParser

import numpy as np
import pandas as pd

from .. import clean, config, markets
from . import ercot, nyiso, spp

COLUMNS = ["zone", "ts_utc", "price", "minutes"]
MARKETS = ["nyiso", "ercot", "spp", "caiso"]       # operators whose own files may be republished
LOCATIONS = {m: markets.MARKETS[m].keys for m in MARKETS}

CAISO_HUBS = {"TH_SP15_GEN-APND": "SP-15", "TH_NP15_GEN-APND": "NP-15", "TH_ZP26_GEN-APND": "ZP-26"}


class NotPosted(Exception):
    """The operator has not published this file, or what came back is not the file asked for."""


def _rows(zone, ts_utc, price, minutes: int) -> pd.DataFrame:
    out = pd.DataFrame({"zone": np.asarray(zone, dtype=object), "ts_utc": pd.DatetimeIndex(ts_utc),
                        "price": np.asarray(price, dtype=np.float64), "minutes": np.int64(minutes)})
    out["ts_utc"] = out["ts_utc"].dt.tz_convert("UTC").astype("datetime64[ns, UTC]")
    return out[COLUMNS]


def tz_of(market: str) -> str:
    return markets.MARKETS[market].tz


def day_start(market: str, day: date) -> pd.Timestamp:
    """The first moment of an operating day on the market's clock, in UTC."""
    return pd.Timestamp(day, tz=tz_of(market)).tz_convert("UTC")


def expected_hours(market: str, day: date) -> int:
    return clean.hours_in_day(day, tz_of(market))


def day_rows(rows: pd.DataFrame, market: str, day: date) -> pd.DataFrame:
    """Only the rows that start inside the operating day."""
    start = day_start(market, day)
    end = day_start(market, day + timedelta(days=1))
    return rows[(rows["ts_utc"] >= start) & (rows["ts_utc"] < end)].reset_index(drop=True)


def missing_hours(hourly_rows: pd.DataFrame, market: str, day: date) -> int:
    """Location-hours of the operating day with no price."""
    inside = day_rows(hourly_rows, market, day)
    inside = inside[inside["zone"].isin(LOCATIONS[market]) & inside["price"].notna()]
    have = len(inside.drop_duplicates(["zone", "ts_utc"]))
    return expected_hours(market, day) * len(LOCATIONS[market]) - have


def hourly(rows: pd.DataFrame) -> pd.DataFrame:
    """Hourly prices: the plain mean of the intervals that start inside each UTC hour."""
    if rows.empty:
        return pd.DataFrame({"zone": pd.Series(dtype=object), "ts_utc": pd.Series(dtype="datetime64[ns, UTC]"),
                             "price": pd.Series(dtype=float)})
    hour = rows["ts_utc"].dt.floor("h")
    out = rows.groupby([rows["zone"], hour], sort=True)["price"].mean().reset_index()
    return out[["zone", "ts_utc", "price"]]


# ---------------------------------------------------------------------------------------------
# NYISO
# ---------------------------------------------------------------------------------------------

def parse_nyiso(text: str, kind: str) -> pd.DataFrame:
    """A daily zonal price file. NYISO publishes the hourly real-time price itself."""
    return parse_nyiso_frame(pd.read_csv(io.StringIO(text)), kind)


def parse_nyiso_frame(raw: pd.DataFrame | None, kind: str) -> pd.DataFrame:
    if raw is None or "Time Stamp" not in raw.columns or raw.empty:
        raise NotPosted("NYISO file has no rows")
    tidy = nyiso.parse_prices(raw, "da" if kind == "da" else "rth")
    tidy = tidy[tidy["zone"].isin(config.NYISO_ZONES)]
    return _rows(tidy["zone"], tidy["ts_utc"], tidy["lbmp"], 60)


NYISO_LONGEST_ROW = 15      # minutes one 5-minute row may stand for before its hour is left out


def parse_nyiso_intervals(raw: pd.DataFrame | None) -> pd.DataFrame:
    """Hourly real-time prices built from a 5-minute zonal file, for a day NYISO's hourly file lacks.

    NYISO stamps each row with the end of its interval and adds a row whenever it runs an extra
    dispatch between the regular ones. Each row's price counts for the time since the row before
    it, which is how NYISO's own hourly price comes out. A plain mean of the regular rows does not.
    An hour the rows do not cover to its end, or in which one row would stand for more than
    `NYISO_LONGEST_ROW` minutes, is left out.
    """
    if raw is None or "Time Stamp" not in raw.columns or raw.empty:
        raise NotPosted("NYISO file has no rows")
    tidy = nyiso.parse_prices(raw, "rt5m")
    tidy = tidy[tidy["zone"].isin(config.NYISO_ZONES)]
    # parse_prices moves a regular row's stamp to the start of its interval. Put the end back.
    end = tidy["ts_utc"] + pd.to_timedelta(tidy["interval_min"], unit="min")
    second, hour = 10 ** 9, 3600 * 10 ** 9
    zones, starts, prices = [], [], []
    for zone, rows in tidy.assign(end=end).groupby("zone", sort=True):
        rows = rows.sort_values("end", kind="stable")
        e = rows["end"].dt.as_unit("ns").astype("int64").to_numpy()      # nanoseconds since 1970, UTC
        p = rows["lbmp"].to_numpy(dtype=np.float64)
        first = (e[0] - 1) // hour * hour                       # the hour the first row ends in
        prev = np.concatenate([[first], e[:-1]])
        a = np.arange(first, e[-1], hour)                       # hour starts
        covered = np.clip(np.minimum(e[None, :], a[:, None] + hour) - np.maximum(prev[None, :], a[:, None]), 0, None)
        whole = (covered.sum(axis=1) == hour) & (covered.max(axis=1) <= NYISO_LONGEST_ROW * 60 * second)
        zones.extend([zone] * int(whole.sum()))
        starts.extend(a[whole])
        prices.extend((covered[whole] @ p) / hour)
    return _rows(zones, pd.to_datetime(np.asarray(starts, dtype=np.int64), utc=True), prices, 60)


# ---------------------------------------------------------------------------------------------
# ERCOT
# ---------------------------------------------------------------------------------------------

class _Table(HTMLParser):
    """The header cells and the data rows of the first table on a page."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.head: list[str] = []
        self.rows: list[list[str]] = []
        self._cell: list[str] | None = None
        self._kind = ""
        self._done = False

    def handle_starttag(self, tag, attrs):
        if self._done:
            return
        if tag == "tr":
            self.rows.append([])
        elif tag in ("th", "td"):
            self._cell, self._kind = [], tag

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag):
        if tag == "table":
            self._done = True
        elif tag in ("th", "td") and self._cell is not None:
            value = "".join(self._cell).strip()
            (self.head if self._kind == "th" else self.rows[-1]).append(value)
            self._cell = None


def ercot_labels(day: date, minutes: int) -> dict[str, pd.Timestamp]:
    """What ERCOT's display pages call each interval of an operating day, and when that interval starts. A
    real-time row carries the time its interval ends and a day-ahead row the number of its hour. When clocks go
    back, the hour that comes round again has a star."""
    step = pd.Timedelta(minutes=minutes)
    starts = pd.date_range(day_start("ercot", day), periods=expected_hours("ercot", day) * 60 // minutes, freq=step)
    begins, ends = (t.tz_convert(ercot.TZ).tz_localize(None) for t in (starts, starts + step))
    out: dict[str, pd.Timestamp] = {}
    for start, begin, end in zip(starts, begins, ends):
        end = min(end, begin + step)            # the quarter hour before clocks go forward ends at 0200, not 0300
        late = 24 if end.date() > day else end.hour
        label = str(begin.hour + 1) if minutes == 60 else f"{late:02d}{end.minute:02d}"
        out[f"{label}*" if label in out else label] = start
    return out


def parse_ercot(html: str, day: date, kind: str) -> pd.DataFrame:
    """A settlement point price display page for one operating day.

    Each row goes where its own label says. The page skips a quarter hour now and then, so its rows
    can't be counted from midnight.
    """
    table = _Table()
    table.feed(html)
    rows = [r for r in table.rows if r]
    if not table.head or not rows or table.head[0] != "Oper Day":
        raise NotPosted("ERCOT page has no price table")
    shown = {r[0] for r in rows}
    if shown != {day.strftime("%m/%d/%Y")}:
        raise NotPosted(f"ERCOT page shows {sorted(shown)}, not {day}")
    minutes = 60 if kind == "da" else 15
    places, labels = ercot_labels(day, minutes), [r[1] for r in rows]
    strange = [x for x in labels if x not in places]
    if strange or len(set(labels)) < len(labels):
        raise ValueError(f"ERCOT's page for {day} has " + (f"a row labeled {strange[0]!r}" if strange else "a row twice"))
    stamps = pd.DatetimeIndex([places[x] for x in labels])
    parts = []
    for col, name in enumerate(table.head):
        if ercot.POINTS.get(name) in ("hub", "zone"):
            values = pd.to_numeric(pd.Series([r[col] for r in rows]).str.replace(",", ""), errors="coerce")
            parts.append(_rows(name, stamps, values, minutes))
    out = pd.concat(parts, ignore_index=True)
    return out.dropna(subset=["price"]).reset_index(drop=True)


# ---------------------------------------------------------------------------------------------
# SPP
# ---------------------------------------------------------------------------------------------

# SPP's real-time day file names two columns differently from its interval and day-ahead files.
_SPP_NAMES = {"GMT Interval": "GMTIntervalEnd", "Settlement Location Name": "Settlement Location", "PNODE Name": "Pnode"}
_SPP_NEEDS = ("GMTIntervalEnd", "Settlement Location", "LMP", "MLC", "MCC", "MEC")


def parse_spp(text: str, kind: str) -> pd.DataFrame:
    """A by-day or by-interval file. Each row carries the GMT end of its interval."""
    head, _, body = text.partition("\n")
    names = [_SPP_NAMES.get(c.strip(), c.strip()) for c in head.split(",")]
    if any(c not in names for c in _SPP_NEEDS):
        raise ValueError(f"SPP file has columns {head.strip()!r}")
    tidy = spp.parse_reprice(",".join(names) + "\n" + body, kind)
    return _rows(tidy["zone"], tidy["ts_utc"], tidy["lbmp"], spp.MINUTES[kind])


def parse_spp_month(text: str) -> pd.DataFrame:
    """A monthly file of hourly prices. Its date and hour-ending columns count on the GMT clock,
    which is why a month that starts at Central midnight opens with blank hours."""
    raw = pd.read_csv(io.StringIO(text))
    raw.columns = [c.strip() for c in raw.columns]
    raw = raw[raw["Settlement Location Name"].isin(spp.HUBS) & (raw["Price Type"].str.strip() == "LMP")]
    hours = [c for c in raw.columns if c.startswith("HE")]
    long = raw.melt(id_vars=["Date", "Settlement Location Name"], value_vars=hours, var_name="he", value_name="price")
    ending = long["he"].str[2:].astype(int)
    # one file in SPP's archive (real-time, January 2024) writes 1/31/2024 where the rest write 2024/01/31
    month_first = long["Date"].astype(str).str.match(r"\d{1,2}/\d{1,2}/\d{4}$").all()
    stamps = (pd.to_datetime(long["Date"], format="%m/%d/%Y" if month_first else "%Y/%m/%d", utc=True)
              + pd.to_timedelta(ending - 1, unit="h"))
    out = _rows(long["Settlement Location Name"].map(spp.HUBS), stamps, pd.to_numeric(long["price"], errors="coerce"), 60)
    return out.dropna(subset=["price"]).sort_values(["zone", "ts_utc"]).reset_index(drop=True)


# ---------------------------------------------------------------------------------------------
# CAISO
# ---------------------------------------------------------------------------------------------

def parse_caiso(content: bytes, kind: str) -> pd.DataFrame:
    """An OASIS answer: a zip holding one CSV with a row per interval, hub and price part."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            names = [n for n in z.namelist() if n.lower().endswith(".csv")]
            if not names:
                raise NotPosted(f"OASIS sent no price file: {z.namelist()}")
            raw = pd.concat([pd.read_csv(z.open(n)) for n in names], ignore_index=True)
    except zipfile.BadZipFile:
        raise NotPosted("OASIS answer is not a zip file") from None
    value = "MW" if "MW" in raw.columns else "VALUE"
    raw = raw[(raw["LMP_TYPE"] == "LMP") & raw["NODE"].isin(CAISO_HUBS)]
    stamps = pd.to_datetime(raw["INTERVALSTARTTIME_GMT"], utc=True)
    out = _rows(raw["NODE"].map(CAISO_HUBS), stamps, raw[value], 60 if kind == "da" else 5)
    return out.sort_values(["zone", "ts_utc"]).reset_index(drop=True)


# ---------------------------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------------------------

ERCOT_PAGE = "https://www.ercot.com/content/cdr/html/{day:%Y%m%d}_{name}.html"
OASIS = ("http://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&queryname={query}&version={version}"
         "&startdatetime={start}&enddatetime={end}&market_run_id={run}&node={nodes}")
OASIS_QUERY = {"da": ("PRC_LMP", 12, "DAM"), "rt": ("PRC_INTVL_LMP", 3, "RTM")}
OASIS_PAUSE = 5.5           # OASIS turns away requests that come closer together than five seconds
OASIS_MAX_DAYS = 30
SPP_FOLDER = {"da": "da-lmp-by-settlement-location", "rt": "rtbm-lmp-by-location"}
FIRST = "first"             # a price kept as first published
INTERVALS = "intervals"     # an hourly price built here from the operator's 5-minute file


class Files:
    """Reads a source file from the local cache, or from the network when it is not there.

    A fetched file is stored only once its parser has accepted it, so a page that is still filling
    in is asked for again on the next run and never served from the cache.
    """

    def __init__(self, cache, fetch=None, sleep=None):
        from . import http
        import time
        self.cache = cache
        self.fetch = fetch or http.fetch_url
        self.sleep = sleep or time.sleep

    def raw(self, url: str) -> bytes:
        try:
            return self.fetch(url)
        except RuntimeError as exc:
            if str(exc).startswith("404"):
                raise NotPosted(url) from None
            raise

    def read(self, url: str, rel: str, parse, pause: float = 0.0):
        if self.cache.has(rel):
            return parse(self.cache.get(url, rel))
        content = self.raw(url)
        if pause:
            self.sleep(pause)
        out = parse(content)
        self.cache.get(url, rel, fetch=lambda _: content)
        return out


def _text(content: bytes) -> str:
    return content.decode("utf-8-sig", errors="replace")


def _whole_day(rows: pd.DataFrame, market: str, day: date, partial: bool) -> pd.DataFrame:
    """Hourly rows of one operating day. Unless `partial` is allowed, a day with a missing
    location-hour counts as not posted yet."""
    out = day_rows(hourly(rows), market, day)
    out = out[out["zone"].isin(LOCATIONS[market])].reset_index(drop=True)
    gaps = missing_hours(out, market, day)
    if out.empty or (gaps and not partial):
        raise NotPosted(f"{market} {day}: {gaps} location-hours missing")
    return out


def nyiso_url(kind: str, day: date) -> str:
    folder = "damlbmp" if kind == "da" else "rtlbmp"
    return f"{nyiso.BASE}/{folder}/{day:%Y%m%d}{folder}_zone.csv"


def ercot_url(kind: str, day: date) -> str:
    return ERCOT_PAGE.format(day=day, name="dam_spp" if kind == "da" else "real_time_spp")


def spp_day_url(kind: str, day: date) -> str:
    name = f"DA-LMP-SL-{day:%Y%m%d}0100.csv" if kind == "da" else f"RTBM-LMP-DAILY-SL-{day:%Y%m%d}.csv"
    return f"{spp.API}/download/{SPP_FOLDER[kind]}?path=%2F{day:%Y}%2F{day:%m}%2FBy_Day%2F{name}"


def spp_list_url(folder: str, path: str) -> str:
    """The list of what SPP has under a path of one of its folders."""
    return f"{spp.API}/?fsName={folder}&type=folder&path={path.replace('/', '%2F')}"


def spp_interval_list_url(day: date, folder: str = SPP_FOLDER["rt"]) -> str:
    return spp_list_url(folder, f"/{day:%Y}/{day:%m}/By_Interval/{day:%d}")


def spp_file_url(kind: str, path: str) -> str:
    return f"{spp.API}/download/{SPP_FOLDER[kind]}?path={path.replace('/', '%2F')}"


def spp_month_url(kind: str, year: int, month: int) -> str:
    name = f"{'DA' if kind == 'da' else 'RTBM'}-LMP-MONTHLY-SL-{year:04d}{month:02d}.csv"
    return f"{spp.API}/download/{SPP_FOLDER[kind]}?path=%2F{year:04d}%2F{month:02d}%2F{name}"


def caiso_path(kind: str, first: date, last: date) -> str:
    return f"live/caiso/{kind}/{first:%Y}/{first:%Y%m%d}_{last:%Y%m%d}.zip"


def caiso_url(kind: str, first: date, last: date) -> str:
    query, version, run = OASIS_QUERY[kind]
    start = day_start("caiso", first)
    end = day_start("caiso", last + timedelta(days=1))
    return OASIS.format(query=query, version=version, run=run, nodes=",".join(CAISO_HUBS),
                        start=f"{start:%Y%m%dT%H:%M}-0000", end=f"{end:%Y%m%dT%H:%M}-0000")


def _spp_intervals(files: Files, day: date, partial: bool, workers: int = 4) -> pd.DataFrame:
    """The day's 288 five-minute files, used while SPP has not posted the day's single file."""
    import json
    from concurrent.futures import ThreadPoolExecutor
    listing = json.loads(_text(files.raw(spp_interval_list_url(day))))
    paths = sorted(item["path"] for item in listing if item.get("type") == "file")
    if not paths:
        raise NotPosted(f"SPP has no interval files for {day}")

    def one(path: str) -> pd.DataFrame:
        rel = f"live/spp/rt_interval/{day:%Y%m%d}/{path.rsplit('/', 1)[-1]}"
        return files.read(spp_file_url("rt", path), rel, lambda c: parse_spp(_text(c), "rt"))

    with ThreadPoolExecutor(max_workers=workers) as pool:
        parts = list(pool.map(one, paths))
    return _whole_day(pd.concat(parts, ignore_index=True), "spp", day, partial)


def fetch_day(market: str, kind: str, day: date, files: Files, partial: bool = False) -> tuple[pd.DataFrame, str]:
    """Hourly prices (zone, ts_utc, price) of one operating day, and which version they are:
    "first" for a series that is kept as first published.

    Raises NotPosted when the operator has not published the day, or not all of it.
    """
    def whole(rows: pd.DataFrame) -> pd.DataFrame:
        return _whole_day(rows, market, day, partial)

    rel = f"live/{market}/{kind}/{day:%Y}"
    if market == "nyiso":
        url = nyiso_url(kind, day)
        return files.read(url, f"{rel}/{url.rsplit('/', 1)[-1]}", lambda c: whole(parse_nyiso(_text(c), kind))), FIRST
    if market == "ercot":
        url = ercot_url(kind, day)
        return files.read(url, f"{rel}/{url.rsplit('/', 1)[-1]}", lambda c: whole(parse_ercot(_text(c), day, kind))), FIRST
    if market == "caiso":
        rows = fetch_caiso(kind, day, day, files)
        return whole(rows), FIRST
    if market == "spp":
        url = spp_day_url(kind, day)
        try:
            return files.read(url, f"{rel}/{url.rsplit('%2F', 1)[-1]}", lambda c: whole(parse_spp(_text(c), kind))), FIRST
        except NotPosted:
            if kind == "da":
                raise
            return _spp_intervals(files, day, partial), FIRST
    raise KeyError(market)


def fetch_ercot_year(year: int, files: Files) -> bytes:
    """ERCOT's yearly file of hourly day-ahead prices. The file of a year still under way grows
    every day, so it is fetched fresh and never kept."""
    import json
    listing = ercot.documents(json.loads(files.raw(ercot.LIST_URL.format(report=ercot.REPORTS["da"]))))
    if year not in listing:
        raise NotPosted(f"ERCOT lists no yearly day-ahead file for {year}")
    return files.raw(ercot.download_url(listing[year]))


def fetch_caiso(kind: str, first: date, last: date, files: Files) -> pd.DataFrame:
    """Interval prices for a run of operating days, at most OASIS_MAX_DAYS in one request."""
    if (last - first).days >= OASIS_MAX_DAYS:
        raise ValueError("too many days for one OASIS request")
    url = caiso_url(kind, first, last)
    return files.read(url, caiso_path(kind, first, last), lambda c: parse_caiso(c, kind), pause=OASIS_PAUSE)


def fetch_spp_month(kind: str, year: int, month: int, files: Files) -> pd.DataFrame:
    """Hourly prices for a closed month from SPP's monthly file."""
    url = spp_month_url(kind, year, month)
    return files.read(url, f"live/spp/{kind}_month/{url.rsplit('%2F', 1)[-1]}", lambda c: parse_spp_month(_text(c)))[
        ["zone", "ts_utc", "price"]]


def _runs(days: list[date], longest: int) -> list[list[date]]:
    """Consecutive days grouped into runs of at most `longest`."""
    out: list[list[date]] = []
    for day in sorted(days):
        if out and (day - out[-1][-1]).days == 1 and len(out[-1]) < longest:
            out[-1].append(day)
        else:
            out.append([day])
    return out


def fetch_days(market: str, kind: str, days: list[date], files: Files, settled_before: date, workers: int = 4):
    """Yield (day, hourly rows, version) for each wanted day the operator has posted, in date order.

    A day before `settled_before` is taken with whatever hours it has. A later day with a hole is
    treated as not posted yet and is left for the next run. A NYISO real-time day before
    `settled_before` that is in neither its daily file nor its monthly archive of hourly files is
    built from its 5-minute archive. An ERCOT day-ahead day before `settled_before` whose display
    page has no price table is read from ERCOT's yearly file of the same prices.
    """
    import threading
    from concurrent.futures import ThreadPoolExecutor
    days = sorted(days)
    if market == "caiso":
        for run in _runs(days, OASIS_MAX_DAYS):
            rows = fetch_caiso(kind, run[0], run[-1], files)
            for day in run:
                try:
                    yield day, _whole_day(rows, market, day, day < settled_before), FIRST
                except NotPosted:
                    continue
        return

    months: dict[tuple[int, int], object] = {}
    lock = threading.Lock()

    def month_file(day: date, closed: bool, intervals: bool = False):
        """The month's archive file, read once per run. None when the operator has none."""
        key = (day.year, day.month, intervals)
        with lock:
            if key not in months:
                try:
                    if market == "spp":
                        months[key] = fetch_spp_month(kind, day.year, day.month, files).assign(minutes=60)
                    else:
                        months[key] = fetch_nyiso_month("rt5m" if intervals else kind, day.year, day.month, files, closed)
                except NotPosted:
                    months[key] = None
            return months[key]

    def from_month(day: date):
        """SPP publishes hourly prices for a closed month in one file, and NYISO keeps its daily
        files for about ten days and then only inside a monthly zip."""
        month_end = (pd.Timestamp(day) + pd.offsets.MonthEnd(0)).date()
        closed = month_end < settled_before
        if market not in ("spp", "nyiso") or (market == "spp" and not closed):
            return None
        held = month_file(day, closed)
        if held is None:
            return None
        try:
            rows = held if market == "spp" else parse_nyiso_frame(held.get(day), kind)
            return _whole_day(rows, market, day, True)
        except NotPosted:
            return None

    def from_intervals(day: date):
        """A settled NYISO real-time day that no hourly file holds, built from the 5-minute archive."""
        if market != "nyiso" or kind != "rt" or day >= settled_before:
            return None
        month_end = (pd.Timestamp(day) + pd.offsets.MonthEnd(0)).date()
        held = month_file(day, month_end < settled_before, intervals=True)
        if held is None:
            return None
        try:
            return _whole_day(parse_nyiso_intervals(held.get(day)), market, day, True)
        except NotPosted:
            return None

    years: dict[tuple[int, int], object] = {}

    def from_year(day: date):
        """A settled ERCOT day-ahead day from the yearly file. ERCOT's display page for the
        fall-back day of 2026 is blank, and the yearly file has all 25 of its hours."""
        if market != "ercot" or kind != "da" or day >= settled_before:
            return None
        with lock:
            if (day.year, 0) not in years:
                try:
                    years[(day.year, 0)] = fetch_ercot_year(day.year, files)
                except NotPosted:
                    years[(day.year, 0)] = None
            content = years[(day.year, 0)]
            if content is None:
                return None
            if (day.year, day.month) not in years:
                held = ercot.parse_year(content, "da", months=[day.month]).get(day.month)
                years[(day.year, day.month)] = None if held is None else _rows(held["zone"], held["ts_utc"], held["lbmp"], 60)
            held = years[(day.year, day.month)]
        if held is None:
            return None
        try:
            return _whole_day(held, market, day, True)
        except NotPosted:
            return None

    def one(day: date):
        if market == "spp":
            rows = from_month(day)
            if rows is not None:
                return day, rows, FIRST
        try:
            rows, version = fetch_day(market, kind, day, files, partial=day < settled_before)
        except NotPosted:
            rows, version = (from_month(day) if market == "nyiso" else from_year(day)), FIRST
            if rows is None:
                rows, version = from_intervals(day), INTERVALS
            if rows is None:
                return None
        return day, rows, version

    # month files are shared between days, so SPP goes one day at a time
    with ThreadPoolExecutor(max_workers=1 if market == "spp" else workers) as pool:
        for item in pool.map(one, days):
            if item is not None:
                yield item


def fetch_nyiso_month(kind: str, year: int, month: int, files: Files, closed: bool) -> dict[date, pd.DataFrame]:
    """NYISO's monthly zip of daily files, by day. The zip of a month still under way grows every
    day, so it is fetched fresh and never kept. `kind` is "da", "rt" for the hourly real-time
    files, or "rt5m" for the 5-minute ones."""
    dataset = {"da": "da", "rt": "rth", "rt5m": "rt5m"}[kind]
    url = nyiso.month_url(dataset, year, month)

    def parse(content: bytes) -> dict[date, pd.DataFrame]:
        try:
            members = nyiso.read_month_zip(content)
        except zipfile.BadZipFile:
            raise NotPosted(f"{url} is not a zip file") from None
        return {datetime.strptime(name[:8], "%Y%m%d").date(): frame for name, frame in members}

    if closed:
        return files.read(url, f"live/nyiso/{kind}_month/{url.rsplit('/', 1)[-1]}", parse)
    return parse(files.raw(url))
