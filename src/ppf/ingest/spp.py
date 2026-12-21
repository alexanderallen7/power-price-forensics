"""SPP's repriced intervals.

SPP sometimes replaces prices after the fact and posts one small file per repriced interval in a
"RePrice" folder of its public file browser. EIA's copy of SPP prices holds what was published
first, so the repriced values are laid over it. A later revision of the same interval wins.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from .. import config, store

API = "https://portal.spp.org/file-browser-api"
FOLDERS = {"rt": "rtbm-lmp-by-location", "da": "da-lmp-by-settlement-location"}
MINUTES = {"rt": 5, "da": 60}
HUBS = {"SPPNORTH_HUB": "North Hub", "SPPSOUTH_HUB": "South Hub"}
_NAME = re.compile(r"^(RTBM|DA)-LMP-SL-(\d{4})(\d{2})\d{6}-R(\d+)-RC\d+\.csv$")
COLUMNS = ["ts_utc", "zone", "lbmp", "energy", "congestion", "losses", "interval_min"]


def list_url(kind: str) -> str:
    return f"{API}/?fsName={FOLDERS[kind]}&type=folder&path=%2FRePrice"


def file_url(kind: str, name: str) -> str:
    return f"{API}/download/{FOLDERS[kind]}?path=%2FRePrice%2F{name}"


def parse_name(name: str) -> tuple[str, int, int, int] | None:
    """(market, year, month, revision) from a file name, or None when it is not a price file.
    The year and month are those of the interval's Central end time."""
    found = _NAME.match(name)
    if not found:
        return None
    return ("rt" if found.group(1) == "RTBM" else "da", int(found.group(2)), int(found.group(3)),
            int(found.group(4)))


def parse_reprice(text: str, kind: str) -> pd.DataFrame:
    """One repriced interval file to tidy rows for the two hubs."""
    raw = pd.read_csv(io.StringIO(text))
    raw.columns = [c.strip() for c in raw.columns]
    raw = raw[raw["Settlement Location"].isin(HUBS)]
    minutes = MINUTES[kind]
    end = pd.to_datetime(raw["GMTIntervalEnd"], format="%m/%d/%Y %H:%M:%S", utc=True)
    out = pd.DataFrame({
        "ts_utc": (end - pd.Timedelta(minutes=minutes)).to_numpy(),
        "zone": raw["Settlement Location"].map(HUBS).to_numpy(),
        "lbmp": raw["LMP"].to_numpy(dtype=np.float64),
        "energy": raw["MEC"].to_numpy(dtype=np.float64),
        "congestion": raw["MCC"].to_numpy(dtype=np.float64),
        "losses": raw["MLC"].to_numpy(dtype=np.float64),
        "interval_min": np.int64(minutes),
    })
    out["ts_utc"] = pd.to_datetime(out["ts_utc"], utc=True).astype("datetime64[ns, UTC]")
    return out[COLUMNS]


def combine(files: list[tuple[str, str]], kind: str) -> pd.DataFrame:
    """Several (file name, text) pairs to one table, keeping the highest revision of each
    interval. Adds a `revision` column."""
    frames = []
    for name, text in files:
        frames.append(parse_reprice(text, kind).assign(revision=parse_name(name)[3]))
    if not frames:
        return pd.DataFrame(columns=COLUMNS + ["revision"])
    out = pd.concat(frames, ignore_index=True).sort_values(["zone", "ts_utc", "revision"], kind="stable")
    return out[~out.duplicated(["zone", "ts_utc"], keep="last")].reset_index(drop=True)


def ingest(cache, first: tuple[int, int], last: tuple[int, int], workers: int = 4, lake: Path | None = None,
           log=print) -> None:
    """Download the repriced files for months `first` through `last` and write one partition per
    market and month. The folder listing is cached like any other file."""
    lake = Path(lake or config.LAKE)
    manifest_path = lake / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    for kind in FOLDERS:
        listing = json.loads(cache.get(list_url(kind), f"spp/reprice_{kind}/listing.json"))
        wanted: dict[tuple[int, int], list[str]] = {}
        for item in listing:
            parsed = parse_name(item["name"])
            if parsed and parsed[0] == kind and first <= parsed[1:3] <= last:
                wanted.setdefault(parsed[1:3], []).append(item["name"])
        names = sorted(n for group in wanted.values() for n in group)
        todo = [n for n in names if not cache.has(f"spp/reprice_{kind}/{n}")]
        log(f"spp repriced {kind}: {len(names)} files wanted, {len(names) - len(todo)} cached, {len(todo)} to download")
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for i, _ in enumerate(pool.map(lambda n: cache.get(file_url(kind, n), f"spp/reprice_{kind}/{n}"), todo), 1):
                if i % 500 == 0 or i == len(todo):
                    log(f"  downloaded {i}/{len(todo)}")
        built = 0
        for (year, month), group in sorted(wanted.items()):
            group = sorted(group)
            stamp = hashlib.sha256("".join(n + (cache.sha256(f"spp/reprice_{kind}/{n}") or "") for n in group).encode()).hexdigest()
            path = store.partition_path("spp", f"reprice_{kind}", year, month, lake)
            key = path.relative_to(lake).as_posix()
            if path.exists() and manifest.get(key, {}).get("source_sha256") == stamp:
                continue
            files = [(n, (cache.raw_dir / f"spp/reprice_{kind}/{n}").read_text(encoding="utf-8")) for n in group]
            df = combine(files, kind)
            store.write_partition("spp", f"reprice_{kind}", year, month, df, lake)
            manifest[key] = {"rows": int(len(df)), "source_sha256": stamp,
                             "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
            built += 1
        log(f"spp repriced {kind}: {built} month partitions built")
    lake.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=1, sort_keys=True))
