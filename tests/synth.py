"""Made-up hourly market data for the model, scoring and trading tests."""
from __future__ import annotations

import numpy as np
import pandas as pd

from ppf import clean, markets


def hourly(market: str = "pjm", start: str = "2022-01-01", days: int = 60, zones=("A", "B"),
           seed: int = 0, premium=None) -> pd.DataFrame:
    """One row per zone and hour: zone, ts_utc, da, rt and the local parts.

    `premium(frame, rng)` returns real-time minus day-ahead for every row. The default is noise
    that has nothing to do with anything else in the table.
    """
    tz = markets.MARKETS[market].tz
    first = pd.Timestamp(start, tz=tz).tz_convert("UTC")
    last = (pd.Timestamp(start) + pd.Timedelta(days=days)).tz_localize(tz).tz_convert("UTC")
    stamps = pd.date_range(first, last, freq="h", inclusive="left")
    rng = np.random.default_rng(seed)
    frames = []
    for i, zone in enumerate(zones):
        df = pd.DataFrame({"zone": zone, "ts_utc": stamps})
        df = pd.concat([df, clean.local_parts(df["ts_utc"], tz)], axis=1)
        shape = 30 + 10 * np.sin((df["local_hour"] - 15) / 24 * 2 * np.pi)
        df["da"] = (shape + 3 * i + rng.normal(0, 4, len(df))).round(2)
        frames.append(df)
    out = pd.concat(frames, ignore_index=True)
    prem = rng.normal(0, 8, len(out)) if premium is None else premium(out, rng)
    out["rt"] = (out["da"] + prem).round(2)
    out["ts_utc"] = out["ts_utc"].astype("datetime64[ns, UTC]")
    return out


def nyiso_extras(frame: pd.DataFrame, seed: int = 1) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Load and temperature for every row of `frame`, and six-day forecast files for every day.

    Returns (hourly extras, forecast files). The extras have zone, ts_utc, load_mw, nyca_load_mw
    and temp_f. The files have file_date, zone, ts_utc and forecast_mw, with a statewide row
    under the zone name "NYISO", the way NYISO's own files are laid out.
    """
    rng = np.random.default_rng(seed)
    extras = frame[["zone", "ts_utc", "local_date", "local_hour"]].copy()
    extras["load_mw"] = 1000 + 200 * np.sin((extras["local_hour"] - 16) / 24 * 2 * np.pi) + rng.normal(0, 20, len(extras))
    extras["nyca_load_mw"] = extras.groupby("ts_utc")["load_mw"].transform("sum")
    extras["temp_f"] = 50 + rng.normal(0, 5, len(extras))
    days = sorted(extras["local_date"].unique())
    files = []
    for lead in range(6):
        part = extras[["zone", "ts_utc", "local_date", "load_mw"]].copy()
        part["file_date"] = part["local_date"] - pd.Timedelta(days=lead)
        part["forecast_mw"] = (part["load_mw"] + rng.normal(0, 15 + 5 * lead, len(part))).round(0)
        files.append(part[part["file_date"] >= days[0]])
    fc = pd.concat(files, ignore_index=True)[["file_date", "zone", "ts_utc", "forecast_mw"]]
    state = fc.groupby(["file_date", "ts_utc"], as_index=False)["forecast_mw"].sum().assign(zone="NYISO")
    fc = pd.concat([fc, state], ignore_index=True)
    return extras.drop(columns=["local_date", "local_hour"]), fc


def explore_inputs(frame: pd.DataFrame, market: str = "pjm", seed: int = 2) -> dict:
    """Market-wide demand, the operator's demand forecast and a temperature forecast for every
    hour `frame` covers, in the shape the exploratory inputs are read in."""
    from ppf.ingest import tempfc
    rng = np.random.default_rng(seed)
    stamps = pd.DatetimeIndex(sorted(frame["ts_utc"].unique()))
    hour = stamps.tz_convert(markets.MARKETS[market].tz).hour
    demand = 30000 + 5000 * np.sin((hour - 16) / 24 * 2 * np.pi) + rng.normal(0, 300, len(stamps))
    load = pd.DataFrame({"ts_utc": stamps, "demand_mw": demand.round(0),
                         "forecast_mw": (demand + rng.normal(0, 500, len(stamps))).round(0)})
    temps = pd.DataFrame({"ts_utc": stamps, "temp_f": (55 + 10 * np.sin((hour - 15) / 24 * 2 * np.pi)
                                                         + rng.normal(0, 3, len(stamps))).round(1)})
    temps["public_utc"] = tempfc.public_at(temps["ts_utc"])
    return {"demand": load, "temps": temps}
