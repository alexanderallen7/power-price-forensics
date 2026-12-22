"""Hourly temperature at each zone's load center from Open-Meteo's historical weather API.

Free, no key, non-commercial use. Data are ERA5 reanalysis. Attribution: Open-Meteo.com (CC BY 4.0).
"""
from __future__ import annotations

import json
import time

import pandas as pd

from .. import config, store
from . import http

BASE = "https://archive-api.open-meteo.com/v1/archive"


def request_url(lat: float, lon: float, start: str, end: str) -> str:
    return (f"{BASE}?latitude={lat}&longitude={lon}&start_date={start}&end_date={end}"
            "&hourly=temperature_2m&temperature_unit=fahrenheit&timezone=UTC")


def parse(payload: dict, zone: str) -> pd.DataFrame:
    unit = payload.get("hourly_units", {}).get("temperature_2m", "")
    if "F" not in unit:
        raise ValueError(f"expected Fahrenheit, got {unit!r}")
    hourly = payload["hourly"]
    return pd.DataFrame({
        "ts_utc": pd.to_datetime(hourly["time"], utc=True),
        "zone": zone,
        "temp_f": pd.array(hourly["temperature_2m"], dtype="float64"),
    })


def year_span(year: int, start_year: int, first_month: int = 1, last=None) -> tuple[str, str]:
    """The first and last day asked for in one year. `last` cuts the final year short."""
    month = first_month if year == start_year else 1
    end = f"{year}-12-31"
    if last is not None and last.year == year:
        end = str(last)
    return f"{year}-{month:02d}-01", end


def ingest_nyiso(cache: http.Cache, start_year: int, end_year: int, first_month: int = 1,
                 pause: float = 1.0, log=print, last=None) -> None:
    """One request per zone and year, cached. Written as one partition per year (month=01)."""
    for year in range(start_year, end_year + 1):
        frames = []
        fetched = False
        for zone, (_, _, _, lat, lon) in config.NYISO_ZONES.items():
            start, end = year_span(year, start_year, first_month, last)
            rel = f"weather/nyiso/{zone.replace(' ', '_').replace('.', '')}_{start}_{end}.json"
            was_cached = cache.has(rel)
            content = cache.get(request_url(lat, lon, start, end), rel)
            if not was_cached:
                fetched = True
                time.sleep(pause)
            frames.append(parse(json.loads(content), zone))
        store.write_partition("nyiso", "weather", year, 1, pd.concat(frames, ignore_index=True))
        log(f"weather {year}: {sum(len(f) for f in frames):,} rows{'' if fetched else ' (cached)'}")


def ingest_case(cache: http.Cache, key: str, cities, start, end, pause: float = 1.0, log=print) -> None:
    """Hourly temperature at a case study's fixed cities, from two days before its window to two
    days after. One request per city, cached. `cities` is (name, lat, lon) triples."""
    from datetime import timedelta
    first, last = start - timedelta(days=2), end + timedelta(days=2)
    frames = []
    for name, lat, lon in cities:
        rel = f"weather/cases/{key}_{name.replace(' ', '_')}_{first}_{last}.json"
        was_cached = cache.has(rel)
        content = cache.get(request_url(lat, lon, str(first), str(last)), rel)
        if not was_cached:
            time.sleep(pause)
        frames.append(parse(json.loads(content), name))
    store.write_partition("cases", f"weather_{key}", start.year, start.month, pd.concat(frames, ignore_index=True))
    log(f"weather for {key}: {sum(len(f) for f in frames):,} rows at {len(frames)} cities")
