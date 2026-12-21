"""Download source files that are not cached yet and parse the new ones into store partitions."""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pandas as pd

from .. import config, store

Parts = dict[tuple[str, int, int], pd.DataFrame]  # (dataset, year, month) -> rows


@dataclass(frozen=True)
class Source:
    url: str | Callable[[], str]          # a lookup is only called when the file must be downloaded
    raw: str                              # path under data/raw
    market: str
    parse: Callable[[bytes], Parts]
    fetch: Callable[[str], bytes] | None = None   # None uses the cache's own fetcher


def run(cache, sources: list[Source], lake: Path | None = None, log=print, pause: float = 0.0) -> int:
    """Returns how many sources were parsed. A source is parsed again only when its file's
    checksum changed or one of the partitions it wrote is gone."""
    lake = Path(lake or config.LAKE)
    manifest_path = lake / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    todo = [s for s in sources if not cache.has(s.raw)]
    log(f"{len(sources)} files wanted, {len(sources) - len(todo)} cached, {len(todo)} to download")
    for i, src in enumerate(todo, 1):
        address = src.url() if callable(src.url) else src.url
        cache.get(address, src.raw, fetch=src.fetch)
        if i % 20 == 0 or i == len(todo):
            log(f"  downloaded {i}/{len(todo)}")
        time.sleep(pause)

    built = 0
    for src in sources:
        sha = cache.sha256(src.raw)
        record = manifest.get(f"source:{src.raw}")
        if record and record["source_sha256"] == sha and all((lake / p).exists() for p in record["partitions"]):
            continue
        content = (cache.raw_dir / src.raw).read_bytes()
        written = []
        for (dataset, year, month), df in src.parse(content).items():
            path = store.write_partition(src.market, dataset, year, month, df, lake)
            key = path.relative_to(lake).as_posix()
            manifest[key] = {"rows": int(len(df)), "source_sha256": sha,
                             "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
            written.append(key)
        manifest[f"source:{src.raw}"] = {"source_sha256": sha, "partitions": written}
        built += 1
        if built % 20 == 0:
            log(f"  parsed {built} files")
            _save(manifest_path, manifest)
    _save(manifest_path, manifest)
    log(f"{built} files parsed, {len(sources) - built} already current")
    return built


def _save(path: Path, manifest: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, indent=1, sort_keys=True))
