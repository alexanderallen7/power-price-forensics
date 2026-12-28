"""Time handling and data quality checks.

Every time stamp in the store is the UTC start of its interval. Local wall-clock time is only
derived for reporting.
"""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import config


def localize(stamps: pd.Series, groups: pd.Series, tz: str, is_dst: pd.Series | None = None) -> pd.Series:
    """Naive local wall-clock stamps, in file order, to UTC.

    On the fall-back day one hour of wall-clock stamps appears twice. If the file says which is
    which (`is_dst`), that is used. Otherwise the first pass through the repeated hour within each
    group is daylight time and everything after the clock steps back is standard time.
    A wall time that never happened (inside the spring-forward gap) raises.
    """
    naive = pd.to_datetime(stamps).reset_index(drop=True)
    groups = pd.Series(groups).reset_index(drop=True)
    if is_dst is not None:
        flag = pd.Series(is_dst).reset_index(drop=True).to_numpy(dtype=bool)
    else:
        probe = naive.dt.tz_localize(tz, ambiguous="NaT", nonexistent="raise")
        ambiguous = probe.isna() & naive.notna()
        flag = np.ones(len(naive), dtype=bool)
        if ambiguous.any():
            sub = naive[ambiguous]
            keys = [groups[ambiguous], sub.dt.date]
            stepped_back = sub.groupby(keys).diff() <= pd.Timedelta(0)
            after = stepped_back.groupby(keys).cumsum() > 0
            flag[ambiguous.to_numpy()] = ~after.to_numpy()
    local = naive.dt.tz_localize(tz, ambiguous=flag, nonexistent="raise")
    out = local.dt.tz_convert("UTC")
    out.index = stamps.index if isinstance(stamps, pd.Series) else out.index
    return out


def read_stamps(raw: pd.Series) -> pd.Series:
    """The operators' stamps to times. Most are month first with seconds. A few files leave out the
    seconds, some only in part of the file, and one archive puts the year first."""
    raw = raw.astype(str).str.strip()
    out = pd.Series(pd.NaT, index=raw.index, dtype="datetime64[ns]")
    year_first = raw.str[4:5] == "-"
    full = raw.str.count(":") == 2
    for rows, form in ((year_first & full, "%Y-%m-%d %H:%M:%S"), (year_first & ~full, "%Y-%m-%d %H:%M"),
                       (~year_first & full, "%m/%d/%Y %H:%M:%S"), (~year_first & ~full, "%m/%d/%Y %H:%M")):
        if rows.any():
            out[rows] = pd.to_datetime(raw[rows], format=form)
    return out


def hours_in_day(day: date, tz: str) -> int:
    start = pd.Timestamp(day, tz=tz)
    end = pd.Timestamp(day + timedelta(days=1), tz=tz)
    return int((end - start) / pd.Timedelta(hours=1))


def expected_intervals(day: date, tz: str, minutes: int) -> int:
    return hours_in_day(day, tz) * 60 // minutes


def local_parts(ts_utc: pd.Series, tz: str) -> pd.DataFrame:
    """Operating day (as a midnight time stamp with no zone), hour, month, year and day of week
    in market local time."""
    local = ts_utc.dt.tz_convert(tz)
    return pd.DataFrame({
        "local_date": local.dt.tz_localize(None).dt.normalize(),
        "local_hour": local.dt.hour,
        "local_month": local.dt.month,
        "local_year": local.dt.year,
        "local_dow": local.dt.dayofweek,
    }, index=ts_utc.index)


# ---------------------------------------------------------------------------------------------
# Quality checks. Each returns a table of exceptions with what was found. The action taken for
# each kind is fixed in docs/plan.md, Q5.
# ---------------------------------------------------------------------------------------------

def find_duplicates(df: pd.DataFrame, keys: list[str], value_cols: list[str]) -> pd.DataFrame:
    """Rows sharing a key. `conflict` is True when the duplicated rows disagree on a value."""
    dup = df[df.duplicated(keys, keep=False)]
    if dup.empty:
        return pd.DataFrame(columns=keys + ["n_rows", "conflict"])
    grouped = dup.groupby(keys, sort=True)
    out = grouped.size().rename("n_rows").to_frame()
    out["conflict"] = grouped[value_cols].nunique().gt(1).any(axis=1)
    return out.reset_index()


def drop_duplicates(df: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    """Keep the last row in file order for each key."""
    return df[~df.duplicated(keys, keep="last")]


def find_missing_intervals(df: pd.DataFrame, tz: str, minutes: int, zones: list[str],
                           start: date, end: date) -> pd.DataFrame:
    """Zone-days whose count of distinct on-grid intervals differs from what the calendar expects."""
    parts = local_parts(df["ts_utc"], tz)
    found = (df.assign(local_date=parts["local_date"])
             .groupby(["zone", "local_date"])["ts_utc"].nunique())
    days = list(pd.date_range(start, end, freq="D"))
    expected = {d: expected_intervals(d.date(), tz, minutes) for d in days}
    rows = []
    for zone in zones:
        for d in days:
            n = int(found.get((zone, d), 0))
            if n != expected[d]:
                rows.append({"zone": zone, "local_date": d.date(), "expected": expected[d], "found": n,
                             "missing": expected[d] - n})
    return pd.DataFrame(rows, columns=["zone", "local_date", "expected", "found", "missing"])


def find_extreme_prices(df: pd.DataFrame, limit: float = config.EXTREME_PRICE) -> pd.DataFrame:
    return df[df["lbmp"].abs() >= limit]


def find_energy_disagreement(df: pd.DataFrame, tolerance: float = config.ENERGY_TOLERANCE) -> pd.DataFrame:
    """Intervals where the energy price implied by different zones differs by more than rounding."""
    implied = df["lbmp"] - df["losses"] - df["congestion"]
    g = implied.groupby(df["ts_utc"])
    spread = (g.max() - g.min()).rename("spread")
    return spread[spread > tolerance + 1e-6].reset_index()


def compare_hourly(five_min: pd.DataFrame, hourly: pd.DataFrame,
                   tolerance: float = config.HOURLY_RECON_TOLERANCE) -> pd.DataFrame:
    """Hours where the plain mean of on-grid 5-minute prices is far from the published hourly price."""
    mine = (five_min.assign(hour=five_min["ts_utc"].dt.floor("h"))
            .groupby(["zone", "hour"], observed=True)["lbmp"].agg(["mean", "size"])
            .rename(columns={"mean": "mean_5min", "size": "n_5min"}))
    theirs = hourly.rename(columns={"ts_utc": "hour", "lbmp": "published"}).set_index(["zone", "hour"])["published"]
    both = mine.join(theirs, how="inner")
    both["diff"] = both["mean_5min"] - both["published"]
    return both[both["diff"].abs() > tolerance].reset_index()
