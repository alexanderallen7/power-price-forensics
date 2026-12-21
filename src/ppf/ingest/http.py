"""A download cache that never fetches the same file twice and records a checksum for each."""
from __future__ import annotations

import hashlib
import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import requests

USER_AGENT = "ppf/0.1 (public-data research)"


def fetch_url(url: str, retries: int = 4, timeout: int = 120, user_agent: str | None = USER_AGENT) -> bytes:
    """`user_agent=None` sends the HTTP library's own default name. EIA's server turns away
    client names it does not know, the project's included."""
    headers = {"User-Agent": user_agent} if user_agent else {}
    last = None
    for attempt in range(retries):
        try:
            r = requests.get(url, timeout=timeout, headers=headers)
            if r.status_code == 200:
                return r.content
            last = RuntimeError(f"{r.status_code} for {url}")
            if r.status_code == 404:
                break
        except requests.RequestException as exc:  # network hiccup, retry
            last = exc
        time.sleep(2 * (attempt + 1))
    raise last


class Cache:
    def __init__(self, raw_dir: Path, fetch: Callable[[str], bytes] = fetch_url):
        self.raw_dir = Path(raw_dir)
        self.fetch = fetch
        self.manifest_path = self.raw_dir / "manifest.json"
        self._lock = threading.Lock()

    def _load(self) -> dict:
        if self.manifest_path.exists():
            return json.loads(self.manifest_path.read_text())
        return {"files": {}, "revisions": []}

    def _save(self, manifest: dict) -> None:
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self.manifest_path.write_text(json.dumps(manifest, indent=1, sort_keys=True))

    def has(self, rel_path: str) -> bool:
        return (self.raw_dir / rel_path).exists()

    def sha256(self, rel_path: str) -> str | None:
        return self._load()["files"].get(rel_path, {}).get("sha256")

    def get(self, url: str, rel_path: str, refresh: bool = False,
            fetch: Callable[[str], bytes] | None = None) -> bytes:
        path = self.raw_dir / rel_path
        if path.exists() and not refresh:
            return path.read_bytes()
        content = (fetch or self.fetch)(url)
        digest = hashlib.sha256(content).hexdigest()
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self._lock:
            manifest = self._load()
            old = manifest["files"].get(rel_path)
            if old and old["sha256"] != digest:
                manifest["revisions"].append({
                    "path": rel_path, "url": url, "seen_at": now,
                    "old_sha256": old["sha256"], "new_sha256": digest,
                })
            manifest["files"][rel_path] = {"url": url, "bytes": len(content), "sha256": digest,
                                           "fetched_at": now}
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            self._save(manifest)
        return content
