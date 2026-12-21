"""Case studies (docs/plan.md, Q7): Winter Storm Uri in ERCOT and Winter Storm Elliott in PJM and
NYISO, at the finest price resolution each source has."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import clean, config, markets, spikes, store
from .results import Results, fmt_int, fmt_num, fmt_pct, fmt_usd


@dataclass(frozen=True)
class Case:
    key: str
    title: str
    markets: tuple[str, ...]
    start: date
    end: date
    cap: float | None                       # price counted as "at the cap", where the plan sets one
    cities: tuple[tuple[str, float, float], ...]   # (name, lat, lon) for temperature


CASES = {
    "uri": Case("uri", "Winter Storm Uri", ("ercot",), date(2021, 2, 10), date(2021, 2, 20), 8900.0, (
        ("Dallas", 32.78, -96.80), ("Houston", 29.76, -95.37), ("San Antonio", 29.42, -98.49),
        ("Austin", 30.27, -97.74))),
    "elliott": Case("elliott", "Winter Storm Elliott", ("pjm", "nyiso"), date(2022, 12, 22), date(2022, 12, 26), None, (
        ("Chicago", 41.88, -87.63), ("Columbus", 39.96, -83.00), ("Pittsburgh", 40.44, -79.99),
        ("Philadelphia", 39.95, -75.17), ("Washington", 38.91, -77.04), ("Richmond", 37.54, -77.44),
        ("New York City", 40.71, -74.01), ("Albany", 42.65, -73.76), ("Buffalo", 42.89, -78.88))),
}
# market -> datasets holding its finest real-time prices, and the day-ahead ones
FINE = {"ercot": ["rt15"], "pjm": ["eia_rt_5min_hubs", "eia_rt_5min_zones"]}
DAY_AHEAD = {"ercot": ["da"], "pjm": ["eia_da_hr_hubs", "eia_da_hr_zones"]}
# EIA's copy of ERCOT load has no rows for February 10 to 18, 2021, so ERCOT's own archive is used.
LOAD = {"ercot": ("load", "ERCOT"), "pjm": ("eia_load_act_hr", "PJM Total")}
LEVELS = (1000.0, 5000.0)
ERCOT_OFFER_CAP = 9000.0     # ERCOT's system-wide offer cap in February 2021


def _in_window(df: pd.DataFrame, case: Case) -> pd.DataFrame:
    return df[(df["local_date"] >= pd.Timestamp(case.start)) & (df["local_date"] <= pd.Timestamp(case.end))]


def window_hours(case: Case, tz: str) -> pd.DatetimeIndex:
    start = pd.Timestamp(case.start, tz=tz)
    end = pd.Timestamp(case.end + timedelta(days=1), tz=tz)
    return pd.date_range(start, end, freq="h", inclusive="left").tz_convert("UTC")


def location_summary(prices: pd.DataFrame, case: Case, tz: str) -> pd.DataFrame:
    """Per location inside the window: first interval at or above its threshold, hours at or above
    the threshold, $1,000, $5,000 and the cap, the peak and when, and the mean price.
    `prices` needs zone, ts_utc, lbmp, interval_min, threshold and local_date."""
    win = _in_window(prices, case).sort_values(["zone", "ts_utc"], kind="stable")
    hours = win["interval_min"] / 60.0
    hit = win["lbmp"] >= win["threshold"]
    g = win.groupby("zone", observed=True, sort=False)
    out = pd.DataFrame({
        "first_hit": win[hit].groupby("zone", observed=True)["ts_utc"].min(),
        "hours_spike": hours.where(hit, 0.0).groupby(win["zone"], observed=True).sum(),
        "hours_1000": hours.where(win["lbmp"] >= LEVELS[0], 0.0).groupby(win["zone"], observed=True).sum(),
        "hours_5000": hours.where(win["lbmp"] >= LEVELS[1], 0.0).groupby(win["zone"], observed=True).sum(),
        "hours_cap": (hours.where(win["lbmp"] >= case.cap, 0.0).groupby(win["zone"], observed=True).sum()
                      if case.cap else np.nan),
        "peak": g["lbmp"].max(),
        "peak_at": win.loc[g["lbmp"].idxmax(), ["zone", "ts_utc"]].set_index("zone")["ts_utc"],
        "rt_mean": (win["lbmp"] * hours).groupby(win["zone"], observed=True).sum() / hours.groupby(win["zone"], observed=True).sum(),
        "threshold": g["threshold"].first(),
        "intervals": g.size(),
    })
    out = out.reindex(win["zone"].drop_duplicates().tolist()).rename_axis("zone").reset_index()
    out = out.sort_values(["first_hit", "zone"], kind="stable", na_position="last").reset_index(drop=True)
    out["order"] = out["first_hit"].rank(method="min")
    return out


def longest_run(prices: pd.DataFrame, level: float) -> dict:
    """The longest unbroken run of intervals at or above `level` in one location's prices: its
    length in hours, the start of its first interval and the end of its last. A missing interval
    breaks a run."""
    df = prices.sort_values("ts_utc", kind="stable")
    step = pd.to_timedelta(df["interval_min"], unit="m")
    at = df["lbmp"] >= level
    if not at.any():
        return {"hours": 0.0, "start": None, "end": None}
    new_run = ~at | ~at.shift(fill_value=False) | (df["ts_utc"].diff() != step)
    run_id = new_run.cumsum()[at]
    hours = (df.loc[at, "interval_min"] / 60.0).groupby(run_id).sum()
    best = hours.idxmax()                       # the earliest run wins a tie
    rows = df.loc[at][run_id == best]
    return {"hours": float(hours[best]), "start": rows["ts_utc"].iloc[0],
            "end": rows["ts_utc"].iloc[-1] + pd.Timedelta(minutes=int(rows["interval_min"].iloc[-1]))}


def hourly_frames(prices: pd.DataFrame, case: Case, tz: str) -> tuple[pd.DatetimeIndex, dict[str, list]]:
    """For the replay: each location's mean price in every hour of the window, None where missing."""
    hours = window_hours(case, tz)
    win = _in_window(prices, case)
    mean = win.groupby([win["zone"], win["ts_utc"].dt.floor("h")], observed=True)["lbmp"].mean()
    frames = {}
    for zone in win["zone"].drop_duplicates():
        values = mean.loc[zone].reindex(hours)
        frames[zone] = [None if pd.isna(v) else float(v) for v in values]
    return hours, frames


def day_ahead_summary(da: pd.DataFrame, hours: pd.DatetimeIndex, frames: dict[str, list],
                      thresholds: dict[str, float]) -> pd.DataFrame:
    """Per location over the window's hours: mean day-ahead price, mean day-ahead minus real-time,
    and how many real-time spike hours the day-ahead price for that hour had already reached."""
    rows = []
    for zone, rt_values in frames.items():
        rt = pd.Series(rt_values, index=hours, dtype=float)
        d = da[da["zone"] == zone].set_index("ts_utc")["da"].reindex(hours)
        both = rt.notna() & d.notna()
        level = thresholds[zone]
        rt_spike = both & (rt >= level)
        da_spike = both & (d >= level)
        rows.append({
            "zone": zone, "da_mean": float(d[both].mean()), "rt_hourly_mean": float(rt[both].mean()),
            "gap_mean": float((d - rt)[both].mean()), "rt_spike_hours": int(rt_spike.sum()),
            "da_spike_hours": int(da_spike.sum()),
            "da_caught": float((rt_spike & da_spike).sum() / rt_spike.sum()) if rt_spike.any() else np.nan,
        })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------------------------
# Run on the stored data
# ---------------------------------------------------------------------------------------------

def when(ts: pd.Timestamp, tz: str) -> str:
    """A UTC time as market local time in words: "February 15 at 2:15 p.m."."""
    local = ts.tz_convert(tz)
    hour = local.hour % 12 or 12
    half = "a.m." if local.hour < 12 else "p.m."
    return f"{local:%B} {local.day} at {hour}:{local.minute:02d} {half}"


def fine_prices(market: str, case: Case) -> pd.DataFrame:
    """The market's finest real-time prices from 35 days before the window to its end, with the
    Q1 threshold computed from each location's own prior 30 days."""
    m = markets.MARKETS[market]
    lo = pd.Timestamp(case.start - timedelta(days=35), tz="UTC")
    hi = pd.Timestamp(case.end + timedelta(days=2), tz="UTC")
    if market == "nyiso":
        df = store.read_table("nyiso_rt5m")[["zone", "ts_utc", "lbmp"]]
        df = df.assign(zone=df["zone"].astype(str), interval_min=5)
    else:
        df = pd.concat([store.read(market, d, "ts_utc, zone, lbmp, interval_min") for d in FINE[market]],
                       ignore_index=True)
    df = df[(df["ts_utc"] >= lo) & (df["ts_utc"] < hi) & df["zone"].isin(m.keys)]
    df = clean.drop_duplicates(df, ["zone", "ts_utc"]).sort_values(["zone", "ts_utc"], kind="stable").reset_index(drop=True)
    df = pd.concat([df, clean.local_parts(df["ts_utc"], m.tz)], axis=1)
    return spikes.flag(df)


def day_ahead(market: str, hours: pd.DatetimeIndex) -> pd.DataFrame:
    if market == "nyiso":
        df = store.read_table("nyiso_hourly")[["zone", "ts_utc", "da"]]
        df = df.assign(zone=df["zone"].astype(str))
    else:
        df = pd.concat([store.read(market, d, "ts_utc, zone, lbmp") for d in DAY_AHEAD[market]], ignore_index=True)
        df = clean.drop_duplicates(df, ["zone", "ts_utc"]).rename(columns={"lbmp": "da"})
    return df[(df["ts_utc"] >= hours[0]) & (df["ts_utc"] <= hours[-1])]


def load(market: str, hours: pd.DatetimeIndex) -> pd.Series:
    """Hourly system load in MW over the window, as the operator published it."""
    if market == "nyiso":
        df = store.read_table("nyiso_hourly")[["ts_utc", "nyca_load_mw"]].drop_duplicates("ts_utc")
        return df.set_index("ts_utc")["nyca_load_mw"].reindex(hours)
    dataset, area = LOAD[market]
    df = store.read(market, dataset, "ts_utc, zone, load_mw", where=f"zone = '{area}'")
    return clean.drop_duplicates(df, ["zone", "ts_utc"]).set_index("ts_utc")["load_mw"].reindex(hours)


def temperatures(case: Case, hours: pd.DatetimeIndex) -> dict[str, pd.Series]:
    df = store.read("cases", f"weather_{case.key}", "ts_utc, zone, temp_f")
    return {name: df[df["zone"] == name].set_index("ts_utc")["temp_f"].reindex(hours) for name, _, _ in case.cities}


def _values(series, decimals: int = 2) -> list:
    return [None if v is None or pd.isna(v) else round(float(v), decimals) for v in series]


def build_market(case: Case, market: str, res: Results, src: str) -> dict:
    m = markets.MARKETS[market]
    k = f"cases.{case.key}.{market}"
    name = m.name
    prices = fine_prices(market, case)
    summary = location_summary(prices, case, m.tz)
    hours, frames = hourly_frames(prices, case, m.tz)
    thresholds = dict(zip(summary["zone"], summary["threshold"]))
    da = day_ahead(market, hours)
    da_sum = day_ahead_summary(da, hours, frames, thresholds)
    summary = summary.merge(da_sum, on="zone", how="left")
    system_load = load(market, hours)

    hit = summary[summary["first_hit"].notna()]
    res.add(f"{k}.locations", int(len(summary)), fmt_int(len(summary)), src, f"{name} locations in the case study")
    res.add(f"{k}.locations_hit", int(len(hit)), fmt_int(len(hit)), src,
            "locations with at least one interval at or above their spike threshold")
    res.add(f"{k}.interval_minutes", int(prices["interval_min"].iloc[0]), fmt_int(prices["interval_min"].iloc[0]), src,
            "minutes per real-time price interval")
    if len(hit):
        first, last = hit.iloc[0], hit.iloc[-1]
        res.add(f"{k}.first_zone", first["zone"], m.location(first["zone"]).label, src, "first location hit")
        res.add(f"{k}.first_hit", str(first["first_hit"]), when(first["first_hit"], m.tz), src,
                f"when it was hit, {m.clock} time")
        res.add(f"{k}.last_zone", last["zone"], m.location(last["zone"]).label, src, "last location hit")
        res.add(f"{k}.last_hit", str(last["first_hit"]), when(last["first_hit"], m.tz), src,
                f"when it was hit, {m.clock} time")
        spread_min = (last["first_hit"] - first["first_hit"]) / pd.Timedelta(minutes=1)
        res.add(f"{k}.hit_spread_minutes", float(spread_min), fmt_int(spread_min), src,
                "minutes between the first and the last location being hit")
    top = summary.loc[summary["peak"].idxmax()]
    res.add(f"{k}.peak", float(top["peak"]), fmt_usd(top["peak"]), src, "highest interval price at any location")
    res.add(f"{k}.peak_zone", top["zone"], m.location(top["zone"]).label, src, "where the highest price was")
    res.add(f"{k}.peak_at", str(top["peak_at"]), when(top["peak_at"], m.tz), src, f"when, {m.clock} time")
    for col, what in (("hours_spike", "hours at or above the spike threshold"),
                      ("hours_1000", "hours at or above $1,000"), ("hours_5000", "hours at or above $5,000"),
                      ("hours_cap", "hours at or above $8,900, counted as at the cap")):
        if col == "hours_cap" and case.cap is None:
            continue
        res.add(f"{k}.{col}.mean", float(summary[col].mean()), fmt_num(summary[col].mean(), 1), src,
                f"{what}, mean across locations")
        res.add(f"{k}.{col}.max", float(summary[col].max()), fmt_num(summary[col].max(), 1), src,
                f"{what}, most at any location")
        res.add(f"{k}.{col}.min", float(summary[col].min()), fmt_num(summary[col].min(), 1), src,
                f"{what}, fewest at any location")
    ref = summary[summary["zone"] == m.reference].iloc[0]
    ref_label = m.location(m.reference).label
    for col, what in (("hours_spike", "hours at or above the spike threshold"), ("hours_1000", "hours at or above $1,000"),
                      ("hours_5000", "hours at or above $5,000"), ("hours_cap", "hours at the cap")):
        if col == "hours_cap" and case.cap is None:
            continue
        res.add(f"{k}.ref.{col}", float(ref[col]), fmt_num(ref[col], 1), src, f"{what} at {ref_label}")
    window_hours_n = len(hours)
    res.add(f"{k}.window_hours", int(window_hours_n), fmt_int(window_hours_n), src, "hours in the window")
    res.add(f"{k}.ref.share_spike", float(ref["hours_spike"] / window_hours_n), fmt_pct(ref["hours_spike"] / window_hours_n, 0),
            src, f"share of the window at or above the spike threshold at {ref_label}")
    res.add(f"{k}.ref.threshold", float(ref["threshold"]), fmt_usd(ref["threshold"], 0), src,
            f"spike threshold at {ref_label} on the first day of the window")
    baseline = prices[(prices["zone"] == m.reference) & (prices["local_date"] == pd.Timestamp(case.start))]["baseline"].iloc[0]
    res.add(f"{k}.ref.baseline", float(baseline), fmt_usd(baseline), src,
            f"median price at {ref_label} over the 30 days before the window")
    res.add(f"{k}.ref.rt_mean", float(ref["rt_mean"]), fmt_usd(ref["rt_mean"]), src,
            f"mean real-time price at {ref_label} over the window")
    res.add(f"{k}.ref.multiple", float(ref["rt_mean"] / baseline), fmt_int(ref["rt_mean"] / baseline), src,
            "mean real-time price over the window as a multiple of the prior 30-day median")
    res.add(f"{k}.ref.da_mean", float(ref["da_mean"]), fmt_usd(ref["da_mean"]), src,
            f"mean day-ahead price at {ref_label} for the same hours")
    res.add(f"{k}.ref.gap_mean", float(ref["gap_mean"]), fmt_usd(ref["gap_mean"]), src,
            f"mean day-ahead minus real-time at {ref_label} over the window")
    res.add(f"{k}.ref.rt_spike_hours", int(ref["rt_spike_hours"]), fmt_int(ref["rt_spike_hours"]), src,
            f"hours whose mean real-time price was at or above the threshold at {ref_label}")
    res.add(f"{k}.ref.da_spike_hours", int(ref["da_spike_hours"]), fmt_int(ref["da_spike_hours"]), src,
            f"hours whose day-ahead price was at or above the threshold at {ref_label}")
    if not pd.isna(ref["da_caught"]):
        res.add(f"{k}.ref.da_caught", float(ref["da_caught"]), fmt_pct(ref["da_caught"], 0), src,
                f"share of real-time spike hours at {ref_label} where the day-ahead price for that hour was also at or above the threshold")
    ref_prices = prices[prices["zone"] == m.reference]
    before = ref_prices[ref_prices["local_date"] == pd.Timestamp(case.start - timedelta(days=1))]
    n_before = int((before["lbmp"] >= before["threshold"]).sum())
    res.add(f"{k}.ref.spike_intervals_day_before", n_before, fmt_int(n_before), src,
            f"intervals at or above the threshold at {ref_label} on the day before the window")
    if case.cap is not None:
        run = longest_run(_in_window(ref_prices, case), case.cap)
        res.add(f"{k}.ref.cap_run_hours", run["hours"], fmt_num(run["hours"], 1), src,
                f"longest unbroken run at or above {fmt_usd(case.cap, 0)} at {ref_label}, hours")
        if run["start"] is not None:
            res.add(f"{k}.ref.cap_run_start", str(run["start"]), when(run["start"], m.tz), src,
                    f"when that run began, {m.clock} time")
            res.add(f"{k}.ref.cap_run_end", str(run["end"]), when(run["end"], m.tz), src,
                    f"when that run ended, {m.clock} time")
        at_cap = _in_window(prices, case)
        at_cap = at_cap[at_cap["lbmp"] >= case.cap]
        if len(at_cap):
            first_cap = at_cap["ts_utc"].min()
            res.add(f"{k}.first_cap", str(first_cap), when(first_cap, m.tz), src,
                    f"first interval at or above {fmt_usd(case.cap, 0)} at any location, {m.clock} time")
    caught_all = summary["da_caught"].dropna()
    if len(caught_all):
        res.add(f"{k}.da_caught.mean", float(caught_all.mean()), fmt_pct(caught_all.mean(), 0), src,
                "the same share, mean across locations that were hit")
    # day by day at the reference location: the day-ahead price against what real time did
    ref_rt = pd.Series(frames[m.reference], index=hours, dtype=float)
    ref_da = da[da["zone"] == m.reference].set_index("ts_utc")["da"].reindex(hours)
    local_day = hours.tz_convert(m.tz).tz_localize(None).normalize()
    daily = pd.DataFrame({"rt": ref_rt.groupby(local_day).mean(), "da": ref_da.groupby(local_day).mean()})
    for day, row in daily.iterrows():
        res.add(f"{k}.ref.day_{day:%m%d}.rt", float(row["rt"]), fmt_usd(row["rt"], 0), src,
                f"mean real-time price at {ref_label} on {day:%Y-%m-%d}")
        res.add(f"{k}.ref.day_{day:%m%d}.da", float(row["da"]), fmt_usd(row["da"], 0), src,
                f"mean day-ahead price at {ref_label} for {day:%Y-%m-%d}")
    have = system_load.dropna()
    if len(have):
        res.add(f"{k}.load_peak", float(have.max()), fmt_int(have.max()), src, "highest hourly load in the window, MW")
        res.add(f"{k}.load_peak_at", str(have.idxmax()), when(have.idxmax(), m.tz), src, f"hour beginning, {m.clock} time")
        res.add(f"{k}.load_low", float(have.min()), fmt_int(have.min()), src, "lowest hourly load in the window, MW")
        res.add(f"{k}.load_low_at", str(have.idxmin()), when(have.idxmin(), m.tz), src, f"hour beginning, {m.clock} time")
        res.add(f"{k}.load_hours_missing", int(system_load.isna().sum()), fmt_int(system_load.isna().sum()), src,
                "window hours with no load value")
        fall = -system_load.diff()
        if fall.notna().any():
            res.add(f"{k}.load_drop", float(fall.max()), fmt_int(fall.max()), src,
                    "largest fall in load from one hour to the next, MW")
            res.add(f"{k}.load_drop_at", str(fall.idxmax()), when(fall.idxmax(), m.tz), src,
                    f"the hour it fell into, hour beginning, {m.clock} time")

    win = _in_window(prices, case)
    step = int(prices["interval_min"].iloc[0])
    grid = pd.date_range(hours[0], hours[-1] + pd.Timedelta(hours=1), freq=f"{step}min", inclusive="left")
    fine = {z: _values(g.set_index("ts_utc")["lbmp"].reindex(grid)) for z, g in win.groupby("zone", observed=True)}
    locations = []
    for row in summary.itertuples():
        loc = m.location(row.zone)
        locations.append({
            "key": row.zone, "label": loc.label, "kind": loc.kind, "lat": loc.lat, "lon": loc.lon,
            "order": None if pd.isna(row.order) else int(row.order),
            "first_hit": None if pd.isna(row.first_hit) else row.first_hit.tz_convert(m.tz).strftime("%Y-%m-%dT%H:%M"),
            "peak_at": row.peak_at.tz_convert(m.tz).strftime("%Y-%m-%dT%H:%M"),
            "peak": round(float(row.peak), 2), "threshold": round(float(row.threshold), 2),
            "hours_spike": round(float(row.hours_spike), 2), "hours_1000": round(float(row.hours_1000), 2),
            "hours_5000": round(float(row.hours_5000), 2),
            "hours_cap": None if case.cap is None else round(float(row.hours_cap), 2),
            "rt_mean": round(float(row.rt_mean), 2),
            "da_mean": None if pd.isna(row.da_mean) else round(float(row.da_mean), 2),
            "gap_mean": None if pd.isna(row.gap_mean) else round(float(row.gap_mean), 2),
        })
    da_frames = {z: _values(g.set_index("ts_utc")["da"].reindex(hours)) for z, g in da[da["zone"].isin(m.keys)].groupby("zone")}
    return {
        "key": market, "name": name, "region": m.region, "clock": m.clock, "reference": m.reference,
        "locations": locations,
        "hours": [h.tz_convert(m.tz).strftime("%Y-%m-%dT%H:%M") for h in hours],
        "rt": {z: _values(v) for z, v in frames.items()}, "da": da_frames,
        "load": _values(system_load, 0),
        "fine": {"minutes": step, "series": fine},
    }


def run(res: Results, log=print) -> dict:
    """Both case studies: register their numbers and return the payload the site draws from."""
    src = "ppf.cases.run"
    res.drop_prefix("cases.")
    out = {}
    for key, case in CASES.items():
        res.add(f"cases.{key}.start", str(case.start), f"{case.start:%B} {case.start.day}, {case.start.year}", src,
                "first operating day of the window")
        res.add(f"cases.{key}.end", str(case.end), f"{case.end:%B} {case.end.day}, {case.end.year}", src,
                "last operating day of the window")
        res.add(f"cases.{key}.days", (case.end - case.start).days + 1, fmt_int((case.end - case.start).days + 1), src,
                "days in the window")
        if case.cap is not None:
            res.add(f"cases.{key}.cap_level", case.cap, fmt_usd(case.cap, 0), src, "a price at or above this counts as at the cap")
            res.add(f"cases.{key}.offer_cap", ERCOT_OFFER_CAP, fmt_usd(ERCOT_OFFER_CAP, 0), src,
                    "ERCOT's system-wide offer cap in February 2021")
        payload = {"key": key, "title": case.title, "start": str(case.start), "end": str(case.end),
                   "cap": case.cap, "markets": [build_market(case, mk, res, src) for mk in case.markets]}
        first_tz = markets.MARKETS[case.markets[0]].tz
        hours = window_hours(case, first_tz)
        temps = temperatures(case, hours)
        cities = []
        for name, lat, lon in case.cities:
            series = temps[name]
            low = series.idxmin()
            slug = name.lower().replace(" ", "_")
            res.add(f"cases.{key}.temp.{slug}.low", float(series.min()), fmt_num(series.min(), 0), src,
                    f"lowest hourly temperature at {name} in the window, degrees F")
            res.add(f"cases.{key}.temp.{slug}.low_at", str(low), when(low, first_tz), src,
                    f"when, {markets.MARKETS[case.markets[0]].clock} time")
            res.add(f"cases.{key}.temp.{slug}.hours_below_freezing", int((series < 32).sum()), fmt_int((series < 32).sum()),
                    src, f"window hours below 32 degrees F at {name}")
            cities.append({"name": name, "lat": lat, "lon": lon, "values": _values(series, 1)})
        payload["temps"] = {"hours": [h.tz_convert(first_tz).strftime("%Y-%m-%dT%H:%M") for h in hours], "cities": cities}
        out[key] = payload
        log(f"  {key}: {sum(len(m['locations']) for m in payload['markets'])} locations, {len(hours)} hours")
    import json
    config.DERIVED.mkdir(parents=True, exist_ok=True)
    for key, payload in out.items():
        (config.DERIVED / f"case_{key}.json").write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8",
                                                         newline="\n")
    return out
