"""Model inputs, each with the time its newest source value became public (docs/plan.md, Q8).

A forecast for operating day D has to be made before the market's day-ahead deadline on D-1.
Every feature here is built together with a second number: the latest moment any value behind it
became public. `check_public` refuses a table in which one of those moments is at or after the
deadline.

The work is done on dense arrays of shape (location, day, hour of day). A day with a repeated
hour puts the mean of the two in one cell, and a day with a missing hour leaves its cell empty.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar

from . import markets

# Day-ahead bidding deadline on the day before the operating day: hour, minute, clock.
# MISO keeps its market on Eastern Standard Time but sets this deadline in prevailing time.
DEADLINES = {
    "nyiso": (5, 0, "America/New_York"),
    "pjm": (11, 0, "America/New_York"),
    "isone": (10, 30, "America/New_York"),
    "miso": (10, 30, "America/New_York"),
    "spp": (9, 30, "America/Chicago"),
    "ercot": (10, 0, "America/Chicago"),
    "caiso": (10, 0, "America/Los_Angeles"),
}
MARGIN = 3600.0            # an hourly value is usable once its hour ended this long before the deadline
FORECAST_POSTED = 12       # a forecast file dated F counts as public at this hour on F-1
WEEK, MONTH = 7, 30
WEEK_MIN, MONTH_MIN = 4, 15
EPOCH = pd.Timestamp("1970-01-01", tz="UTC")

CALENDAR = ["hour", "dow", "month", "holiday"]
PRICE_FEATURES = CALENDAR + [
    "da_d1_h", "da_d1_mean", "da_d1_max", "da_d1_min",
    "rt_d2_h", "rt_d2_mean", "rt_d2_max",
    "prem_d2_h", "prem_d2_mean",
    "rt_am_mean", "prem_am_mean", "rt_am_last",
    "prem_h_7", "prem_h_30", "prem_7", "prem_30", "prem_sd_30", "rt_30", "rt_max_7", "da_7",
    "mk_da_d1_mean", "mk_prem_d2_mean", "mk_rt_am_mean", "da_d1_rel",
]
FULL_FEATURES = [
    "fc_h", "fc_peak", "fc_mean", "fc_chg_h", "ny_fc_h", "ny_fc_peak",
    "load_d2_h", "load_d2_peak", "ny_load_d2_peak", "fc_vs_load",
    "temp_d2_h", "temp_d2_mean", "temp_d2_max", "temp_d2_min", "temp_am_mean", "temp_am_last",
]
# The exploratory model's extra inputs (docs/plan.md, section 9): demand and the operator's demand
# forecast from Form EIA-930, and a temperature forecast made 48 hours ahead.
EXPLORE_FEATURES = [
    "ld_d2_h", "ld_d2_peak", "ld_d2_mean", "ld_am_mean", "ld_7",
    "ldfc_peak", "ldfc_mean", "ldfc_err_d2", "ldfc_err_peak_d2", "ldfc_err_7",
    "tf_h", "tf_mean", "tf_max", "tf_min", "tf_chg", "tf_vs_30",
]
DEMAND_PUBLIC = 3600.0                          # EIA requires an hour's demand within 60 minutes of its end
DEMAND_FORECAST_PUBLIC = (12, "America/New_York")   # a day's demand forecast counts as public at noon Eastern on that day
KEYS = ["zone", "ts_utc", "local_date", "local_hour"]


class LookAhead(Exception):
    """A feature used something that was not public before the deadline."""


def seconds(stamps) -> np.ndarray:
    """UTC time stamps as seconds since 1970."""
    return np.asarray((pd.DatetimeIndex(stamps) - EPOCH).total_seconds(), dtype=float)


def deadline_utc(market: str, days) -> pd.DatetimeIndex:
    """The deadline for forecasting each operating day: the market's cutoff on the day before."""
    hour, minute, tz = DEADLINES[market]
    naive = pd.DatetimeIndex(days).normalize() - pd.Timedelta(days=1) + pd.Timedelta(hours=hour, minutes=minute)
    return naive.tz_localize(tz).tz_convert("UTC")


# ---------------------------------------------------------------------------------------------
# A value and when it became public, moved through the same operations together
# ---------------------------------------------------------------------------------------------

@dataclass
class F:
    v: np.ndarray      # the value, missing where there is none
    p: np.ndarray      # seconds since 1970 when its newest input became public, missing with v

    def __post_init__(self):
        self.p = np.where(np.isnan(self.v), np.nan, self.p)


def _fmax(a: np.ndarray, axis: int) -> np.ndarray:
    """Largest value along an axis, skipping missing ones. Missing only if all are."""
    return np.fmax.reduce(a, axis=axis)


def _fmin(a: np.ndarray, axis: int) -> np.ndarray:
    return np.fmin.reduce(a, axis=axis)


def lag(f: F, days: int) -> F:
    """The value from `days` days earlier."""
    v, p = np.full_like(f.v, np.nan), np.full_like(f.p, np.nan)
    v[:, days:], p[:, days:] = f.v[:, :-days], f.p[:, :-days]
    return F(v, p)


def over_hours(f: F, how: str, where: np.ndarray | None = None) -> F:
    """One number per location and day from that day's hours."""
    v = f.v if where is None else np.where(where, f.v, np.nan)
    p = np.where(np.isnan(v), np.nan, f.p)
    n = (~np.isnan(v)).sum(axis=2)
    if how == "mean":
        out = np.where(n > 0, np.nansum(v, axis=2) / np.maximum(n, 1), np.nan)
    elif how == "max":
        out = _fmax(v, 2)
    elif how == "min":
        out = _fmin(v, 2)
    elif how == "last":      # the value that became public last
        idx = np.argmax(np.where(np.isnan(p), -np.inf, p), axis=2)
        out = np.where(n > 0, np.take_along_axis(v, idx[..., None], axis=2)[..., 0], np.nan)
    else:
        raise ValueError(how)
    return F(out, _fmax(p, 2))


def _window_sum(a: np.ndarray, width: int) -> np.ndarray:
    """Sum over the `width` days ending at each day, missing values counted as zero."""
    c = np.cumsum(np.nan_to_num(a), axis=1)
    out = c.copy()
    out[:, width:] = c[:, width:] - c[:, :-width]
    return out


def _window_view(a: np.ndarray, width: int) -> np.ndarray:
    pad = np.full((a.shape[0], width - 1) + a.shape[2:], np.nan)
    return np.lib.stride_tricks.sliding_window_view(np.concatenate([pad, a], axis=1), width, axis=1)


def roll(f: F, width: int, need: int, how: str = "mean") -> F:
    """Mean or highest value over the `width` days ending at each day. Fewer than `need` days
    with a value leaves it missing."""
    n = _window_sum((~np.isnan(f.v)).astype(float), width)
    if how == "mean":
        out = _window_sum(f.v, width) / np.maximum(n, 1)
    elif how == "max":
        out = _fmax(_window_view(f.v, width), -1)
    else:
        raise ValueError(how)
    out = np.where(n >= need, out, np.nan)
    return F(out, _fmax(_window_view(f.p, width), -1))


def pooled_sd(f: F, width: int, need: int) -> F:
    """Standard deviation of every hourly value in the `width` days ending at each day."""
    present = ~np.isnan(f.v)
    days_with = _window_sum(present.any(axis=2).astype(float), width)
    n = _window_sum(present.sum(axis=2).astype(float), width)
    total = _window_sum(np.nansum(f.v, axis=2), width)
    squares = _window_sum(np.nansum(f.v ** 2, axis=2), width)
    var = (squares - total ** 2 / np.maximum(n, 1)) / np.maximum(n - 1, 1)
    out = np.where((days_with >= need) & (n > 1), np.sqrt(np.maximum(var, 0.0)), np.nan)
    return F(out, _fmax(_window_view(_fmax(f.p, 2), width), -1))


def across(f: F) -> F:
    """The mean across locations, repeated for each of them."""
    n = (~np.isnan(f.v)).sum(axis=0, keepdims=True)
    mean = np.where(n > 0, np.nansum(f.v, axis=0, keepdims=True) / np.maximum(n, 1), np.nan)
    return F(np.broadcast_to(mean, f.v.shape).copy(), np.broadcast_to(_fmax(f.p, 0)[None], f.p.shape).copy())


def combine(a: F, b: F, op) -> F:
    return F(op(a.v, b.v), np.fmax(a.p, b.p))


# ---------------------------------------------------------------------------------------------
# Laying rows out on the grid
# ---------------------------------------------------------------------------------------------

@dataclass
class Grid:
    market: str
    zones: list[str]
    days: pd.DatetimeIndex
    zi: np.ndarray
    ti: np.ndarray
    hi: np.ndarray

    @property
    def shape(self) -> tuple[int, int, int]:
        return len(self.zones), len(self.days), 24

    def place(self, zone, ts_utc) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """Grid cell of each (zone, time). The last array says which rows fall on the grid."""
        local = pd.DatetimeIndex(ts_utc).tz_convert(markets.MARKETS[self.market].tz)
        zi = pd.Index(self.zones).get_indexer(pd.Index(zone))
        ti = self.days.get_indexer(local.tz_localize(None).normalize())
        return zi, ti, np.asarray(local.hour), (zi >= 0) & (ti >= 0)

    def cube(self, values, pub, cell=None) -> F:
        """Hourly values on the grid: the mean of whatever lands in a cell, and the latest
        publication time among them."""
        zi, ti, hi = cell if cell is not None else (self.zi, self.ti, self.hi)
        values, pub = np.asarray(values, dtype=float), np.asarray(pub, dtype=float)
        ok = ~np.isnan(values)
        at = (zi[ok], ti[ok], hi[ok])
        total, count = np.zeros(self.shape), np.zeros(self.shape)
        np.add.at(total, at, values[ok])
        np.add.at(count, at, 1.0)
        latest = np.full(self.shape, -np.inf)
        np.maximum.at(latest, at, pub[ok])
        return F(np.where(count > 0, total / np.maximum(count, 1), np.nan), np.where(count > 0, latest, np.nan))

    def day_start(self) -> np.ndarray:
        return seconds(self.days.tz_localize(markets.MARKETS[self.market].tz).tz_convert("UTC"))

    def usable_morning(self, f: F) -> np.ndarray:
        """Hours of each day that ended at least MARGIN before the deadline falling on that day,
        which is the deadline for forecasting the next day."""
        cutoff = seconds(deadline_utc(self.market, self.days + pd.Timedelta(days=1)))
        return f.p + MARGIN <= cutoff[None, :, None]


def make_grid(market: str, hourly: pd.DataFrame) -> Grid:
    zones = sorted(hourly["zone"].astype(str).unique())
    dates = pd.DatetimeIndex(hourly["local_date"])
    days = pd.date_range(dates.min(), dates.max(), freq="D")
    return Grid(market, zones, days,
                pd.Index(zones).get_indexer(hourly["zone"].astype(str)),
                days.get_indexer(dates),
                hourly["local_hour"].to_numpy())


# ---------------------------------------------------------------------------------------------
# Features
# ---------------------------------------------------------------------------------------------

def _price_features(grid: Grid, hourly: pd.DataFrame) -> dict[str, F]:
    hour_end = seconds(hourly["ts_utc"]) + 3600.0
    day_start = grid.day_start()[grid.ti]
    da = grid.cube(hourly["da"], day_start)
    rt = grid.cube(hourly["rt"], hour_end)
    prem = combine(rt, da, np.subtract)
    morning = grid.usable_morning(rt)

    da_mean, rt_mean, prem_mean = over_hours(da, "mean"), over_hours(rt, "mean"), over_hours(prem, "mean")
    out = {
        "da_d1_h": lag(da, 1),
        "da_d1_mean": lag(da_mean, 1),
        "da_d1_max": lag(over_hours(da, "max"), 1),
        "da_d1_min": lag(over_hours(da, "min"), 1),
        "rt_d2_h": lag(rt, 2),
        "rt_d2_mean": lag(rt_mean, 2),
        "rt_d2_max": lag(over_hours(rt, "max"), 2),
        "prem_d2_h": lag(prem, 2),
        "prem_d2_mean": lag(prem_mean, 2),
        "rt_am_mean": lag(over_hours(rt, "mean", morning), 1),
        "prem_am_mean": lag(over_hours(prem, "mean", morning), 1),
        "rt_am_last": lag(over_hours(rt, "last", morning), 1),
        "prem_h_7": lag(roll(prem, WEEK, WEEK_MIN), 2),
        "prem_h_30": lag(roll(prem, MONTH, MONTH_MIN), 2),
        "prem_7": lag(roll(prem_mean, WEEK, WEEK_MIN), 2),
        "prem_30": lag(roll(prem_mean, MONTH, MONTH_MIN), 2),
        "prem_sd_30": lag(pooled_sd(prem, MONTH, MONTH_MIN), 2),
        "rt_30": lag(roll(rt_mean, MONTH, MONTH_MIN), 2),
        "rt_max_7": lag(roll(over_hours(rt, "max"), WEEK, WEEK_MIN, "max"), 2),
        "da_7": lag(roll(da_mean, WEEK, WEEK_MIN), 1),
    }
    out["mk_da_d1_mean"] = across(out["da_d1_mean"])
    out["mk_prem_d2_mean"] = across(out["prem_d2_mean"])
    out["mk_rt_am_mean"] = across(out["rt_am_mean"])
    out["da_d1_rel"] = combine(out["da_d1_mean"], out["mk_da_d1_mean"], np.subtract)
    return out


def pick_forecasts(market: str, forecasts: pd.DataFrame) -> pd.DataFrame:
    """For each zone and hour, the forecast from the newest file dated before the operating day,
    next to the same file's forecast for the same hour one day earlier."""
    tz = markets.MARKETS[market].tz
    fc = forecasts[["file_date", "zone", "ts_utc", "forecast_mw"]].copy()
    fc["file_date"] = pd.to_datetime(fc["file_date"])
    local = fc["ts_utc"].dt.tz_convert(tz)
    fc["target"] = local.dt.tz_localize(None).dt.normalize()
    fc["hour"] = local.dt.hour
    fc["lead"] = (fc["target"] - fc["file_date"]).dt.days
    fc = fc.dropna(subset=["forecast_mw"])
    by_hour = (fc.groupby(["file_date", "zone", "target", "hour"], as_index=False)["forecast_mw"].mean()
               .rename(columns={"forecast_mw": "prev_mw"}))
    by_hour["target"] = by_hour["target"] + pd.Timedelta(days=1)
    ahead = fc[fc["lead"] >= 1].sort_values(["zone", "ts_utc", "lead"], kind="stable")
    newest = ahead.drop_duplicates(["zone", "ts_utc"], keep="first")
    newest = newest.merge(by_hour, on=["file_date", "zone", "target", "hour"], how="left")
    posted = newest["file_date"] - pd.Timedelta(days=1) + pd.Timedelta(hours=FORECAST_POSTED)
    newest["pub"] = seconds(posted.dt.tz_localize(tz).dt.tz_convert("UTC"))
    return newest[["zone", "ts_utc", "file_date", "forecast_mw", "prev_mw", "pub"]]


def _full_features(grid: Grid, hourly: pd.DataFrame, extras: pd.DataFrame, forecasts: pd.DataFrame) -> dict[str, F]:
    joined = hourly[["zone", "ts_utc"]].merge(extras, on=["zone", "ts_utc"], how="left", validate="m:1")
    hour_end = seconds(hourly["ts_utc"]) + 3600.0
    load = grid.cube(joined["load_mw"], hour_end)
    state_load = grid.cube(joined["nyca_load_mw"], hour_end)
    temp = grid.cube(joined["temp_f"], hour_end)
    morning = grid.usable_morning(temp)

    picked = pick_forecasts(grid.market, forecasts)
    state = picked[picked["zone"] == "NYISO"]
    zonal = picked[picked["zone"] != "NYISO"]
    zi, ti, hi, on_grid = grid.place(zonal["zone"], zonal["ts_utc"])
    cell = (zi[on_grid], ti[on_grid], hi[on_grid])
    fc = grid.cube(zonal["forecast_mw"].to_numpy()[on_grid], zonal["pub"].to_numpy()[on_grid], cell)
    prev = grid.cube(zonal["prev_mw"].to_numpy()[on_grid], zonal["pub"].to_numpy()[on_grid], cell)
    # the statewide forecast is one series, laid under every zone
    parts = []
    for name in grid.zones:
        parts.append(state.assign(zone=name))
    everywhere = pd.concat(parts, ignore_index=True) if parts else state
    zi, ti, hi, on_grid = grid.place(everywhere["zone"], everywhere["ts_utc"])
    state_fc = grid.cube(everywhere["forecast_mw"].to_numpy()[on_grid], everywhere["pub"].to_numpy()[on_grid],
                         (zi[on_grid], ti[on_grid], hi[on_grid]))

    out = {
        "fc_h": fc,
        "fc_peak": over_hours(fc, "max"),
        "fc_mean": over_hours(fc, "mean"),
        "fc_chg_h": combine(fc, prev, np.subtract),
        "ny_fc_h": state_fc,
        "ny_fc_peak": over_hours(state_fc, "max"),
        "load_d2_h": lag(load, 2),
        "load_d2_peak": lag(over_hours(load, "max"), 2),
        "ny_load_d2_peak": lag(over_hours(state_load, "max"), 2),
        "temp_d2_h": lag(temp, 2),
        "temp_d2_mean": lag(over_hours(temp, "mean"), 2),
        "temp_d2_max": lag(over_hours(temp, "max"), 2),
        "temp_d2_min": lag(over_hours(temp, "min"), 2),
        "temp_am_mean": lag(over_hours(temp, "mean", morning), 1),
        "temp_am_last": lag(over_hours(temp, "last", morning), 1),
    }
    out["fc_vs_load"] = combine(out["fc_peak"], out["load_d2_peak"], np.divide)
    return out


def at_hour_of_max(f: F, by: F) -> F:
    """Each day's value of `f` in the hour where `by` is highest."""
    idx = np.argmax(np.where(np.isnan(by.v), -np.inf, by.v), axis=2)[..., None]
    some = (~np.isnan(by.v)).any(axis=2)
    value = np.where(some, np.take_along_axis(f.v, idx, axis=2)[..., 0], np.nan)
    # which hour is picked depends on every hour of `by`, so the whole day's times count
    return F(value, np.fmax(_fmax(by.p, 2), np.take_along_axis(f.p, idx, axis=2)[..., 0]))


def _market_cube(grid: Grid, ts_utc, values, pub) -> F:
    """A market-wide hourly series laid under every location."""
    stamps = pd.DatetimeIndex(ts_utc)
    zi, ti, hi, on = grid.place(np.repeat(grid.zones[0], len(stamps)), stamps)
    one = grid.cube(np.asarray(values, dtype=float)[on], np.asarray(pub, dtype=float)[on], (zi[on], ti[on], hi[on]))
    return F(np.broadcast_to(one.v[:1], grid.shape).copy(), np.broadcast_to(one.p[:1], grid.shape).copy())


def _demand_forecast_public(market: str, ts_utc) -> np.ndarray:
    """When the demand forecast for each hour counts as public: noon Eastern on the hour's
    operating day."""
    hour, tz = DEMAND_FORECAST_PUBLIC
    local = pd.DatetimeIndex(ts_utc).tz_convert(markets.MARKETS[market].tz).tz_localize(None).normalize()
    return seconds((local + pd.Timedelta(hours=hour)).tz_localize(tz).tz_convert("UTC"))


def _explore_features(grid: Grid, more: dict) -> dict[str, F]:
    demand, temps = more["demand"], more["temps"]
    hour_end = seconds(demand["ts_utc"]) + 3600.0
    load = _market_cube(grid, demand["ts_utc"], demand["demand_mw"], hour_end + DEMAND_PUBLIC)
    fc = _market_cube(grid, demand["ts_utc"], demand["forecast_mw"], _demand_forecast_public(grid.market, demand["ts_utc"]))
    tf = _market_cube(grid, temps["ts_utc"], temps["temp_f"], seconds(temps["public_utc"]))

    load_mean = over_hours(load, "mean")
    # the newest day's forecast that was public before the deadline: yesterday's where the deadline
    # falls after noon Eastern, the day before that everywhere else
    deadline = seconds(deadline_utc(grid.market, grid.days))[None, :]
    yesterday = lag(over_hours(fc, "max"), 1)
    back = 1 if bool(np.all(np.isnan(yesterday.p) | (yesterday.p < deadline))) else 2
    ratio = combine(load, fc, np.divide)
    ratio_mean = over_hours(ratio, "mean")
    tf_mean = over_hours(tf, "mean")
    return {
        "ld_d2_h": lag(load, 2),
        "ld_d2_peak": lag(over_hours(load, "max"), 2),
        "ld_d2_mean": lag(load_mean, 2),
        "ld_am_mean": lag(over_hours(load, "mean", grid.usable_morning(load)), 1),
        "ld_7": lag(roll(load_mean, WEEK, WEEK_MIN), 2),
        "ldfc_peak": lag(over_hours(fc, "max"), back),
        "ldfc_mean": lag(over_hours(fc, "mean"), back),
        "ldfc_err_d2": lag(ratio_mean, 2),
        "ldfc_err_peak_d2": lag(at_hour_of_max(ratio, fc), 2),
        "ldfc_err_7": lag(roll(ratio_mean, WEEK, WEEK_MIN), 2),
        "tf_h": tf,
        "tf_mean": tf_mean,
        "tf_max": over_hours(tf, "max"),
        "tf_min": over_hours(tf, "min"),
        "tf_chg": combine(tf_mean, lag(tf_mean, 1), np.subtract),
        "tf_vs_30": combine(tf_mean, lag(roll(tf_mean, MONTH, MONTH_MIN), 1), np.subtract),
    }


def _holidays(days: pd.DatetimeIndex) -> np.ndarray:
    listed = USFederalHolidayCalendar().holidays(start=days.min(), end=days.max())
    return days.isin(listed).astype(int)


def check_public(market: str, X: pd.DataFrame, P: pd.DataFrame) -> None:
    """Raise unless every feature value was public before the deadline for its operating day."""
    deadline = seconds(deadline_utc(market, pd.DatetimeIndex(X["local_date"])))
    problems = []
    for name in P.columns:
        if name in CALENDAR:
            continue
        known = X[name].notna().to_numpy()
        pub = P[name].to_numpy(dtype=float)
        undated = int((known & np.isnan(pub)).sum())
        late = int((known & (pub >= deadline)).sum())
        if undated or late:
            problems.append(f"{name}: {late:,} values public at or after the deadline, {undated:,} with no time")
    if problems:
        raise LookAhead(f"{market}: " + "; ".join(problems))


def build(market: str, hourly: pd.DataFrame, extras: pd.DataFrame | None = None,
          forecasts: pd.DataFrame | None = None, check: bool = True, more: dict | None = None
          ) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Features for every row of one market's hourly table, in the order given.

    Returns (X, P). X has the row keys and the features. P has, for each feature, the time in
    seconds since 1970 (UTC) when its newest input became public. Calendar columns have none.
    `more` holds the exploratory model's inputs: "demand" (ts_utc, demand_mw, forecast_mw) and
    "temps" (ts_utc, temp_f, public_utc).
    """
    hourly = hourly.reset_index(drop=True)
    grid = make_grid(market, hourly)
    feats = _price_features(grid, hourly)
    names = list(PRICE_FEATURES)
    if extras is not None:
        feats.update(_full_features(grid, hourly, extras, forecasts))
        names += FULL_FEATURES
    if more is not None:
        feats.update(_explore_features(grid, more))
        names += EXPLORE_FEATURES

    dates = pd.DatetimeIndex(hourly["local_date"])
    X = hourly[KEYS].copy()
    X["zone"] = X["zone"].astype(str)
    X["hour"] = hourly["local_hour"].to_numpy()
    X["dow"] = dates.dayofweek
    X["month"] = dates.month
    X["holiday"] = _holidays(dates)
    P = pd.DataFrame({name: np.nan for name in CALENDAR}, index=X.index)
    cols_x, cols_p = {}, {}
    for name in names:
        if name in CALENDAR:
            continue
        f = feats[name]
        at = (grid.zi, grid.ti, grid.hi) if f.v.ndim == 3 else (grid.zi, grid.ti)
        cols_x[name], cols_p[name] = f.v[at], f.p[at]
    X = pd.concat([X, pd.DataFrame(cols_x, index=X.index)], axis=1)
    P = pd.concat([P, pd.DataFrame(cols_p, index=X.index)], axis=1)[names]
    if check:
        check_public(market, X, P)
    return X, P
