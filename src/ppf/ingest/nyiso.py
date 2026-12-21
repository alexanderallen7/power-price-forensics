"""NYISO public market data: download, parse, and write to the Parquet store.

File conventions (verified on sample months, see docs/plan.md section 2):
  - LBMP = energy + losses - published congestion. We store congestion with the sign flipped so
    that price = energy + losses + congestion.
  - 5-minute real-time rows are stamped at the interval end; hourly rows at the interval start.
  - Stamps are Eastern prevailing time. Only the load and fuel mix files say EDT or EST.
"""
from __future__ import annotations

import io
import zipfile
from datetime import date

import numpy as np
import pandas as pd

from .. import clean, config

BASE = "https://mis.nyiso.com/public/csv"

DATASETS = {
    # name: (directory, file suffix inside the monthly zip name)
    "rt5m": ("realtime", "realtime_zone_csv.zip"),
    "da": ("damlbmp", "damlbmp_zone_csv.zip"),
    "rth": ("rtlbmp", "rtlbmp_zone_csv.zip"),
    "load": ("palIntegrated", "palIntegrated_csv.zip"),
    "loadfc": ("isolf", "isolf_csv.zip"),
    "fuelmix": ("rtfuelmix", "rtfuelmix_csv.zip"),
}
PRICE_KINDS = {"rt5m": 5, "da": 60, "rth": 60}

_LBMP = "LBMP ($/MWHr)"
_LOSS = "Marginal Cost Losses ($/MWHr)"
_CONG = "Marginal Cost Congestion ($/MWHr)"


def month_url(dataset: str, year: int, month: int) -> str:
    directory, suffix = DATASETS[dataset]
    return f"{BASE}/{directory}/{year:04d}{month:02d}01{suffix}"


def _stamps(raw: pd.Series) -> pd.Series:
    fmt = "%m/%d/%Y %H:%M:%S" if raw.iloc[0].count(":") == 2 else "%m/%d/%Y %H:%M"
    return pd.to_datetime(raw, format=fmt)


def parse_prices(raw: pd.DataFrame, kind: str) -> pd.DataFrame:
    """One price file (or several concatenated in file order) to tidy rows.

    Returns ts_utc (interval start), zone, ptid, lbmp, losses, congestion, interval_min, off_grid.
    Off-grid rows (extra dispatch runs between the regular 5-minute ones) keep their own stamp as
    ts_utc and have interval_min 0.
    """
    minutes = PRICE_KINDS[kind]
    naive = _stamps(raw["Time Stamp"])
    utc = clean.localize(naive, raw["Name"], config.NYISO_TZ)
    if kind == "rt5m":
        off_grid = ((naive.dt.second != 0) | (naive.dt.minute % 5 != 0)).to_numpy()
        ts = utc.where(off_grid, utc - pd.Timedelta(minutes=5))
        interval = np.where(off_grid, 0, minutes)
    else:
        off_grid = np.zeros(len(raw), dtype=bool)
        ts = utc
        interval = np.full(len(raw), minutes)
    return pd.DataFrame({
        "ts_utc": ts.to_numpy(),
        "zone": raw["Name"].to_numpy(),
        "ptid": raw["PTID"].to_numpy(dtype=np.int64),
        "lbmp": raw[_LBMP].to_numpy(dtype=np.float64),
        "losses": raw[_LOSS].to_numpy(dtype=np.float64),
        "congestion": -raw[_CONG].to_numpy(dtype=np.float64),
        "interval_min": interval.astype(np.int64),
        "off_grid": off_grid,
    }).assign(ts_utc=lambda d: pd.to_datetime(d["ts_utc"], utc=True))


def add_energy(df: pd.DataFrame) -> pd.DataFrame:
    """Add the system energy price: the median across locations of lbmp - losses - congestion."""
    implied = df["lbmp"] - df["losses"] - df["congestion"]
    energy = implied.groupby(df["ts_utc"]).transform("median")
    return df.assign(energy=energy.round(2))


def parse_load(raw: pd.DataFrame) -> pd.DataFrame:
    naive = _stamps(raw["Time Stamp"])
    utc = clean.localize(naive, raw["Name"], config.NYISO_TZ, is_dst=raw["Time Zone"] == "EDT")
    return pd.DataFrame({
        "ts_utc": pd.to_datetime(utc.to_numpy(), utc=True),
        "zone": raw["Name"].to_numpy(),
        "load_mw": raw["Integrated Load"].to_numpy(dtype=np.float64),
    })


def parse_load_forecast(raw: pd.DataFrame, file_date: date) -> pd.DataFrame:
    """Wide forecast file to long rows. `file_date` is the date in the file name (its vintage)."""
    naive = _stamps(raw["Time Stamp"])
    utc = clean.localize(naive, pd.Series(["all"] * len(raw)), config.NYISO_TZ)
    wide = raw.drop(columns=["Time Stamp"]).copy()
    wide.columns = [c.upper() for c in wide.columns]
    wide.insert(0, "ts_utc", pd.to_datetime(utc.to_numpy(), utc=True))
    long = wide.melt(id_vars="ts_utc", var_name="zone", value_name="forecast_mw")
    long.insert(0, "file_date", file_date)
    long["forecast_mw"] = long["forecast_mw"].astype(np.float64)
    return long.dropna(subset=["forecast_mw"]).reset_index(drop=True)


def parse_fuel_mix(raw: pd.DataFrame) -> pd.DataFrame:
    naive = _stamps(raw["Time Stamp"])
    utc = clean.localize(naive, raw["Fuel Category"], config.NYISO_TZ, is_dst=raw["Time Zone"] == "EDT")
    off_grid = ((naive.dt.second != 0) | (naive.dt.minute % 5 != 0)).to_numpy()
    ts = utc.where(off_grid, utc - pd.Timedelta(minutes=5))
    return pd.DataFrame({
        "ts_utc": pd.to_datetime(ts.to_numpy(), utc=True),
        "fuel": raw["Fuel Category"].to_numpy(),
        "gen_mw": raw["Gen MW"].to_numpy(dtype=np.float64),
        "off_grid": off_grid,
    })


def read_month_zip(content: bytes) -> list[tuple[str, pd.DataFrame]]:
    """Daily CSVs inside a monthly zip, in date order, as (member name, raw frame)."""
    out = []
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        for name in sorted(z.namelist()):
            if name.lower().endswith(".csv"):
                out.append((name, pd.read_csv(io.BytesIO(z.read(name)))))
    return out


def parse_month(dataset: str, content: bytes) -> pd.DataFrame:
    """Parse one monthly zip of any dataset into a tidy frame."""
    frames = []
    for name, raw in read_month_zip(content):
        if raw.empty:
            continue
        if dataset in PRICE_KINDS:
            frames.append(parse_prices(raw, dataset))
        elif dataset == "load":
            frames.append(parse_load(raw))
        elif dataset == "loadfc":
            file_date = pd.to_datetime(name[:8], format="%Y%m%d").date()
            frames.append(parse_load_forecast(raw, file_date))
        elif dataset == "fuelmix":
            frames.append(parse_fuel_mix(raw))
        else:
            raise KeyError(dataset)
    return pd.concat(frames, ignore_index=True)


# ---------------------------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------------------------

def month_list(start: date, end: date) -> list[tuple[int, int]]:
    out, y, m = [], start.year, start.month
    while (y, m) <= (end.year, end.month):
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def raw_path(dataset: str, year: int, month: int) -> str:
    return f"nyiso/{dataset}/{year:04d}{month:02d}.zip"


def ingest(cache, start: date, end: date, datasets: list[str] | None = None, workers: int = 4,
           log=print) -> dict:
    """Download every dataset-month not already cached, then parse what is new into the store.

    A partition is rebuilt only when its source zip's checksum differs from the one it was built
    from. Returns the store manifest (rows and checksum per partition).
    """
    import hashlib
    import json
    from concurrent.futures import ThreadPoolExecutor

    from .. import store

    datasets = datasets or list(DATASETS)
    jobs = [(d, y, m) for d in datasets for (y, m) in month_list(start, end)]
    todo = [j for j in jobs if not cache.has(raw_path(*j))]
    log(f"nyiso: {len(jobs)} files wanted, {len(jobs) - len(todo)} cached, {len(todo)} to download")

    def pull(job):
        cache.get(month_url(*job), raw_path(*job))
        return job

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i, job in enumerate(pool.map(pull, todo), 1):
            if i % 25 == 0 or i == len(todo):
                log(f"  downloaded {i}/{len(todo)}")

    manifest_path = config.LAKE / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    built = 0
    for dataset, y, m in jobs:
        rel = raw_path(dataset, y, m)
        source_sha = cache.sha256(rel)
        path = store.partition_path("nyiso", dataset, y, m)
        key = path.relative_to(config.LAKE).as_posix()
        if path.exists() and manifest.get(key, {}).get("source_sha256") == source_sha:
            continue
        df = parse_month(dataset, cache.get(month_url(dataset, y, m), rel))
        store.write_partition("nyiso", dataset, y, m, df)
        manifest[key] = {"rows": int(len(df)), "source_sha256": source_sha,
                         "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        built += 1
        if built % 30 == 0:
            log(f"  parsed {built} partitions")
            manifest_path.write_text(json.dumps(manifest, indent=1, sort_keys=True))
    config.LAKE.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=1, sort_keys=True))
    log(f"nyiso: {built} partitions built, {len(jobs) - built} already current")
    return manifest
