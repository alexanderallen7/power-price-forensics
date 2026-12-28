"""The tables behind "why prices spiked" (docs/plan.md, section 10), built from the operators' files.

For each market two tables come out. One holds the congestion part of the price at every location in
each interval a fit may use. The other holds the cost of every line at its limit in those intervals.
"""
from __future__ import annotations

import hashlib
import json
from concurrent.futures import ProcessPoolExecutor
from datetime import date

import numpy as np
import pandas as pd

from . import clean, config, pairing, store
from .ingest import nyiso_causes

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


def build_nyiso(log=print) -> None:
    prices, lines = nyiso_prices(), store.read("nyiso", "lines")
    congestion, costs, paired = pair_nyiso(prices, lines)
    store.write_table("causes_nyiso_congestion", congestion[config.NYISO_ZONE_ORDER].reset_index())
    store.write_table("causes_nyiso_costs", costs)
    store.write_table("causes_nyiso_paired", paired)
    log(f"nyiso: {len(paired):,} intervals, {len(congestion):,} usable, {len(costs):,} line costs, "
        f"{costs['constraint'].nunique():,} constraints")
    log(paired["how"].value_counts().to_string())


def panel(market: str):
    """The market's fit data: congestion and line costs by interval, in days."""
    from . import markets, weights
    congestion = store.read_table(f"causes_{market}_congestion").set_index("ts_utc")
    costs = store.read_table(f"causes_{market}_costs").rename(columns={"ts_utc": "stamp"})
    days = clean.local_parts(congestion.index.to_series(), markets.MARKETS[market].tz)["local_date"]
    return weights.build_panel(congestion, costs, days)
