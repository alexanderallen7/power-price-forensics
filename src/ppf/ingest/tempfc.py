"""Past temperature forecasts from Open-Meteo's Previous Runs API (docs/plan.md, section 9).

The series used is the GFS model's 2 m temperature as it was forecast 48 hours ahead: the value
for an hour comes from the newest six-hourly run that started at least 48 hours before it. That
is older than the forecast a trader would have had at any market's deadline, and it is the newest
one this archive lets a study prove was public. The archive starts on March 25, 2021.
"""
from __future__ import annotations

import json
import time
from datetime import date

import pandas as pd

from .. import store
from . import http

BASE = "https://previous-runs-api.open-meteo.com/v1/forecast"
MODEL = "gfs_global"
VARIABLE = "temperature_2m_previous_day2"
FIRST_DAY = date(2021, 3, 25)
RUN_EVERY = pd.Timedelta(hours=6)
RUN_OUT = pd.Timedelta(hours=6)         # a run counts as public this long after it starts
LEAD = pd.Timedelta(hours=48)
PAUSE = 4.0                             # seconds between requests: a year of hours counts as many calls

# Three cities per market: (name, latitude, longitude). Their forecasts are averaged.
CITIES = {
    "nyiso": [("New York City", 40.71, -74.01), ("Albany", 42.65, -73.76), ("Buffalo", 42.89, -78.88)],
    "ercot": [("Dallas", 32.78, -96.80), ("Houston", 29.76, -95.37), ("San Antonio", 29.42, -98.49)],
    "pjm": [("Philadelphia", 39.95, -75.17), ("Chicago", 41.88, -87.63), ("Washington", 38.91, -77.04)],
    "miso": [("Minneapolis", 44.98, -93.27), ("Indianapolis", 39.77, -86.16), ("New Orleans", 29.95, -90.07)],
    "spp": [("Oklahoma City", 35.47, -97.52), ("Kansas City", 39.10, -94.58), ("Omaha", 41.26, -95.93)],
    "caiso": [("Los Angeles", 34.05, -118.24), ("San Francisco", 37.77, -122.42), ("Fresno", 36.74, -119.79)],
    "isone": [("Boston", 42.36, -71.06), ("Hartford", 41.77, -72.67), ("Portland", 43.66, -70.26)],
}
COLUMNS = ["market", "city", "ts_utc", "temp_f"]


def request_url(lat: float, lon: float, start: str, end: str) -> str:
    return (f"{BASE}?latitude={lat}&longitude={lon}&hourly={VARIABLE}&models={MODEL}"
            f"&start_date={start}&end_date={end}&timezone=GMT&temperature_unit=fahrenheit")


def parse(payload: dict, market: str, city: str) -> pd.DataFrame:
    """One reply to rows of (market, city, ts_utc, temp_f). Hours with no forecast are left out."""
    unit = payload.get("hourly_units", {}).get(VARIABLE)
    if unit != "°F":
        raise ValueError(f"temperature came back in {unit!r}, not Fahrenheit")
    hourly = payload["hourly"]
    out = pd.DataFrame({"market": market, "city": city,
                        "ts_utc": pd.to_datetime(hourly["time"], utc=True).astype("datetime64[ns, UTC]"),
                        "temp_f": pd.array(hourly[VARIABLE], dtype="float64")})
    return out.dropna(subset=["temp_f"]).reset_index(drop=True)[COLUMNS]


def public_at(ts_utc) -> pd.DatetimeIndex:
    """When the forecast for each hour became public: six hours after the start of the newest run
    that began at least 48 hours before the hour."""
    stamps = pd.DatetimeIndex(ts_utc)
    return (stamps - LEAD).floor(RUN_EVERY) + RUN_OUT


def spans(first: date, last: date) -> list[tuple[str, str]]:
    """One request per calendar year, starting where the archive does."""
    first = max(first, FIRST_DAY)
    out = []
    for year in range(first.year, last.year + 1):
        a, b = max(first, date(year, 1, 1)), min(last, date(year, 12, 31))
        if a <= b:
            out.append((str(a), str(b)))
    return out


def ingest(cache: http.Cache, market: str, first: date, last: date, pause: float = PAUSE, log=print) -> int:
    """Fetch and store one market's cities. A request already in the cache is not made again.
    Returns how many requests went out."""
    frames, sent = [], 0
    for name, lat, lon in CITIES[market]:
        for start, end in spans(first, last):
            rel = f"tempfc/{market}/{name.replace(' ', '_')}_{start}_{end}.json"
            if not cache.has(rel):
                sent += 1
                time.sleep(pause)
            frames.append(parse(json.loads(cache.get(request_url(lat, lon, start, end), rel)), market, name))
    out = pd.concat(frames, ignore_index=True)
    store.write_partition(market, "tempfc", first.year, 1, out)
    log(f"temperature forecasts for {market}: {len(out):,} rows at {len(CITIES[market])} cities, {sent} requests")
    return sent


def read(market: str) -> pd.DataFrame:
    """The mean across the market's cities for each hour, with the time it became public."""
    raw = store.read(market, "tempfc", "city, ts_utc, temp_f")
    mean = raw.groupby("ts_utc", as_index=False)["temp_f"].mean()
    mean["public_utc"] = public_at(mean["ts_utc"])
    return mean
