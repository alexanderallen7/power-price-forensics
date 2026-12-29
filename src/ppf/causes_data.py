"""The tables behind "why prices spiked" (docs/plan.md, section 10), built from the operators' files.

For each market two tables come out. One holds the congestion part of the price at every location in
each interval a fit may use. The other holds the cost of every line at its limit in those intervals.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import zipfile
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import clean, config, pairing, store
from .ingest import caiso_causes, daily, eia930, ercot, ercot_past, ercot_years, nyiso_causes, spp_causes

FIRST_MONTH = (2020, 10)            # 90 days before the first day explained
LAST_DATA_DAY = date(2026, 12, 27)  # the last day read, so the study does not move as files grow
STORED_FROM, STORED_TO = (2020, 12), (2025, 12)     # 5-minute prices the study's own store already holds
KEYS = ["line", "ptid", "contingency"]
SEP = " | "


def month_range(first: tuple[int, int], last: tuple[int, int]) -> list[tuple[int, int]]:
    out, (y, m) = [], first
    while (y, m) <= last:
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def months() -> list[tuple[int, int]]:
    return month_range(FIRST_MONTH, (LAST_DATA_DAY.year, LAST_DATA_DAY.month))


def _through(y: int, m: int) -> date | None:
    last = (pd.Timestamp(y, m, 1) + pd.offsets.MonthEnd(0)).date()
    return LAST_DATA_DAY if last > LAST_DATA_DAY else None


# ---------------------------------------------------------------------------------------------
# New York
# ---------------------------------------------------------------------------------------------

def nyiso_jobs() -> list[tuple[str, int, int]]:
    """Every file month the study reads, leaving out prices the study's own store already holds."""
    return [(d, y, m) for d in nyiso_causes.DATASETS for y, m in months()
            if d != "prices" or not STORED_FROM <= (y, m) <= STORED_TO]


def ingest_nyiso(cache, workers: int = 4, log=print) -> None:
    from concurrent.futures import ThreadPoolExecutor
    jobs = [(nyiso_causes.month_url(d, y, m), nyiso_causes.raw_path(d, y, m, _through(y, m))) for d, y, m in nyiso_jobs()]
    todo = [j for j in jobs if not cache.has(j[1])]
    log(f"nyiso: {len(jobs)} files wanted, {len(todo)} to download")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(lambda j: cache.get(*j), todo))


def _parse_nyiso(job: tuple[str, int, int]) -> tuple[tuple[str, int, int], int]:
    dataset, y, m = job
    path = config.RAW / nyiso_causes.raw_path(dataset, y, m, _through(y, m))
    df = nyiso_causes.parse_month(dataset, path.read_bytes())
    stamp = {"lines": "run_utc", "reserve_prices": "run_utc", "line_outages": "out_utc"}.get(dataset, "ts_utc")
    if _through(y, m):
        end = pd.Timestamp(LAST_DATA_DAY + pd.Timedelta(days=1), tz=config.NYISO_TZ).tz_convert("UTC")
        df = df[df[stamp] < end].reset_index(drop=True)
    store.write_partition("nyiso", STORE_NAME[dataset], y, m, df)
    return job, len(df)


STORE_NAME = {"lines": "lines", "line_outages": "line_outages", "events_log": "events_log", "messages": "messages",
              "reserve_prices": "reserve_prices", "flows": "flows", "prices": "rt5m_more"}
STORED = {"nyiso": tuple(STORE_NAME.values()), "spp": ("lines_hourly", "lines_hourly_day"), "caiso": ("lines",),
          "ercot": ("rt15_more", *ercot_years.SERIES, "lines", "run_prices", "wind", "solar", "plants_out")}      # what this module writes to the store


def parse_nyiso(workers: int = 6, log=print) -> None:
    """Parse the months not in the store yet. A partition is made again when its source file changed."""
    marks = config.LAKE / "causes_manifest.json"
    held = json.loads(marks.read_text()) if marks.exists() else {}
    todo, now = [], {}
    for dataset, y, m in nyiso_jobs():
        path = config.RAW / nyiso_causes.raw_path(dataset, y, m, _through(y, m))
        key = f"nyiso/{STORE_NAME[dataset]}/{y:04d}{m:02d}"
        now[key] = hashlib.sha256(path.read_bytes()).hexdigest()
        if held.get(key) != now[key] or not store.partition_path("nyiso", STORE_NAME[dataset], y, m).exists():
            todo.append((dataset, y, m))
    log(f"nyiso: {len(todo)} file months to parse")
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for _ in pool.map(_parse_nyiso, todo, chunksize=4):
            pass
    marks.write_text(json.dumps({**held, **now}, indent=1, sort_keys=True))


def nyiso_prices() -> pd.DataFrame:
    """Every 5-minute zonal price with its parts, extra dispatches included, in the study's shape."""
    cols = "ts_utc, zone, lbmp, losses, congestion, interval_min, off_grid"
    zones = ", ".join(f"'{z}'" for z in config.NYISO_ZONES)
    parts = [store.read("nyiso", name, cols, where=f"zone IN ({zones})") for name in ("rt5m", "rt5m_more")]
    out = pd.concat(parts, ignore_index=True).drop_duplicates(["zone", "ts_utc", "off_grid"], keep="last")
    return out.sort_values(["ts_utc", "off_grid", "zone"], kind="stable").reset_index(drop=True)


def with_start(prices: pd.DataFrame) -> pd.DataFrame:
    """The on-grid prices with the moment each one began. NYISO stamps a price when its interval ends. An extra dispatch
    ends the interval before it early, so the next price begins less than five minutes before its own stamp. A price that
    an extra dispatch had already set began with that dispatch."""
    rows = prices.assign(zone=prices["zone"].astype(str), end=prices["ts_utc"] + pd.to_timedelta(prices["interval_min"], unit="min"))
    rows = rows.sort_values(["zone", "end"], kind="stable").reset_index(drop=True)
    last = lambda values: np.append(values[:1], values[:-1])                # the row before's        # noqa: E731
    end, zone, price, extra = rows["end"].dt.tz_convert(None).to_numpy(), rows["zone"].to_numpy(), rows["lbmp"].to_numpy(), rows["off_grid"].to_numpy(dtype=bool)
    follows = (zone == last(zone)) & (np.arange(len(rows)) > 0) & (last(end) > end - np.timedelta64(5, "m"))
    began = np.where(follows, last(end), end - np.timedelta64(5, "m"))
    held = follows & last(extra) & (price == last(price))
    while held.any():                   # one extra dispatch can follow another
        earlier = np.where(held, last(began), began)
        if (earlier == began).all():
            break
        began = earlier
    rows["began_utc"] = pd.DatetimeIndex(began).tz_localize("UTC")
    return rows[~extra].drop(columns="end").sort_values(["ts_utc", "zone"], kind="stable").reset_index(drop=True)


def hourly_reserve(rows: pd.DataFrame) -> pd.DataFrame:
    """New York's reserve price by hour. Its file is stamped like the price file, when each interval ends, so a row counts
    for the minutes since the row before it, or since the hour began."""
    rows = rows.sort_values("run_utc", kind="stable")
    ends = pd.DatetimeIndex(rows["run_utc"])
    hour = (ends - pd.Timedelta(nanoseconds=1)).floor("h")
    since = rows["run_utc"].diff().fillna(pd.Timedelta(minutes=5)).dt.total_seconds().to_numpy()
    held = np.minimum(since, (ends - hour).total_seconds().to_numpy())
    sums = pd.DataFrame({"ts_utc": hour, "held": held, "worth": held * rows["price"].to_numpy()}).groupby("ts_utc").sum()
    return (sums["worth"] / sums["held"]).rename("reserve").reset_index()


def label(rows: pd.DataFrame) -> pd.Series:
    """One name per constraint: the line, NYISO's number for it and what it is protected against."""
    return rows["line"] + SEP + rows["ptid"].astype(str) + SEP + rows["contingency"]


def pair_nyiso(prices: pd.DataFrame, lines: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Returns congestion by interval and zone, line costs by interval, and how each interval was paired.

    Prices are pivoted at the stamp NYISO posts, which is the end of the interval. What comes back is
    keyed on the start, like everything else in the project, and holds on-grid intervals only.
    """
    end = prices["ts_utc"] + pd.to_timedelta(prices["interval_min"], unit="min")
    wide = {c: prices.assign(end=end).pivot(index="end", columns="zone", values=c) for c in ("lbmp", "losses", "congestion")}
    same = np.logical_and.reduce([(p == p.shift(1)).all(axis=1).to_numpy() for p in wide.values()])
    congestion = wide["congestion"]
    stamps = congestion.index
    lines = lines.assign(constraint=label(lines))
    twice = pairing.double_runs(lines, KEYS)
    paired = pairing.pair(pd.DatetimeIndex(lines["run_utc"]), stamps, pd.Series(same, index=stamps),
                          congestion.abs().max(axis=1))
    paired.loc[paired["run"].isin(twice), "how"] = "two runs in one"
    paired = paired[pairing.on_grid(stamps)]
    paired.index = paired.index - pd.Timedelta(minutes=5)
    paired.index.name = "ts_utc"
    congestion = congestion[pairing.on_grid(stamps)]
    congestion.index = paired.index
    usable = paired["how"].isin(pairing.USABLE)
    runs = paired.loc[usable & paired["run"].notna(), "run"].rename("run_utc").reset_index()
    costs = runs.merge(lines[["run_utc", "constraint", "cost"]], on="run_utc", how="inner")
    costs = costs.loc[costs["cost"] != 0, ["ts_utc", "constraint", "cost"]].reset_index(drop=True)
    return congestion[usable.to_numpy()], costs, paired.reset_index()


LONGEST_ROW = 15                    # minutes one row may stand for before its hour is left out, as in section 7


def hourly_parts(prices: pd.DataFrame) -> pd.DataFrame:
    """Hourly price parts from 5-minute rows. Each row counts for the time since the row before it, extra
    dispatches included, which is how NYISO's own hourly price comes out (the check is in section 7)."""
    rows = prices.assign(end=prices["ts_utc"] + pd.to_timedelta(prices["interval_min"], unit="min"))
    wide = {c: rows.pivot(index="end", columns="zone", values=c) for c in ("lbmp", "losses", "congestion")}
    ends = wide["lbmp"].index
    span = ends.to_series().diff().dt.total_seconds().to_numpy() / 60
    start = ends.to_series().shift(1)
    hour = (ends - pd.Timedelta(nanoseconds=1)).floor("h")
    # a row that follows a gap stands only for the part of it inside its own hour
    into = (ends - hour).total_seconds().to_numpy() / 60
    minutes = np.where(np.isnan(span) | (start.to_numpy() < hour.to_numpy()), into, span)
    held = pd.Series(minutes, index=hour).groupby(level=0).agg(["sum", "max"])
    whole = held.index[(held["sum"].round(6) == 60) & (held["max"] <= LONGEST_ROW)]
    out = {}
    for name, w in wide.items():
        total = w.mul(minutes, axis=0).groupby(hour).sum(min_count=1) / 60
        out[name] = total.loc[total.index.isin(whole)].stack()
    tidy = pd.DataFrame(out).rename_axis(["ts_utc", "zone"]).reset_index()
    tidy["energy"] = tidy["lbmp"] - tidy["losses"] - tidy["congestion"]
    tidy["shared"] = tidy["energy"] + tidy["losses"]
    return tidy.rename(columns={"lbmp": "price"})[["zone", "ts_utc", "price", "energy", "losses", "shared", "congestion"]]


def nyiso_conditions() -> pd.DataFrame:
    """Hourly inputs of the checks in Q15 for New York."""
    hourly = lambda df, col: df.groupby(df.iloc[:, 0].dt.floor("h"))[col].mean()
    out = hourly_reserve(store.read("nyiso", "reserve_prices", "run_utc, price")).set_index("ts_utc")
    out = out.join(hourly(store.read("nyiso", "flows", "ts_utc, imports"), "imports"), how="outer")
    load = store.read("nyiso", "load")
    state = load.groupby("ts_utc")["load_mw"].agg(["sum", "size"])
    ahead = store.read("nyiso", "loadfc", where="zone = 'NYISO'")
    day = clean.local_parts(ahead["ts_utc"], config.NYISO_TZ)["local_date"].to_numpy()
    ahead = ahead[pd.to_datetime(ahead["file_date"]).to_numpy() == day - np.timedelta64(1, "D")]
    out = out.join(state.loc[state["size"] == len(config.NYISO_ZONES), "sum"].rename("load"), how="outer")
    out = out.join(ahead.set_index("ts_utc")["forecast_mw"].rename("load_forecast"), how="outer")
    out["demand_miss"] = 100 * (out["load"] / out["load_forecast"] - 1)
    return out.rename_axis("ts_utc").reset_index()


def build_nyiso(log=print) -> None:
    store.write_table("causes_nyiso_conditions", nyiso_conditions())
    prices, lines = nyiso_prices(), store.read("nyiso", "lines")
    parts = hourly_parts(prices)
    store.write_table("causes_nyiso_parts", parts)
    log(f"nyiso: {len(parts):,} zone-hours of price parts")
    congestion, costs, paired = pair_nyiso(prices, lines)
    store.write_table("causes_nyiso_congestion", congestion[config.NYISO_ZONE_ORDER].reset_index())
    store.write_table("causes_nyiso_costs", costs)
    store.write_table("causes_nyiso_paired", paired)
    log(f"nyiso: {len(paired):,} intervals, {len(congestion):,} usable, {len(costs):,} line costs, "
        f"{costs['constraint'].nunique():,} constraints")
    log(paired["how"].value_counts().to_string())


# ---------------------------------------------------------------------------------------------
# SPP
# ---------------------------------------------------------------------------------------------

SPP_LISTED = date(2026, 12, 28)     # the day SPP's list of repriced intervals was read


def ingest_spp(cache, workers: int = 4, log=print) -> list[str]:
    missing = spp_causes.ingest(cache, LAST_DATA_DAY, workers, log)
    spp_causes.reprice_names(cache, SPP_LISTED)
    for day in spp_open_days():
        url = daily.spp_day_url("rt", day)
        rel = f"live/spp/rt/{day:%Y}/{url.rsplit('%2F', 1)[-1]}"
        if not cache.has(rel) and not (config.RAW / f"live/spp/rt_interval/{day:%Y%m%d}").exists():
            try:
                cache.get(url, rel)
            except RuntimeError as exc:
                missing.append(f"{rel}: {str(exc)[:60]}")
    return missing


def spp_open_days() -> list[date]:
    """Days of the last month, for which SPP has not posted its monthly price file."""
    return [LAST_DATA_DAY.replace(day=n) for n in range(1, LAST_DATA_DAY.day + 1)]


def _central_month(ts: pd.Series) -> pd.Series:
    return ts.dt.tz_convert(spp_causes.TZ).dt.strftime("%Y%m")


def _parse_spp_lines(path_text: str) -> str:
    """One file of line costs to hourly rows, written by Central month. Read in pieces: a year is 500 MB."""
    path = config.RAW / path_text
    need = {"GMTIntervalEnd", "Constraint Name", "Shadow Price", "Monitored Facility", "Contingent Facility", "Interconnect"}
    pieces = []
    if path.suffix == ".zip":
        with zipfile.ZipFile(path) as z, z.open(spp_causes.only_file(z)) as handle:
            for piece in pd.read_csv(handle, usecols=lambda c: c.strip() in need, chunksize=400_000):
                piece.columns = [c.strip() for c in piece.columns]
                pieces.append(spp_causes.parse_lines(piece))
    else:
        raw = pd.read_csv(path, usecols=lambda c: c.strip() in need)
        raw.columns = [c.strip() for c in raw.columns]
        pieces.append(spp_causes.parse_lines(raw))
    rows = pd.concat(pieces, ignore_index=True)
    # an interval cut in two by the pieces appears in both
    rows = (rows.assign(size=rows["cost"].abs()).sort_values(["ts_utc", "name", "size"], kind="stable")
            .drop_duplicates(["ts_utc", "name"], keep="last").drop(columns="size"))
    hourly = spp_causes.hourly_lines(rows)
    if path.suffix == ".zip":
        for month, part in hourly.groupby(_central_month(hourly["ts_utc"])):
            store.write_partition("spp", "lines_hourly", int(month[:4]), int(month[4:]), part)
    else:
        folder = config.LAKE / "spp" / "lines_hourly_day"
        folder.mkdir(parents=True, exist_ok=True)
        hourly.to_parquet(folder / f"{path.stem}.parquet", index=False)
    return path_text


def parse_spp(workers: int = 2, log=print) -> None:
    """Parse the line-cost files not in the store yet, a few at a time: each year needs about 1.5 GB."""
    marks = config.LAKE / "causes_manifest.json"
    held = json.loads(marks.read_text()) if marks.exists() else {}
    folder = config.RAW / "spp" / "lines"
    todo, now = [], {}
    for path in sorted(folder.glob("*.zip")) + sorted(folder.glob("*/*.csv")):
        rel = path.relative_to(config.RAW).as_posix()
        now[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
        if held.get(rel) != now[rel]:
            todo.append(rel)
    log(f"spp: {len(todo)} files of line costs to parse")
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for rel in pool.map(_parse_spp_lines, todo):
            held[rel] = now[rel]
            marks.write_text(json.dumps(held, indent=1, sort_keys=True))
            log(f"  {rel}")


def _spp_states(path_text: str) -> pd.DataFrame:
    """One file's line costs in the window the study explains, with SPP's mark on each."""
    from .causes import FIRST_DAY, LAST_DAY
    path, need = config.RAW / path_text, {"GMTIntervalEnd", "Constraint Name", "Constraint Type", "State", "Shadow Price", "BAA", "Interconnect"}
    wanted = {"usecols": lambda c: c.strip() in need, "chunksize": 400_000}
    pieces = []
    with contextlib.ExitStack() as stack:
        source = path
        if path.suffix == ".zip":
            z = stack.enter_context(zipfile.ZipFile(path))
            source = stack.enter_context(z.open(spp_causes.only_file(z)))
        for piece in pd.read_csv(source, **wanted):
            piece.columns = [c.strip() for c in piece.columns]
            pieces.append(spp_causes.by_state(piece))
    rows = pd.concat(pieces, ignore_index=True)
    first, after = FIRST_DAY.tz_localize(spp_causes.TZ), (LAST_DAY + pd.Timedelta(days=1)).tz_localize(spp_causes.TZ)
    return rows[(rows["ts_utc"] >= first) & (rows["ts_utc"] < after)]


def spp_states(workers: int = 3, log=print) -> None:
    """How many of SPP's line costs, and how many dollars of them, fall on lines over their limit. SPP sets such a cost by rule."""
    folder = config.RAW / "spp" / "lines"
    files = [p.relative_to(config.RAW).as_posix() for p in sorted(folder.glob("*.zip"))]        # the days not in a zip yet are after the window
    with ProcessPoolExecutor(max_workers=workers) as pool:
        rows = pd.concat(pool.map(_spp_states, files), ignore_index=True)
    rows = rows.sort_values(["ts_utc", "name", "cost"], kind="stable").drop_duplicates(["ts_utc", "name"], keep="last")
    table = rows.groupby(["state", "kind"], as_index=False).agg(rows=("cost", "size"), dollars=("cost", "sum"), most=("cost", "max"))
    store.write_table("causes_spp_states", table)
    log(f"spp: {int(table['rows'].sum()):,} line costs added up by state")


def _yearly_and_daily(series: str, wanted) -> list[tuple[str, str]]:
    """(name, text) of every file of a series the study reads, from the yearly zips and the single files."""
    out = []
    for path in sorted((config.RAW / "spp" / series).glob("*.zip")):
        with zipfile.ZipFile(path) as z:
            for name in sorted(z.namelist()):
                if wanted(name):
                    out.append((name.rsplit("/", 1)[-1], z.read(name).decode("utf-8-sig")))
    for path in sorted((config.RAW / "spp" / series).glob("*/*.csv")):
        out.append((path.name, path.read_text(encoding="utf-8-sig")))
    return out


def _stamp(name: str) -> date:
    """The day in a file's name. Some sit in folders whose names are dates too."""
    digits = "".join(c for c in name.rsplit("/", 1)[-1] if c.isdigit())[:8]
    return date(int(digits[:4]), int(digits[4:6]), int(digits[6:8]))


def spp_conditions() -> pd.DataFrame:
    """Hourly inputs of the checks in Q15, one column each, as megawatts or dollars."""
    morning = f"{spp_causes.FORECAST_HOUR:02d}00.csv"
    first = date(*FIRST_MONTH, 1) - timedelta(days=1)
    near = lambda name: name.endswith(morning) and first <= _stamp(name) <= LAST_DATA_DAY
    reserves = []
    for path in sorted((config.RAW / "spp" / "reserves").glob("*.zip")):
        with zipfile.ZipFile(path) as z, z.open(spp_causes.only_file(z)) as handle:
            raw = pd.read_csv(handle, dtype={"Reserve Zone": str})
        raw.columns = [c.strip() for c in raw.columns]
        reserves.append(spp_causes.parse_reserves(raw))
    for path in sorted((config.RAW / "spp" / "reserves").glob("*/*.csv")):
        reserves.append(spp_causes.parse_reserves(spp_causes._frame(path.read_text(encoding="utf-8-sig"), dtype={"Reserve Zone": str})))
    reserve = pd.concat(reserves).drop_duplicates("ts_utc", keep="last")
    out = reserve.groupby(reserve["ts_utc"].dt.floor("h"))["price"].mean().rename("reserve").to_frame()

    # the forecast for a day is the one posted the morning before. The actual is the latest one posted
    ahead, actual, green = [], [], []
    tz = spp_causes.TZ
    for name, text in _yearly_and_daily("load", near):
        rows, posted = spp_causes.parse_load(text), _stamp(name)
        local = rows["ts_utc"].dt.tz_convert(tz).dt.date
        ahead.append(rows.loc[local == posted + timedelta(days=1), ["ts_utc", "forecast"]])
        actual.append(rows.loc[rows["actual"].notna(), ["ts_utc", "actual"]].assign(posted=pd.Timestamp(posted)))
    for name, text in _yearly_and_daily("renewables", near):
        rows, posted = spp_causes.parse_renewables(text), _stamp(name)
        local = rows["ts_utc"].dt.tz_convert(tz).dt.date
        green.append(rows.loc[local == posted + timedelta(days=1), ["ts_utc", "forecast"]])
    load = pd.concat(actual).sort_values(["ts_utc", "posted"], kind="stable").drop_duplicates("ts_utc", keep="last").set_index("ts_utc")["actual"]
    forecast = pd.concat(ahead).drop_duplicates("ts_utc", keep="last").set_index("ts_utc")["forecast"]
    out = out.join(load.rename("load"), how="outer").join(forecast.rename("load_forecast"), how="outer")
    out["demand_miss"] = 100 * (out["load"] / out["load_forecast"] - 1)

    mix = pd.concat([spp_causes.parse_mix(p.read_text(encoding="utf-8-sig")) for p in sorted((config.RAW / "spp" / "mix").glob("*.csv"))])
    made = mix.groupby("ts_utc")["renewables"].mean()
    wind = pd.concat(green).drop_duplicates("ts_utc", keep="last").set_index("ts_utc")["forecast"]
    out = out.join(made.rename("renewables"), how="outer").join(wind.rename("renewables_forecast"), how="outer")
    out["renewable_miss"] = out["renewables"] - out["renewables_forecast"]

    plants = []
    for name, text in _yearly_and_daily("outages", lambda n: n.endswith(".csv") and first <= _stamp(n) <= LAST_DATA_DAY):
        rows, posted = spp_causes.parse_outages(text), _stamp(name)
        plants.append(rows.assign(posted=pd.Timestamp(posted)))
    plants = pd.concat(plants).sort_values(["ts_utc", "posted"], kind="stable").drop_duplicates("ts_utc", keep="last")
    out = out.join(plants.set_index("ts_utc")["out"].rename("plants_out"), how="outer")
    flows = pd.concat([spp_causes.parse_ties(p.read_text(encoding="utf-8-sig")) for p in sorted((config.RAW / "spp" / "ties").glob("*.csv"))])
    out = out.join(flows.groupby("ts_utc")["imports"].mean(), how="outer")
    edge = [pd.Timestamp(d, tz=tz).tz_convert("UTC") for d in (date(*FIRST_MONTH, 1), LAST_DATA_DAY + timedelta(days=1))]
    return out[(out.index >= edge[0]) & (out.index < edge[1])].rename_axis("ts_utc").reset_index()


def spp_parts() -> pd.DataFrame:
    """Hourly price parts at the two hubs: SPP's monthly files, and its daily files for the open month."""
    files = sorted((config.RAW / "spp/archive/rt").glob("*.csv")) + sorted((config.RAW / "live/spp/rt_month").glob("*.csv"))
    first = f"{FIRST_MONTH[0]}{FIRST_MONTH[1]:02d}"
    months = [spp_causes.parse_parts_month(p.read_text(encoding="utf-8-sig")) for p in files if first <= p.stem[-6:] <= "202611"]
    days = []
    for day in spp_open_days():
        single = config.RAW / f"live/spp/rt/{day:%Y}/RTBM-LMP-DAILY-SL-{day:%Y%m%d}.csv"
        many = sorted((config.RAW / f"live/spp/rt_interval/{day:%Y%m%d}").glob("*.csv"))
        for path in [single] if single.exists() else many:
            days.append(spp_causes.parse_parts_day(path.read_text(encoding="utf-8-sig")))
    five = pd.concat(days, ignore_index=True).drop_duplicates(["zone", "ts_utc"], keep="last")
    five["hour"] = five["ts_utc"].dt.floor("h")
    g = five.groupby(["zone", "hour"])
    hourly = g[["price", "energy", "losses", "congestion"]].mean()[g.size() == 12].reset_index().rename(columns={"hour": "ts_utc"})
    out = pd.concat(months + [hourly], ignore_index=True).drop_duplicates(["zone", "ts_utc"], keep="first")
    out["shared"] = out["energy"] + out["losses"]
    return out.sort_values(["zone", "ts_utc"]).reset_index(drop=True)


def spp_labels(costs: pd.DataFrame) -> pd.Series:
    """One label per SPP constraint: the line, SPP's name for the constraint and what it is protected against."""
    # SPP spells a few constraints' lines more than one way. The spelling used most stands for all.
    texts = costs.groupby(["name", "facility", "contingency"], as_index=False)["n"].sum().sort_values(["name", "n"], kind="stable")
    texts = texts.drop_duplicates("name", keep="last").set_index("name")
    line = np.where(texts["facility"] == spp_causes.MANY, texts.index + " (several lines)", texts["facility"])
    return pd.Series(line, index=texts.index, dtype=object) + SEP + texts.index + ": " + texts["contingency"]


def spp_hourly() -> tuple[pd.DataFrame, pd.Series]:
    """SPP's hourly line costs as its files name them, and how many of each hour's twelve intervals the files cover.
    The monthly tables end with SPP's last yearly file, and each day since is in a file of its own."""
    rows = [store.read("spp", "lines_hourly")]
    rows += [store._utc_ns(pd.read_parquet(p)) for p in sorted((config.LAKE / "spp" / "lines_hourly_day").glob("*.parquet"))]
    rows = pd.concat(rows, ignore_index=True)
    return rows[rows["name"] != ""], rows[rows["name"] == ""].groupby("ts_utc")["n"].sum()


def spp_lines() -> tuple[pd.DataFrame, pd.Series]:
    """Hourly line costs with one label per constraint, and how many of each hour's twelve intervals
    the line file covers."""
    costs, covered = spp_hourly()
    return costs.assign(constraint=costs["name"].map(spp_labels(costs)))[["ts_utc", "constraint", "cost"]], covered


def build_spp(log=print) -> None:
    names = json.loads((config.RAW / f"spp/reprice_list/{SPP_LISTED:%Y%m%d}.json").read_bytes())
    store.write_table("causes_spp_conditions", spp_conditions())
    parts = spp_parts()
    store.write_table("causes_spp_parts", parts)
    costs, covered = spp_lines()
    congestion = parts.pivot(index="ts_utc", columns="zone", values="congestion").sort_index()
    hours = pd.date_range(congestion.index.min(), congestion.index.max(), freq="h")
    paired = pd.DataFrame({"ts_utc": hours, "how": "exact"})
    paired.loc[~hours.isin(covered.index[covered == 12]), "how"] = "no costs listed"
    paired.loc[hours.isin(spp_causes.repriced([n["name"] for n in names])), "how"] = "repriced"
    paired.loc[~hours.isin(congestion.dropna().index), "how"] = "no price"
    usable = pd.DatetimeIndex(paired.loc[paired["how"] == "exact", "ts_utc"])
    costs = costs[costs["ts_utc"].isin(usable)].reset_index(drop=True)
    store.write_table("causes_spp_congestion", congestion.loc[usable, ["South Hub", "North Hub"]].rename_axis("ts_utc").reset_index())
    store.write_table("causes_spp_costs", costs)
    store.write_table("causes_spp_paired", paired)
    log(f"spp: {len(paired):,} hours, {len(usable):,} usable, {len(costs):,} line costs, {costs['constraint'].nunique():,} constraints")
    log(paired["how"].value_counts().to_string())


# ---------------------------------------------------------------------------------------------
# California
# ---------------------------------------------------------------------------------------------

def _caiso_file(series: str, y: int, m: int):
    return config.RAW / caiso_causes.month_path(series, y, m, _through(y, m))


def caiso_outage_days() -> list[date]:
    """The days whose lists of plants on outage the checks look at: for each of the biggest events, the 30 days
    before its peak are compared as ordinary days, and each of those looks back 30 days itself."""
    from . import causes, causes_study, checks
    events = causes.find("caiso", causes_study.hourly("caiso")).table.head(causes.LIST_SIZE)
    peaks = clean.local_parts(events["peak_utc"], caiso_causes.TZ)["local_date"]
    return sorted({(day - pd.Timedelta(days=n)).date() for day in peaks for n in range(2 * checks.DAYS + 1)})


def ingest_caiso(cache, log=print) -> list[str]:
    """Line costs and conditions for every month, the hub prices of the days the study has not read yet, and the
    lists of plants on outage for the days the biggest events need."""
    missing = caiso_causes.ingest(cache, months(), LAST_DATA_DAY, tuple(s for s in caiso_causes.SERIES if s != "prices"), log)
    missing += caiso_causes.ingest(cache, months()[-1:], LAST_DATA_DAY, ("prices",), log)
    return missing + caiso_causes.ingest_plants(cache, caiso_outage_days(), log=log)


def _parse_caiso(job: tuple[int, int]) -> tuple[int, int]:
    """A month of both reports on line costs, as one table."""
    rows = pd.concat([caiso_causes.parse_lines(_caiso_file(s, *job).read_bytes()) for s in caiso_causes.LINES], ignore_index=True)
    store.write_partition("caiso", "lines", *job, rows.sort_values(["ts_utc", "line", "contingency"], kind="stable").reset_index(drop=True))
    return job


def parse_caiso(workers: int = 6, log=print) -> None:
    """Parse the months not in the store yet, or whose files changed."""
    marks = config.LAKE / "causes_manifest.json"
    held = json.loads(marks.read_text()) if marks.exists() else {}
    todo, now = [], {}
    for y, m in months():
        key = f"caiso/lines/{y:04d}{m:02d}"
        now[key] = hashlib.sha256(b"".join(_caiso_file(s, y, m).read_bytes() for s in caiso_causes.LINES)).hexdigest()
        if held.get(key) != now[key] or not store.partition_path("caiso", "lines", y, m).exists():
            todo.append((y, m))
    log(f"caiso: {len(todo)} months of line costs to parse")
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for _ in pool.map(_parse_caiso, todo):
            pass
    marks.write_text(json.dumps({**held, **now}, indent=1, sort_keys=True))


CAISO_PARTS = ["energy", "losses", "congestion", "greenhouse"]


def caiso_eia() -> pd.DataFrame:
    """5-minute hub prices with their parts from EIA's copy, through its last day. It has no column for greenhouse
    costs, which were zero until May 2026."""
    from . import compare, extend
    rows = compare.read_ordered("caiso", "eia_rt_5min_zones", "ts_utc, zone, lbmp, energy, losses, congestion")
    rows = clean.drop_duplicates(rows, ["zone", "ts_utc"]).rename(columns={"lbmp": "price"}).assign(greenhouse=0.0)
    day = clean.local_parts(rows["ts_utc"], caiso_causes.TZ)["local_date"]
    return rows[(day <= pd.Timestamp(extend.EIA_LAST_DAY)).to_numpy()].dropna(subset=["price", *CAISO_PARTS]).reset_index(drop=True)


def caiso_oasis(workers: int = 6) -> pd.DataFrame:
    """The same from the OASIS files the study's own prices were read from, and one more for the last days."""
    files = sorted((config.RAW / "live/caiso/rt").glob("*/*.zip")) + [_caiso_file("prices", LAST_DATA_DAY.year, LAST_DATA_DAY.month)]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        rows = pd.concat(list(pool.map(_caiso_prices_of, files)), ignore_index=True)
    end = pd.Timestamp(LAST_DATA_DAY + timedelta(days=1), tz=caiso_causes.TZ).tz_convert("UTC")
    return rows[rows["ts_utc"] < end].dropna().drop_duplicates(["zone", "ts_utc"], keep="last").reset_index(drop=True)


def _caiso_prices_of(path) -> pd.DataFrame:
    return caiso_causes.parse_prices(path.read_bytes())


def caiso_hours(eia: pd.DataFrame, oasis: pd.DataFrame) -> pd.DataFrame:
    """Hourly price parts, each the mean of its 5-minute values. An hour comes from EIA's copy when that holds at least
    half of it, as the study's hourly price does, and from OASIS when it does not. `energy` takes in greenhouse
    costs, because both are the same at every hub."""
    def hourly(rows: pd.DataFrame) -> pd.DataFrame:
        g = rows.groupby([rows["zone"], rows["ts_utc"].dt.floor("h")])
        return g[["price", *CAISO_PARTS]].mean()[g.size() >= 6]
    first, second = hourly(eia), hourly(oasis)
    out = pd.concat([first, second[~second.index.isin(first.index)]]).sort_index().reset_index()
    out["energy"] += out.pop("greenhouse")
    out["shared"] = out["energy"] + out["losses"]
    return out[["zone", "ts_utc", "price", "energy", "losses", "shared", "congestion"]]


def pair_caiso(prices: pd.DataFrame, lines: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Returns congestion by interval and hub, line costs by interval, the costs of limits at the ties, and which
    intervals can be used. Prices and costs carry the same stamp, so nothing has to be matched. A limit at a tie
    is kept apart: the tariff puts its cost in the price at the tie."""
    congestion = prices.pivot(index="ts_utc", columns="zone", values="congestion").sort_index()
    stamps = pd.date_range(congestion.index.min(), congestion.index.max(), freq="5min").as_unit("ns")
    tie = lines["line"].map({n: caiso_causes.is_tie_limit(n) for n in lines["line"].unique()}).to_numpy(dtype=bool)
    costs = lines[~tie].assign(constraint=lines["line"] + SEP + lines["contingency"])[["ts_utc", "constraint", "cost"]]
    whole = congestion.dropna()
    flat = whole.index[(whole.abs() < pairing.NO_COST).all(axis=1)]
    paired = pd.DataFrame({"ts_utc": stamps, "how": "no costs listed"})
    paired.loc[stamps.isin(flat), "how"] = "nothing binding"
    paired.loc[stamps.isin(costs["ts_utc"]), "how"] = "exact"
    paired.loc[~stamps.isin(whole.index), "how"] = "no price"
    usable = pd.DatetimeIndex(paired.loc[paired["how"].isin(pairing.USABLE), "ts_utc"])
    inside = lambda t: t[t["ts_utc"].isin(usable)].reset_index(drop=True)          # noqa: E731
    return whole.loc[usable], inside(costs), inside(lines[tie]), paired


def _imports_of(job: tuple) -> pd.Series:
    path, authority = job
    return eia930.parse_imports(path.read_text(encoding="utf-8-sig"), authority)


def federal_imports(market: str, workers: int = 6) -> pd.Series:
    """Power into a market less power out of it by hour, from Form EIA-930. It counts everything that crossed the ties."""
    jobs = [(p, eia930.AUTHORITY[market]) for p in sorted((config.RAW / "eia930").glob("EIA930_BALANCE_*.csv")) if int(p.stem.split("_")[2]) >= FIRST_MONTH[0]]
    if workers == 1:
        read = [_imports_of(j) for j in jobs]
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            read = list(pool.map(_imports_of, jobs))
    rows = pd.concat(read)
    return rows[~rows.index.duplicated(keep="last")].rename("imports")


def _caiso_plants_of(path) -> pd.DataFrame:
    return caiso_causes.parse_plants(path.read_bytes(), date(int(path.stem[:4]), int(path.stem[4:6]), int(path.stem[6:8])))


def caiso_conditions(workers: int = 8) -> pd.DataFrame:
    """Hourly inputs of the checks in Q15 for California. A column is empty where the ISO's files do not reach. The
    lists of plants on outage are large, so only the days the biggest events look back over are here."""
    def every(series: str, parse) -> pd.DataFrame:
        files = [rel for y, m in months() if (y, m) >= caiso_causes.KEPT_FROM.get(series, (y, m))
                 for rel, _, _ in caiso_causes.month_files(series, y, m, LAST_DATA_DAY)]
        return pd.concat([parse((config.RAW / rel).read_bytes()) for rel in files], ignore_index=True).drop_duplicates("ts_utc", keep="last").set_index("ts_utc")

    mean = lambda rows, col: rows[col].groupby(rows.index.floor("h")).mean()                                # noqa: E731
    whole = lambda rows: rows.loc[rows["parts"] == caiso_causes.PAIRS, "mw"]                                # noqa: E731
    out = mean(every("reserves", caiso_causes.parse_reserves), "held").to_frame()
    out = out.join(federal_imports("caiso", workers), how="outer")
    for name, series, take in (("load", "demand", lambda r: r["mw"]), ("load_forecast", "demand_ahead", lambda r: r["mw"]),
                               ("renewables", "renewables", whole), ("renewables_forecast", "renewables_ahead", whole)):
        parse = caiso_causes.parse_renewables if series.startswith("renewables") else caiso_causes.parse_demand
        out = out.join(take(every(series, parse)).rename(name), how="outer")
    out["demand_miss"] = 100 * (out["load"] / out["load_forecast"] - 1)
    out["renewable_miss"] = out["renewables"] - out["renewables_forecast"]
    lists = sorted((config.RAW / "caiso/plants").glob("*/*.xlsx"))
    if workers == 1:
        plants = [_caiso_plants_of(p) for p in lists]
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            plants = list(pool.map(_caiso_plants_of, lists, chunksize=8))
    out = out.join(pd.concat(plants).set_index("ts_utc")["out"].rename("plants_out"), how="outer")
    return out.rename_axis("ts_utc").reset_index()


def build_caiso(log=print) -> None:
    store.write_table("causes_caiso_conditions", caiso_conditions())
    eia, oasis = caiso_eia(), caiso_oasis()
    parts = caiso_hours(eia, oasis)
    store.write_table("causes_caiso_parts", parts)
    log(f"caiso: {len(parts):,} hub-hours of price parts")
    prices = pd.concat([eia, oasis]).drop_duplicates(["zone", "ts_utc"], keep="first")
    congestion, costs, ties, paired = pair_caiso(prices, store.read("caiso", "lines"))
    store.write_table("causes_caiso_congestion", congestion.rename_axis(columns=None).reset_index())
    store.write_table("causes_caiso_five", prices[["zone", "ts_utc", "price"]].rename(columns={"price": "lbmp"}))
    for name, table in (("costs", costs), ("ties", ties), ("paired", paired)):
        store.write_table(f"causes_caiso_{name}", table)
    log(f"caiso: {len(paired):,} intervals, {len(congestion):,} usable, {len(costs):,} line costs, {costs['constraint'].nunique():,} constraints, "
        f"{len(ties):,} costs of limits at the ties")
    log(paired["how"].value_counts().to_string())


# ---------------------------------------------------------------------------------------------
# Texas
# ---------------------------------------------------------------------------------------------

ERCOT_LAST = date(2026, 12, 26)     # the last whole day in the yearly files when they were read
BY_RUN = {"lines": "limits", "run_prices": "lmp"}       # what the store calls ERCOT's two reports by dispatch run
BY_HOUR = {"wind": "wind", "solar": "solar", "plants_out": "outages"}       # and its reports by hour
CALLED_MW = 100                     # megawatts called on in one run before it counts as a step. The file holds many tiny figures


def ingest_ercot(cache, log=print) -> None:
    """The yearly files are open to anyone. The reports by dispatch run, and those on wind, solar and plants out, need ERCOT's
    free account, once."""
    from .ingest import ercot_archive
    ercot_years.ingest(cache, log)
    ercot_past.ingest(cache, lambda: ercot_archive.Archive(ercot_archive.account()), months(), ERCOT_LAST, log)


def ercot_jobs() -> list[tuple[str, tuple[str, ...]]]:
    """(dataset, its files). A series is parsed as a whole, because December 2025 is in a yearly file of each form, and the
    forecast for the first of a month is in the file of the month before."""
    jobs = [(s, tuple(ercot_years.raw_path(s, n) for n in ercot_years.names(s))) for s in ercot_years.SERIES]
    jobs += [(s, tuple(ercot_past.raw_path(report, y, m) for y, m in months())) for s, report in BY_HOUR.items()]
    return jobs + [("rt15_more", (f"ercot/rt15/{FIRST_MONTH[0]}.zip",))]


def _read_ercot(job: tuple[str, str]) -> pd.DataFrame:
    dataset, rel = job
    content = (config.RAW / rel).read_bytes()
    if dataset == "rt15_more":                              # the two months before the study's own prices begin
        return pd.concat(ercot.parse_year(content, "rt15", months=[10, 11]).values(), ignore_index=True)
    if dataset in BY_HOUR:
        return ercot_past.read_month(BY_HOUR[dataset], content)
    return ercot_years.PARSE[dataset](content)


def _parse_ercot_month(job: tuple[str, int, int]) -> int:
    dataset, y, m = job
    rows = ercot_past.read_month(BY_RUN[dataset], (config.RAW / ercot_past.raw_path(BY_RUN[dataset], y, m)).read_bytes())
    end = pd.Timestamp(ERCOT_LAST + timedelta(days=1), tz=ercot.TZ).tz_convert("UTC")
    keys = ["run_utc", "zone"] if dataset == "run_prices" else ["run_utc", "name", "contingency"]
    rows = rows[rows["run_utc"] < end].drop_duplicates(keys, keep="last").sort_values(keys, kind="stable")
    store.write_partition("ercot", dataset, y, m, rows)
    return len(rows)


def parse_ercot_runs(workers: int = 4, log=print) -> None:
    """Parse the months of the two reports by dispatch run whose files changed since the store was written."""
    marks = config.LAKE / "causes_manifest.json"
    held, now, todo = json.loads(marks.read_text()) if marks.exists() else {}, {}, []
    for dataset, report in BY_RUN.items():
        for y, m in months():
            key = f"ercot/{dataset}/{y:04d}{m:02d}"
            now[key] = hashlib.sha256((config.RAW / ercot_past.raw_path(report, y, m)).read_bytes()).hexdigest()
            if held.get(key) != now[key] or not store.partition_path("ercot", dataset, y, m).exists():
                todo.append((dataset, y, m))
    log(f"ercot: {len(todo)} monthly files by dispatch run to parse")
    if workers == 1:
        rows = [_parse_ercot_month(job) for job in todo]
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            rows = list(pool.map(_parse_ercot_month, todo))
    log(f"  {sum(rows):,} rows")
    marks.write_text(json.dumps({**held, **now}, indent=1, sort_keys=True))


def ercot_run_prices() -> pd.DataFrame:
    """The price of every location in each dispatch run, a row to a run. Read a month at a time to keep the memory small."""
    wide = pd.concat([pd.read_parquet(store.partition_path("ercot", "run_prices", y, m)).pivot(index="run_utc", columns="zone", values="price") for y, m in months()])
    wide.index = wide.index.as_unit("ns")
    return wide[~wide.index.duplicated(keep="last")].sort_index()[daily.LOCATIONS["ercot"]].rename_axis(columns=None)


def parse_ercot_years(workers: int = 8, log=print) -> None:
    """Parse the series, yearly or by hour, whose files changed since the store was written, a file to a process."""
    marks = config.LAKE / "causes_manifest.json"
    held = json.loads(marks.read_text()) if marks.exists() else {}
    now = {f"ercot/{d}": hashlib.sha256(b"".join((config.RAW / rel).read_bytes() for rel in files)).hexdigest() for d, files in ercot_jobs()}
    todo = [(d, files) for d, files in ercot_jobs()
            if held.get(f"ercot/{d}") != now[f"ercot/{d}"] or not list((config.LAKE / "ercot" / d).rglob("*.parquet"))]
    log(f"ercot: {sum(len(f) for _, f in todo)} files to parse, yearly or by hour")
    pool = ProcessPoolExecutor(max_workers=workers) if workers > 1 and todo else None
    with pool or contextlib.nullcontext():
        read = {d: [(pool.submit(_read_ercot, (d, rel)).result if pool else lambda job=(d, rel): _read_ercot(job)) for rel in files] for d, files in todo}
        for dataset, parts in read.items():
            rows = pd.concat([part() for part in parts], ignore_index=True)
            if dataset in BY_HOUR:                      # what an hour's file leaves empty another month's may hold
                rows = rows.groupby("ts_utc", as_index=False).first()
            stamp = rows.columns[0]
            day = clean.local_parts(rows[stamp], ercot.TZ)["local_date"]
            keep = ((day >= pd.Timestamp(*FIRST_MONTH, 1)) & (day <= pd.Timestamp(ERCOT_LAST))).to_numpy()
            for month, part in rows[keep].groupby(day[keep].dt.strftime("%Y%m").to_numpy()):
                store.write_partition("ercot", dataset, int(month[:4]), int(month[4:]), part.sort_values(stamp, kind="stable").reset_index(drop=True))
            held[f"ercot/{dataset}"] = now[f"ercot/{dataset}"]
            marks.write_text(json.dumps(held, indent=1, sort_keys=True))


def parse_ercot(log=print) -> None:
    parse_ercot_years(log=log)
    parse_ercot_runs(log=log)


def _ercot_page(path) -> pd.DataFrame:
    day = date(int(path.name[:4]), int(path.name[4:6]), int(path.name[6:8]))
    return daily.parse_ercot(path.read_bytes().decode("utf-8", errors="replace"), day, "rt15")[["zone", "ts_utc", "price"]]


def ercot_prices(workers: int = 8) -> pd.DataFrame:
    """Settled 15-minute prices at every hub and load zone: ERCOT's yearly files through 2025 and its daily pages since,
    which are the files the study's own hourly prices were made from."""
    places = "zone IN ({})".format(", ".join(f"'{z}'" for z, kind in ercot.POINTS.items() if kind != "average"))
    stored = [store.read("ercot", d, "zone, ts_utc, lbmp AS price", where=places) for d in ("rt15_more", "rt15")]
    pages = sorted((config.RAW / "live/ercot/rt/2026").glob("*.html"))
    with ProcessPoolExecutor(max_workers=workers) as pool:
        later = list(pool.map(_ercot_page, pages, chunksize=16))
    rows = pd.concat([t.assign(zone=t["zone"].astype(str)) for t in stored + later], ignore_index=True)
    return rows.drop_duplicates(["zone", "ts_utc"], keep="first").sort_values(["zone", "ts_utc"]).reset_index(drop=True)


def misdated(prices: pd.DataFrame, hours: pd.DataFrame) -> pd.DataFrame:
    """Location-hours where the study's own hourly price (`stored`) is more than a cent from the one these quarter hours
    make. ERCOT's daily page skips a quarter hour now and then. The study counted its rows from midnight, so on such a
    day the prices after the gap sit one or two quarter hours early."""
    both = hours[["zone", "ts_utc", "rt"]].rename(columns={"rt": "stored"}).merge(daily.hourly(prices), on=["zone", "ts_utc"])
    return both[(both["stored"] - both["price"]).abs() > 0.01].reset_index(drop=True)


def ercot_shared(system: pd.DataFrame, adders: pd.DataFrame) -> pd.DataFrame:
    """Rows of (ts_utc, shared): the shared part of the price in each 15 minutes, which is the system price and what ERCOT
    adds to it. Through December 4, 2025 that was the price of reserves and the reliability adder, and since then it is
    the reliability adder alone."""
    both = ercot_years.quarter_hours(system[["run_utc", "energy"]]).merge(adders, on="ts_utc").dropna()
    return pd.DataFrame({"ts_utc": both["ts_utc"], "shared": both["energy"] + both["reserve"] + both["reliability"]})


def ercot_hours(prices: pd.DataFrame, shared: pd.DataFrame) -> pd.DataFrame:
    """Hourly price parts, each the mean of the hour's 15-minute values. An hour needs two of its four, as in the study's
    own hourly price. What a location pays beyond the shared price is its local part. Texas charges nothing for losses."""
    rows = prices.dropna(subset=["price"]).merge(shared, on="ts_utc")
    g = rows.groupby(["zone", rows["ts_utc"].dt.floor("h")])
    out = g[["price", "shared"]].mean()[g.size() >= 2].reset_index()
    out["congestion"] = out["price"] - out["shared"]
    return out.assign(energy=out["shared"], losses=0.0)[["zone", "ts_utc", "price", "energy", "losses", "shared", "congestion"]]


def ercot_run_hours(runs: pd.DataFrame) -> tuple[pd.DataFrame, pd.Series]:
    """Hourly price parts and the hourly price of reserves, from the dispatch runs the daily job saves. A run's price at a
    location holds no adder, so the settled price is that price and the adder, and what it has above the system price is
    local."""
    at = ercot_years.quarter_hours(runs)
    long = at.melt(["ts_utc", "energy", "adder", "reserve"], var_name="zone", value_name="price")
    long["price"] += long["adder"]
    parts = ercot_hours(long[["zone", "ts_utc", "price"]], at[["ts_utc"]].assign(shared=at["energy"] + at["adder"]))
    return parts, at["reserve"].groupby(at["ts_utc"].dt.floor("h")).mean()


def in_force(system: pd.DataFrame) -> pd.DataFrame:
    """Each dispatch run with the moment it gave way: when the next one began, or midnight in Texas if that came first. The
    last run before a hole in the table is given five minutes."""
    runs = system.sort_values("run_utc", kind="stable").reset_index(drop=True)
    begins, five = runs["run_utc"], pd.Timedelta(minutes=5)
    gap = begins.shift(-1) - begins
    midnight = (begins.dt.tz_convert(ercot.TZ).dt.tz_localize(None).dt.normalize() + pd.Timedelta(days=1)).dt.tz_localize(ercot.TZ).dt.tz_convert("UTC")
    until = begins + gap.where(gap <= ercot_years.HOLE, five).fillna(five)
    return runs.assign(until_utc=until.where(until < midnight, midnight).astype("datetime64[ns, UTC]"))


def renamed(lines: pd.DataFrame) -> pd.Series:
    """Rows of ERCOT's line file in which the alphabet puts a limit's ends the other way round than it puts the two ends the
    limit has most often. That happens when one of the stations gets a new name. The one that kept its own says which way is which."""
    a, b = lines["from_station"], lines["to_station"]
    ends = pd.DataFrame({"name": lines["name"], "first": a.where(a <= b, b), "last": b.where(a <= b, a)})
    ends = ends[ends["first"] != ends["last"]]
    usual = ends.value_counts().reset_index().sort_values(["count", "first", "last"], kind="stable").drop_duplicates("name", keep="last").set_index("name")
    over = (ends["first"] == ends["name"].map(usual["last"])) | (ends["last"] == ends["name"].map(usual["first"]))
    return over.reindex(lines.index, fill_value=False)


def ercot_costs(lines: pd.DataFrame) -> pd.DataFrame:
    """Rows of (ts_utc, constraint, cost) from ERCOT's line file. A constraint is ERCOT's name for a limit, with the two ends it
    lists most for it, and a contingency. ERCOT writes every cost above zero and lists the ends in the direction the power went.
    The same limit the other way round moves prices the other way, so there its cost gets a minus sign, as in New York's file.
    The direction with a plus is the one whose ends are in the order of the alphabet or, at a transformer, of voltage. A new name
    for one of the stations doesn't change it."""
    lines = lines.drop_duplicates(["run_utc", "name", "contingency"], keep="last").reset_index(drop=True)
    a, b, kv_a, kv_b = lines["from_station"], lines["to_station"], lines["from_kv"].astype(float), lines["to_kv"].astype(float)
    back = ((a > b) | ((a == b) & (kv_a > kv_b))) ^ renamed(lines)
    ends = (a + " " + kv_a.map("{:g}".format) + " " + b + " " + kv_b.map("{:g}".format)).where(a != "", "")
    most = pd.DataFrame({"name": lines["name"], "ends": ends}).value_counts().reset_index().sort_values(["count", "ends"], kind="stable")
    most = most.drop_duplicates("name", keep="last").set_index("name")["ends"]
    return pd.DataFrame({"ts_utc": lines["run_utc"], "constraint": (lines["name"] + " " + lines["name"].map(most)).str.strip() + SEP + lines["contingency"],
                         "cost": lines["cost"].where(~back, -lines["cost"])}).reset_index(drop=True)


def pair_ercot(prices: pd.DataFrame, costs: pd.DataFrame, system: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Returns congestion by dispatch run and location with the end of each run, line costs by run, and which runs can be used.
    `prices` has a row for each run and a column for each location, and `costs` are those of `ercot_costs`. All three files carry
    the same stamp for a run. What a location pays above the system price is its congestion. A run that pays some with no limit
    listed is a gap in the line file."""
    runs = in_force(system).set_index("run_utc")
    congestion = prices.sub(runs["energy"].reindex(prices.index), axis=0).round(6).rename_axis("ts_utc")
    every, flat = runs.index.union(prices.index), (congestion.abs() < pairing.NO_COST).all(axis=1)
    paired = pd.DataFrame({"ts_utc": every, "how": "no costs listed"})
    paired.loc[every.isin(congestion.index[flat]), "how"] = "nothing binding"
    paired.loc[every.isin(costs["ts_utc"]), "how"] = "exact"
    paired.loc[~every.isin(prices.dropna().index), "how"] = "no price"
    paired.loc[~every.isin(runs.index), "how"] = "no system price"
    usable = pd.DatetimeIndex(paired.loc[paired["how"].isin(pairing.USABLE), "ts_utc"])
    congestion = congestion.loc[usable].assign(until_utc=runs.loc[usable, "until_utc"].array)
    return congestion, costs[costs["ts_utc"].isin(usable)].reset_index(drop=True), paired


def level_quarters(prices: pd.DataFrame, shared: pd.DataFrame, places: int = 13) -> pd.DataFrame:
    """Rows of (ts_utc, left): the quarter hours in which every location paid the same price to the cent, and the most that
    the split leaves at any of them. Nothing local is in such a price, so what is left is the split's own error."""
    rows = prices.dropna(subset=["price"]).merge(shared, on="ts_utc")
    at = rows.groupby("ts_utc").agg(low=("price", "min"), high=("price", "max"), n=("price", "size"), shared=("shared", "first")).reset_index()
    at = at[(at["n"] == places) & (at["high"] - at["low"] <= 0.011)]
    left = np.maximum((at["high"] - at["shared"]).abs(), (at["low"] - at["shared"]).abs())
    return pd.DataFrame({"ts_utc": at["ts_utc"], "left": left}).reset_index(drop=True)


def ercot_steps(system: pd.DataFrame) -> pd.DataFrame:
    """ERCOT's calls on customers to cut their use, in the shape of an operator's log. Dispatch runs with a call and no
    more than an hour between them are one entry, which ends with the next run that has none."""
    runs = system.sort_values("run_utc", kind="stable")
    until = runs["run_utc"].shift(-1).fillna(runs["run_utc"] + pd.Timedelta(minutes=5))
    on = runs.assign(until=until)[runs["called_mw"] >= CALLED_MW]
    calls = on.groupby((on["run_utc"].diff() > pd.Timedelta(hours=1)).cumsum().to_numpy())
    return pd.DataFrame({"ts_utc": calls["run_utc"].min(), "end_utc": calls["until"].max(), "kind": "demand response",
                         "message": calls["called_mw"].max().map("{:,.0f} MW at most".format)}).reset_index(drop=True)


def ercot_reserve(adders: pd.DataFrame, bought: pd.DataFrame) -> pd.Series:
    """The price of reserves by hour: ERCOT's adder for them through December 4, 2025, and from the next day the highest
    price of any reserve or regulation product."""
    turn = ercot_years.TOGETHER.tz_localize(ercot.TZ).tz_convert("UTC")
    rows = pd.concat([adders.loc[adders["ts_utc"] < turn, ["ts_utc", "reserve"]],
                      bought.loc[bought["ts_utc"] >= turn].rename(columns={"price": "reserve"})])
    return rows["reserve"].groupby(rows["ts_utc"].dt.floor("h")).mean()


def ercot_added(adders: pd.DataFrame) -> pd.DataFrame:
    """What ERCOT added to every price, by hour: its charge for scarce reserves and its reliability adder. The first ended
    on December 5, 2025, when reserves began to be bought in the same run as energy, so it is empty from then on."""
    turn = ercot_years.TOGETHER.tz_localize(ercot.TZ).tz_convert("UTC")
    rows = adders.assign(reserve=adders["reserve"].where(adders["ts_utc"] < turn))
    return rows.groupby(rows["ts_utc"].dt.floor("h"))[["reserve", "reliability"]].mean().rename_axis("ts_utc").reset_index()


def ercot_miss(wind: pd.DataFrame, solar: pd.DataFrame) -> pd.Series:
    """What wind and solar could have produced in each hour less what ERCOT forecast before ten the morning before. ERCOT
    forecasts what they could produce, so output held back is no shortfall. Older files do not say what they could have
    produced, and there the figure is empty."""
    both = wind.set_index("ts_utc").join(solar.set_index("ts_utc"), how="inner")
    return (both["wind_could"] + both["solar_could"] - both["wind_forecast"] - both["solar_forecast"]).rename("renewable_miss")


def ercot_conditions(workers: int = 6) -> pd.DataFrame:
    """Hourly inputs of the checks in Q15 for Texas. Plants out leave aside wind, solar and plants not yet in service."""
    out = ercot_reserve(store.read("ercot", "adders"), store.read("ercot", "reserve_prices")).rename("reserve").to_frame()
    load = store.read("us", "eia930", "ts_utc, demand_mw, forecast_mw", where="ba = 'ERCO'").set_index("ts_utc")
    out = out.join(load.rename(columns={"demand_mw": "load", "forecast_mw": "load_forecast"}), how="outer")
    out["demand_miss"] = 100 * (out["load"] / out["load_forecast"] - 1)
    out = out.join(ercot_miss(store.read("ercot", "wind"), store.read("ercot", "solar")), how="outer")
    out = out.join(store.read("ercot", "plants_out").set_index("ts_utc")["out"].rename("plants_out"), how="outer")
    return out.join(federal_imports("ercot", workers), how="outer").rename_axis("ts_utc").reset_index()


def build_ercot(log=print) -> None:
    """The split of every hour's price, the inputs of the checks, and the congestion and line costs of every dispatch run."""
    store.write_table("causes_ercot_conditions", ercot_conditions())
    adders = store.read("ercot", "adders")
    store.write_table("causes_ercot_added", ercot_added(adders))
    prices, shared = ercot_prices(), ercot_shared(store.read("ercot", "system"), adders)
    parts = ercot_hours(prices, shared)
    store.write_table("causes_ercot_parts", parts)
    store.write_table("causes_ercot_level", level_quarters(prices, shared))
    hours = store.read_table("main_hourly")
    store.write_table("causes_ercot_misdated", misdated(prices, hours[hours["market"] == "ercot"].astype({"zone": str})))
    log(f"ercot: {len(parts):,} location-hours of price parts")
    congestion, costs, paired = pair_ercot(ercot_run_prices(), ercot_costs(store.read("ercot", "lines")), store.read("ercot", "system", "run_utc, energy"))
    for name, table in (("congestion", congestion.reset_index()), ("costs", costs), ("paired", paired)):
        store.write_table(f"causes_ercot_{name}", table)
    log(f"ercot: {len(paired):,} dispatch runs, {len(congestion):,} usable, {len(costs):,} line costs, {costs['constraint'].nunique():,} constraints")
    log(paired["how"].value_counts().to_string())


def run(market: str, cache, log=print) -> None:
    """Download what is missing for one market, parse it and build its tables."""
    ingest, parse, build = {"nyiso": (ingest_nyiso, parse_nyiso, build_nyiso), "spp": (ingest_spp, parse_spp, build_spp),
                            "caiso": (ingest_caiso, parse_caiso, build_caiso), "ercot": (ingest_ercot, parse_ercot, build_ercot)}[market]
    for name in ingest(cache) or []:
        log(f"  {market}: not on the operator's site: {name}")
    parse()
    build()
    if market == "spp":
        spp_states(log=log)


def conditions(market: str):
    """The market's inputs for the checks in Q15."""
    from . import checks
    hourly = store.read_table(f"causes_{market}_conditions")
    alone = {checks.CHECKS[k].column for k in checks.SAME_HOUR.get(market, ())}
    if market == "caiso":
        return checks.Conditions(market, hourly, caiso_causes.notices(), by_hour=alone)
    if market == "ercot":
        return checks.Conditions(market, hourly, ercot_steps(store.read("ercot", "system")), changed={"reserve": ercot_years.TOGETHER}, by_hour=alone, carried=False)
    if market != "nyiso":
        return checks.Conditions(market, hourly)
    entries = checks.log_entries(store.read("nyiso", "events_log"), store.read("nyiso", "messages"))
    out = store.read("nyiso", "line_outages").drop_duplicates(["ptid", "equipment", "out_utc"])
    return checks.Conditions(market, hourly, entries, out)


def panel(market: str):
    """The market's fit data: congestion and line costs by interval, in days."""
    from . import markets, weights
    congestion = store.read_table(f"causes_{market}_congestion").set_index("ts_utc")
    costs = store.read_table(f"causes_{market}_costs").rename(columns={"ts_utc": "stamp"})
    days = clean.local_parts(congestion.index.to_series(), markets.MARKETS[market].tz)["local_date"]
    return weights.build_panel(congestion, costs, days)
