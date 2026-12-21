"""Phase 1: the NYISO study. Answers Q1 to Q5 of docs/plan.md and registers every number cited."""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from . import config, decompose, drivers, panel, spikes, spreads, store
from .results import Results, fmt_int, fmt_num, fmt_pct, fmt_usd, slug

ZONES = config.NYISO_ZONE_ORDER
START = pd.Timestamp(config.START)
SRC = "ppf.nyiso_study"


def letter(zone: str) -> str:
    return config.zone_letter(zone)


def label(zone: str) -> str:
    return config.zone_label(zone)


def _local(ts: pd.Timestamp) -> pd.Timestamp:
    return ts.tz_convert(config.NYISO_TZ)


# ---------------------------------------------------------------------------------------------
# Build tables
# ---------------------------------------------------------------------------------------------

def build(res: Results, log=print) -> None:
    qlog = panel.QualityLog()
    rt = panel.build_rt5m(qlog)
    log(f"5-minute table: {len(rt):,} rows")
    hourly = panel.build_hourly(rt, qlog)
    log(f"hourly table: {len(hourly):,} rows")
    store.write_table("nyiso_rt5m", rt)
    store.write_table("nyiso_hourly", hourly)
    config.QUALITY.mkdir(parents=True, exist_ok=True)
    frame = qlog.frame()
    frame.to_csv(config.QUALITY / "nyiso_exceptions.csv", index=False)
    store.write_table("t_quality", frame)
    q5(frame, res)


# ---------------------------------------------------------------------------------------------
# Q1: spikes
# ---------------------------------------------------------------------------------------------

def q1(rt: pd.DataFrame, res: Results, tables: dict) -> pd.DataFrame:
    src = f"{SRC}.q1"
    flagged = spikes.flag(rt)
    rep = flagged[flagged["local_date"] >= START].copy()
    rep["tier"] = spikes.tier(rep["lbmp"])
    sp = rep[rep["spike"]].copy()
    sp["cls"] = decompose.classify(sp["energy"], sp["losses"], sp["threshold"])
    n_all, n_sp = len(rep), len(sp)
    stamps_all = rep["ts_utc"].nunique()
    stamps_sp = sp["ts_utc"].nunique()

    res.add("nyiso.q1.zone_intervals", n_all, fmt_int(n_all), src, "zone-intervals analyzed, 2021 to 2025")
    res.add("nyiso.q1.intervals", stamps_all, fmt_int(stamps_all), src, "distinct 5-minute intervals")
    res.add("nyiso.q1.spike_intervals", n_sp, fmt_int(n_sp), src, "zone-intervals meeting rule S1")
    res.add("nyiso.q1.spike_share", n_sp / n_all, fmt_pct(n_sp / n_all, 2), src, "share of zone-intervals")
    res.add("nyiso.q1.spike_stamps", stamps_sp, fmt_int(stamps_sp), src, "intervals with at least one zone in spike")
    res.add("nyiso.q1.spike_stamp_share", stamps_sp / stamps_all, fmt_pct(stamps_sp / stamps_all, 1), src,
            "share of intervals with at least one zone in spike")
    res.add("nyiso.q1.raised_bar_share", float((rep["threshold"] > config.SPIKE_FLOOR).mean()),
            fmt_pct(float((rep["threshold"] > config.SPIKE_FLOOR).mean()), 1), src,
            "share of zone-intervals where 3x baseline, not $200, set the bar")

    for i, level in enumerate(config.SEVERITY_TIERS, 1):
        n = int((sp["tier"] >= i).sum())
        res.add(f"nyiso.q1.ge{int(level)}", n, fmt_int(n), src, f"S1 spike zone-intervals at or above ${level:,.0f}")
    r1 = int(spikes.fixed_level(rep).sum())
    r2 = int(spikes.monthly_percentile(rep).sum())
    res.add("nyiso.q1.r1_intervals", r1, fmt_int(r1), src, "robustness R1: zone-intervals at or above $200")
    res.add("nyiso.q1.r1_minus_s1", r1 - n_sp, fmt_int(r1 - n_sp), src,
            "at or above $200 but under 3x baseline (expensive-fuel periods)")
    res.add("nyiso.q1.r2_intervals", r2, fmt_int(r2), src, "robustness R2: above the zone-month 99th percentile")

    # By zone
    years = (config.END.year - config.START.year + 1)
    ev = spikes.events(sp)
    ev["local_start"] = ev["start_utc"].dt.tz_convert(config.NYISO_TZ).dt.tz_localize(None)
    by_zone = pd.DataFrame({
        "intervals": rep.groupby("zone", observed=True).size(),
        "spikes": sp.groupby("zone", observed=True).size(),
        "r1": spikes.fixed_level(rep).groupby(rep["zone"], observed=True).sum(),
        "ge500": (sp["tier"] >= 1).groupby(sp["zone"], observed=True).sum(),
        "ge1000": (sp["tier"] >= 2).groupby(sp["zone"], observed=True).sum(),
        "events": ev.groupby("zone", observed=True).size(),
        "max_price": rep.groupby("zone", observed=True)["lbmp"].max(),
        "mean_price": rep.groupby("zone", observed=True)["lbmp"].mean(),
    }).reindex(ZONES)
    by_zone["share"] = by_zone["spikes"] / by_zone["intervals"]
    by_zone["hours_per_year"] = by_zone["spikes"] * 5 / 60 / years
    by_zone["events_per_year"] = by_zone["events"] / years
    tables["spike_zone"] = by_zone.reset_index().rename(columns={"index": "zone"})
    for zone, r in by_zone.iterrows():
        k = f"nyiso.q1.zone.{letter(zone)}"
        res.add(f"{k}.spikes", int(r["spikes"]), fmt_int(r["spikes"]), src, f"{label(zone)}: S1 spike intervals")
        res.add(f"{k}.share", float(r["share"]), fmt_pct(r["share"], 2), src, f"{label(zone)}: share of intervals")
        res.add(f"{k}.hours_per_year", float(r["hours_per_year"]), fmt_num(r["hours_per_year"], 0), src,
                f"{label(zone)}: spike hours per year")
        res.add(f"{k}.events", int(r["events"]), fmt_int(r["events"]), src, f"{label(zone)}: spike events")
        res.add(f"{k}.mean_price", float(r["mean_price"]), fmt_usd(r["mean_price"]), src,
                f"{label(zone)}: mean 5-minute real-time price")
    top, bottom = by_zone["spikes"].idxmax(), by_zone["spikes"].idxmin()
    res.add("nyiso.q1.top_zone", label(top), label(top), src, "zone with the most spike intervals")
    res.add("nyiso.q1.bottom_zone", label(bottom), label(bottom), src, "zone with the fewest spike intervals")
    ratio = by_zone.loc[top, "spikes"] / by_zone.loc[bottom, "spikes"]
    res.add("nyiso.q1.top_to_bottom", float(ratio), fmt_num(ratio, 1), src, "most-spiking zone over least-spiking zone")

    # By year, month, hour, weekday
    by_year = sp.groupby("local_year").size()
    tables["spike_zone_year"] = (sp.groupby(["zone", "local_year"], observed=True).size()
                                 .rename("spikes").reset_index())
    for y, n in by_year.items():
        res.add(f"nyiso.q1.year.{y}.spikes", int(n), fmt_int(n), src, f"S1 spike zone-intervals in {y}")
        res.add(f"nyiso.q1.year.{y}.share", float(n / n_sp), fmt_pct(n / n_sp, 0), src, f"share of all spikes in {y}")
    peak_year = int(by_year.idxmax())
    res.add("nyiso.q1.peak_year", peak_year, str(peak_year), src, "year with the most spikes")

    by_month = sp.groupby("local_month").size().reindex(range(1, 13), fill_value=0)
    by_hour = sp.groupby("local_hour").size().reindex(range(24), fill_value=0)
    tables["spike_month"] = by_month.rename("spikes").reset_index()
    tables["spike_hour"] = by_hour.rename("spikes").reset_index()
    tables["spike_month_hour"] = (sp.groupby(["local_month", "local_hour"]).size().rename("spikes").reset_index())
    tables["spike_ym"] = (sp.assign(ym=sp["local_date"].dt.strftime("%Y-%m"))
                          .groupby(["zone", "ym"], observed=True).size().rename("spikes").reset_index())
    winter = by_month[[12, 1, 2]].sum() / n_sp
    summer = by_month[[6, 7, 8]].sum() / n_sp
    res.add("nyiso.q1.winter_share", float(winter), fmt_pct(winter, 0), src, "share of spikes in Dec to Feb")
    res.add("nyiso.q1.summer_share", float(summer), fmt_pct(summer, 0), src, "share of spikes in Jun to Aug")
    res.add("nyiso.q1.shoulder_share", float(1 - winter - summer), fmt_pct(1 - winter - summer, 0), src,
            "share of spikes in spring and fall")
    evening = by_hour[16:21].sum() / n_sp
    res.add("nyiso.q1.evening_share", float(evening), fmt_pct(evening, 0), src, "share of spikes from 4 p.m. to 9 p.m.")
    res.add("nyiso.q1.evening_hours_share", 5 / 24, fmt_pct(5 / 24, 0), src, "those five hours as a share of the day")
    peak_hour = int(by_hour.idxmax())
    res.add("nyiso.q1.peak_hour", peak_hour, f"{peak_hour % 12 or 12} {'p.m.' if peak_hour >= 12 else 'a.m.'}", src,
            "local hour with the most spikes")
    weekend = sp["local_dow"] >= 5
    rate_weekend = weekend.sum() / (rep["local_dow"] >= 5).sum()
    rate_weekday = (~weekend).sum() / (rep["local_dow"] < 5).sum()
    tables["spike_dow"] = sp.groupby("local_dow").size().rename("spikes").reset_index()
    res.add("nyiso.q1.weekday_rate", float(rate_weekday), fmt_pct(rate_weekday, 2), src, "spike rate Monday to Friday")
    res.add("nyiso.q1.weekend_rate", float(rate_weekend), fmt_pct(rate_weekend, 2), src, "spike rate Saturday and Sunday")

    # Extremes
    hi = rep.loc[rep["lbmp"].idxmax()]
    lo = rep.loc[rep["lbmp"].idxmin()]
    res.add("nyiso.q1.max_price", float(hi["lbmp"]), fmt_usd(hi["lbmp"]), src,
            f"highest 5-minute zonal price: {label(hi['zone'])}, interval starting {_local(hi['ts_utc']):%Y-%m-%d %H:%M} local")
    res.add("nyiso.q1.max_price_zone", label(hi["zone"]), label(hi["zone"]), src, "zone of the highest price")
    res.add("nyiso.q1.max_price_when", f"{_local(hi['ts_utc']):%Y-%m-%d %H:%M}",
            f"{_local(hi['ts_utc']):%B} {_local(hi['ts_utc']).day}, {_local(hi['ts_utc']).year}", src,
            "local date of the highest price")
    res.add("nyiso.q1.max_price_congestion", float(hi["congestion"]), fmt_usd(hi["congestion"]), src,
            "congestion component of the highest price")
    res.add("nyiso.q1.min_price", float(lo["lbmp"]), fmt_usd(lo["lbmp"]), src,
            f"lowest 5-minute zonal price: {label(lo['zone'])}, interval starting {_local(lo['ts_utc']):%Y-%m-%d %H:%M} local")

    # Events
    res.add("nyiso.q1.events", len(ev), fmt_int(len(ev)), src, "spike events (zone-level, merged at gaps up to 15 minutes)")
    res.add("nyiso.q1.event_median_min", float(ev["minutes"].median()), fmt_num(ev["minutes"].median(), 0), src,
            "median event length in minutes")
    res.add("nyiso.q1.event_p90_min", float(ev["minutes"].quantile(0.9)), fmt_num(ev["minutes"].quantile(0.9), 0), src,
            "90th percentile event length in minutes")
    short = float((ev["minutes"] <= 15).mean())
    res.add("nyiso.q1.event_share_le15", short, fmt_pct(short, 0), src, "share of events lasting 15 minutes or less")
    one = float((ev["n_intervals"] == 1).mean())
    res.add("nyiso.q1.event_share_single", one, fmt_pct(one, 0), src, "share of events that are a single 5-minute interval")
    longest = ev.loc[ev["minutes"].idxmax()]
    res.add("nyiso.q1.event_longest_hours", float(longest["minutes"] / 60), fmt_num(longest["minutes"] / 60, 1), src,
            f"longest event: {label(longest['zone'])}, starting {longest['local_start']:%Y-%m-%d %H:%M} local")
    res.add("nyiso.q1.event_longest_zone", label(longest["zone"]), label(longest["zone"]), src, "zone of the longest event")
    res.add("nyiso.q1.event_longest_when", f"{longest['local_start']:%Y-%m-%d}",
            f"{longest['local_start']:%B} {longest['local_start'].day}, {longest['local_start'].year}", src,
            "local start date of the longest event")
    tables["events"] = ev
    tables["event_minutes"] = (ev["minutes"].clip(upper=240).value_counts().sort_index()
                               .rename("events").rename_axis("minutes").reset_index())
    store.write_table("nyiso_spikes", sp)
    store.write_table("nyiso_flagged_days", rep.groupby(["zone", "local_date"], observed=True)
                      .agg(threshold=("threshold", "first"), baseline=("baseline", "first"),
                           spikes=("spike", "sum"), max_price=("lbmp", "max")).reset_index())
    return rep


# ---------------------------------------------------------------------------------------------
# Q2: anatomy
# ---------------------------------------------------------------------------------------------

def q2(sp: pd.DataFrame, res: Results, tables: dict) -> None:
    src = f"{SRC}.q2"
    n = len(sp)
    by_zone = decompose.anatomy(sp, "zone").set_index("zone").reindex(ZONES)
    by_year = decompose.anatomy(sp, "local_year").set_index("local_year")
    overall = decompose.anatomy(sp.assign(all="all"), "all").iloc[0]
    tables["anatomy_zone"] = by_zone.reset_index()
    tables["anatomy_year"] = by_year.reset_index()
    for year, row in by_year.iterrows():
        res.add(f"nyiso.q2.year.{int(year)}.share_system", float(row["share_system"]), fmt_pct(row["share_system"], 0), src,
                f"{int(year)}: share of spikes classed system-wide")
        res.add(f"nyiso.q2.year.{int(year)}.share_congestion", float(row["share_congestion"]),
                fmt_pct(row["share_congestion"], 0), src, f"{int(year)}: share of spikes classed local congestion")

    for cls, name in (("system", "system-wide"), ("congestion", "local congestion"), ("losses", "losses-tipped")):
        share = float(overall[f"share_{cls}"])
        res.add(f"nyiso.q2.share_{cls}", share, fmt_pct(share, 0 if cls != "losses" else 1), src,
                f"share of spike zone-intervals classed {name}")
    for col in ("energy", "congestion", "losses"):
        share = float(overall[f"{col}_dollar_share"])
        res.add(f"nyiso.q2.dollar_share_{col}", share, fmt_pct(share, 0), src,
                f"{col} dollars as a share of all spike-interval price dollars")
        res.add(f"nyiso.q2.mean_{col}", float(overall[f"mean_{col}"]), fmt_usd(overall[f"mean_{col}"], 0), src,
                f"mean {col} component in a spike interval")
    res.add("nyiso.q2.mean_price", float(overall["mean_lbmp"]), fmt_usd(overall["mean_lbmp"], 0), src,
            "mean price in a spike interval")
    res.add("nyiso.q2.median_price", float(overall["median_lbmp"]), fmt_usd(overall["median_lbmp"], 0), src,
            "median price in a spike interval")
    for zone, r in by_zone.iterrows():
        k = f"nyiso.q2.zone.{letter(zone)}"
        res.add(f"{k}.share_system", float(r["share_system"]), fmt_pct(r["share_system"], 0), src,
                f"{label(zone)}: share of spikes classed system-wide")
        res.add(f"{k}.share_congestion", float(r["share_congestion"]), fmt_pct(r["share_congestion"], 0), src,
                f"{label(zone)}: share of spikes classed local congestion")
        res.add(f"{k}.mean_congestion", float(r["mean_congestion"]), fmt_usd(r["mean_congestion"], 0), src,
                f"{label(zone)}: mean congestion component in a spike")
    upstate = sp[sp["zone"].isin(["WEST", "GENESE", "CENTRL", "NORTH", "MHK VL"])]
    downstate = sp[sp["zone"].isin(["HUD VL", "MILLWD", "DUNWOD", "N.Y.C.", "LONGIL"])]
    res.add("nyiso.q2.upstate_share_system", float((upstate["cls"] == "system").mean()),
            fmt_pct(float((upstate["cls"] == "system").mean()), 0), src, "zones A to E: share of spikes classed system-wide")
    res.add("nyiso.q2.downstate_share_congestion", float((downstate["cls"] == "congestion").mean()),
            fmt_pct(float((downstate["cls"] == "congestion").mean()), 0), src,
            "zones G to K: share of spikes classed local congestion")

    width = decompose.breadth(sp)
    tables["breadth"] = width.rename("stamps").rename_axis("zones").reset_index()
    total = int(width.sum())
    res.add("nyiso.q2.breadth_one", float(width.get(1, 0) / total), fmt_pct(width.get(1, 0) / total, 0), src,
            "share of spike intervals with exactly one zone in spike")
    res.add("nyiso.q2.breadth_all", float(width.get(11, 0) / total), fmt_pct(width.get(11, 0) / total, 0), src,
            "share of spike intervals with all 11 zones in spike")
    few = float(width[width.index <= 3].sum() / total)
    res.add("nyiso.q2.breadth_le3", few, fmt_pct(few, 0), src, "share of spike intervals with three or fewer zones in spike")

    cond, jac = decompose.co_spike(sp, ZONES)
    tables["co_spike"] = (cond.rename_axis("given").reset_index()
                          .melt(id_vars="given", var_name="other", value_name="p"))
    tables["co_spike_jaccard"] = (jac.rename_axis("a").reset_index().melt(id_vars="a", var_name="b", value_name="jaccard"))
    pairs = [("LONGIL", "N.Y.C."), ("N.Y.C.", "LONGIL"), ("MILLWD", "DUNWOD"), ("WEST", "N.Y.C."), ("N.Y.C.", "WEST"),
             ("WEST", "GENESE"), ("LONGIL", "WEST"), ("CAPITL", "N.Y.C."), ("N.Y.C.", "CAPITL")]
    for given, other in pairs:
        p = float(cond.loc[given, other])
        res.add(f"nyiso.q2.cospike.{letter(other)}_given_{letter(given)}", p, fmt_pct(p, 0), src,
                f"P({label(other)} in spike | {label(given)} in spike)")
    li_alone = sp[sp["zone"] == "LONGIL"]["ts_utc"].isin(
        sp.groupby("ts_utc")["zone"].nunique().loc[lambda s: s == 1].index).mean()
    res.add("nyiso.q2.li_alone_share", float(li_alone), fmt_pct(float(li_alone), 0), src,
            "share of Long Island spike intervals where no other zone is in spike")


# ---------------------------------------------------------------------------------------------
# Q3: causes, and whether day-ahead saw it coming
# ---------------------------------------------------------------------------------------------

def driver_table(rep5: pd.DataFrame, hourly: pd.DataFrame) -> pd.DataFrame:
    """Zone-hours in the study window with the spike outcome and every driver from the plan."""
    counts = (rep5.assign(hour=rep5["ts_utc"].dt.floor("h")).groupby(["zone", "hour"], observed=True)["spike"]
              .sum().rename("spike_intervals").reset_index().rename(columns={"hour": "ts_utc"}))
    h = hourly[hourly["local_date"] >= START].merge(counts, on=["zone", "ts_utc"], how="left")
    h["spike_intervals"] = h["spike_intervals"].fillna(0).astype(int)
    h["spike"] = h["spike_intervals"] > 0
    h["load_pct"] = drivers.rank_within(h, "load_mw", "zone")
    # Published actual load runs a steady few percent above the forecast in every hour and year
    # (see the amendment log in docs/plan.md). The error is measured relative to that gap.
    h["error_raw_pct"] = drivers.forecast_error_pct(h["nyca_load_mw"], h["nyca_forecast_mw"])
    offset = float(h.drop_duplicates("ts_utc")["error_raw_pct"].median())
    h["error_pct"] = h["error_raw_pct"] - offset
    h.attrs["error_offset"] = offset
    h["load_bin"] = drivers.load_bin(h["load_pct"])
    h["error_bin"] = drivers.error_bin(h["error_pct"])
    h["error_raw_bin"] = drivers.error_bin(h["error_raw_pct"])
    h["temp_bin"] = drivers.temp_bin(h["temp_f"])
    h["hour_block"] = drivers.hour_block(h["local_hour"])
    h["season"] = drivers.season(h["local_month"])
    quart = ["lowest quarter", "second quarter", "third quarter", "highest quarter"]
    h["wind_bin"] = pd.qcut(h["wind_share"], 4, labels=quart)
    h["gas_bin"] = pd.qcut(h["gas_share"], 4, labels=quart)
    cuts = h["wind_change_mw"].quantile([0.25, 0.75]).to_numpy()
    h["wind_change_bin"] = pd.cut(h["wind_change_mw"], [-np.inf, cuts[0], cuts[1], np.inf],
                                  labels=["falling", "steady", "rising"])
    h.attrs["wind_change_cuts"] = [float(c) for c in cuts]
    return h


TERM_LABELS = {
    "load_pct": "Zone load, one standard deviation higher",
    "error_pct": "Load above forecast, one standard deviation more",
    "gas_share": "Gas share of generation, one standard deviation higher",
    "wind_share": "Wind share of generation, one standard deviation higher",
    "wind_change_mw": "Wind output rising from the hour before, one standard deviation more",
    "temp_bin=<20": "Temperature below 20 degrees F",
    "temp_bin=20-40": "Temperature 20 to 40 degrees F",
    "temp_bin=75-85": "Temperature 75 to 85 degrees F",
    "temp_bin=>=85": "Temperature 85 degrees F or above",
    "hour_block=6-9": "6 a.m. to 10 a.m.",
    "hour_block=10-15": "10 a.m. to 4 p.m.",
    "hour_block=16-20": "4 p.m. to 9 p.m.",
    "hour_block=21-23": "9 p.m. to midnight",
    "season=winter": "Winter",
    "season=summer": "Summer",
    "season=fall": "Fall",
}
TERM_BASES = {"temp_bin": "against 40 to 75 degrees F", "hour_block": "against midnight to 6 a.m.", "season": "against spring"}

DRIVER_BINS = {
    "load_bin": ("0-50", "Zone load, percentile of its own 2021 to 2025 range"),
    "error_bin": ("-1 to 1", "Statewide load minus forecast, % of forecast, relative to the usual gap"),
    "error_raw_bin": ("-1 to 1", "Statewide load minus forecast, % of forecast, as published"),
    "temp_bin": ("40-75", "Temperature at the zone's load center, deg F"),
    "hour_block": ("0-5", "Hour of day, local"),
    "season": ("spring", "Season"),
    "wind_bin": ("lowest quarter", "Wind share of statewide generation"),
    "gas_bin": ("lowest quarter", "Gas and dual-fuel share of statewide generation"),
    "wind_change_bin": ("steady", "Change in wind output from the previous hour"),
}


def q3(rep5: pd.DataFrame, hourly: pd.DataFrame, res: Results, tables: dict) -> pd.DataFrame:
    src = f"{SRC}.q3"
    h = driver_table(rep5, hourly)
    n, n_sp = len(h), int(h["spike"].sum())
    res.add("nyiso.q3.zone_hours", n, fmt_int(n), src, "zone-hours analyzed")
    res.add("nyiso.q3.spike_hours", n_sp, fmt_int(n_sp), src, "zone-hours containing at least one S1 spike interval")
    res.add("nyiso.q3.spike_hour_rate", n_sp / n, fmt_pct(n_sp / n, 2), src, "share of zone-hours with a spike")

    rows = []
    for col, (base, title) in DRIVER_BINS.items():
        t = drivers.rate_by_bin(h, col, base=base)
        t = t.rename(columns={col: "bin"}).assign(driver=col, title=title, base=base)
        rows.append(t)
        for r in t.itertuples():
            key = slug(r.bin)
            res.add(f"nyiso.q3.rate.{col}.{key}", float(r.rate), fmt_pct(r.rate, 2), src,
                    f"spike-hour rate when {title} is {r.bin}")
            if str(r.bin) != base:
                res.add(f"nyiso.q3.ratio.{col}.{key}", float(r.ratio_to_base), fmt_num(r.ratio_to_base, 1), src,
                        f"spike-hour rate when {title} is {r.bin}, relative to {base}")
    tables["driver_rates"] = pd.concat(rows, ignore_index=True)[
        ["driver", "title", "bin", "base", "n", "spikes", "rate", "ratio_to_base"]].astype({"bin": str})

    err = h["error_pct"]
    offset = h.attrs["error_offset"]
    res.add("nyiso.q3.error_offset", offset, fmt_pct(offset / 100, 1), src,
            "median gap between published actual statewide load and the day-ahead forecast")
    res.add("nyiso.q3.error_mean_abs", float(err.abs().mean()), fmt_pct(float(err.abs().mean()) / 100, 1), src,
            "mean absolute statewide load forecast error, relative to the usual gap")
    res.add("nyiso.q3.error_mean_in_spike", float(h.loc[h["spike"], "error_pct"].mean()),
            fmt_pct(float(h.loc[h["spike"], "error_pct"].mean()) / 100, 1), src,
            "mean statewide load forecast error in spike hours, relative to the usual gap (positive: load above forecast)")
    res.add("nyiso.q3.error_mean_otherwise", float(h.loc[~h["spike"], "error_pct"].mean()),
            fmt_pct(float(h.loc[~h["spike"], "error_pct"].mean()) / 100, 1), src,
            "mean statewide load forecast error in all other hours, relative to the usual gap")

    h["day"] = h["local_date"]
    fit = drivers.fit_logit(
        h, continuous=["load_pct", "error_pct", "wind_share", "gas_share", "wind_change_mw"],
        categorical={"temp_bin": "40-75", "hour_block": "0-5", "season": "spring"}, cluster="day")
    tables["logit"] = fit
    res.add("nyiso.q3.logit_n", fit.attrs["n"], fmt_int(fit.attrs["n"]), src, "zone-hours in the logistic regression")
    res.add("nyiso.q3.logit_events", fit.attrs["events"], fmt_int(fit.attrs["events"]), src, "spike hours in the regression")
    res.add("nyiso.q3.logit_pseudo_r2", fit.attrs["pseudo_r2"], fmt_num(fit.attrs["pseudo_r2"], 2), src,
            "McFadden pseudo R-squared")
    for group, base in TERM_BASES.items():
        res.add(f"nyiso.q3.term_base.{group}", base, base, src, "comparison group for these regression terms")
    for r in fit.itertuples():
        key = slug(r.term)
        res.add(f"nyiso.q3.or.{key}", float(r.odds_ratio), fmt_num(r.odds_ratio, 2), src,
                f"odds ratio for {r.term}" + (" (per one standard deviation)" if not np.isnan(r.sd) else ""))
        res.add(f"nyiso.q3.term.{key}", TERM_LABELS[r.term], TERM_LABELS[r.term], src, "plain name of the regression term")
        res.add(f"nyiso.q3.or_ci.{key}", f"{r.ci_low:.4g} to {r.ci_high:.4g}",
                f"{fmt_num(r.ci_low, 2)} to {fmt_num(r.ci_high, 2)}", src, f"95% interval for the {r.term} odds ratio")

    # Did the day-ahead price see it coming? Rule H1 on hourly prices.
    hf = drivers.flag_hourly(hourly[["zone", "ts_utc", "local_date", "local_year", "da", "rt"]].dropna())
    hf = hf[hf["local_date"] >= START]
    warn = drivers.day_ahead_warning(hf)
    res.add("nyiso.q3.h1_spike_hours", warn["rt_spike_hours"], fmt_int(warn["rt_spike_hours"]), src,
            "zone-hours where the hourly real-time price met rule H1")
    res.add("nyiso.q3.h1_share", warn["rt_spike_hours"] / warn["hours"], fmt_pct(warn["rt_spike_hours"] / warn["hours"], 2),
            src, "share of zone-hours meeting H1")
    res.add("nyiso.q3.da_spike_hours", warn["da_spike_hours"], fmt_int(warn["da_spike_hours"]), src,
            "zone-hours where the day-ahead price was at or above the H1 threshold")
    res.add("nyiso.q3.da_hits", warn["hits"], fmt_int(warn["hits"]), src, "real-time spike hours the day-ahead price also flagged")
    res.add("nyiso.q3.da_recall", warn["recall"], fmt_pct(warn["recall"], 0), src,
            "share of real-time spike hours where day-ahead was also at spike level")
    res.add("nyiso.q3.da_miss", 1 - warn["recall"], fmt_pct(1 - warn["recall"], 0), src,
            "share of real-time spike hours where day-ahead was below spike level")
    res.add("nyiso.q3.da_precision", warn["precision"], fmt_pct(warn["precision"], 0), src,
            "share of day-ahead spike-level hours that were real-time spike hours")
    res.add("nyiso.q3.da_elevated_share", warn["elevated_share"], fmt_pct(warn["elevated_share"], 0), src,
            "share of real-time spike hours where day-ahead was above its trailing 30-day 90th percentile")
    res.add("nyiso.q3.da_elevated_base", warn["elevated_base_rate"], fmt_pct(warn["elevated_base_rate"], 0), src,
            "share of all hours where day-ahead was above its trailing 30-day 90th percentile")
    res.add("nyiso.q3.da_over_rt", warn["median_da_over_rt"], fmt_pct(warn["median_da_over_rt"], 0), src,
            "median day-ahead price as a share of the real-time price in spike hours")
    res.add("nyiso.q3.median_rt_in_spike", warn["median_rt_in_spike"], fmt_usd(warn["median_rt_in_spike"], 0), src,
            "median real-time price in H1 spike hours")
    res.add("nyiso.q3.median_da_in_spike", warn["median_da_in_spike"], fmt_usd(warn["median_da_in_spike"], 0), src,
            "median day-ahead price in H1 spike hours")
    by = []
    for key, name in (("zone", "zone"), ("local_year", "year")):
        for value, g in hf.groupby(key, observed=True):
            by.append({"by": name, "value": str(value), **drivers.day_ahead_warning(g)})
    tables["da_warning"] = pd.DataFrame(by)
    for r in tables["da_warning"].itertuples():
        if r.by == "year":
            res.add(f"nyiso.q3.da_recall.{r.value}", float(r.recall), fmt_pct(r.recall, 0), src,
                    f"day-ahead recall of real-time spike hours in {r.value}")
    store.write_table("nyiso_hourly_flagged", hf)
    return h


# ---------------------------------------------------------------------------------------------
# Q4: convergence
# ---------------------------------------------------------------------------------------------

def q4(hourly: pd.DataFrame, res: Results, tables: dict) -> None:
    src = f"{SRC}.q4"
    h = hourly[(hourly["local_date"] >= START)].dropna(subset=["da", "rt"]).copy()
    h["season"] = drivers.season(h["local_month"])
    h["all"] = "all"
    overall = spreads.summary(h, ["all"]).iloc[0]
    res.add("nyiso.q4.zone_hours", int(overall["n"]), fmt_int(overall["n"]), src, "zone-hours with both prices")
    res.add("nyiso.q4.mean", float(overall["mean"]), fmt_usd(overall["mean"]), src,
            "mean day-ahead minus real-time, all zone-hours")
    res.add("nyiso.q4.median", float(overall["median"]), fmt_usd(overall["median"]), src, "median day-ahead minus real-time")
    res.add("nyiso.q4.mean_abs", float(overall["mean_abs"]), fmt_usd(overall["mean_abs"]), src,
            "mean absolute day-ahead minus real-time")
    res.add("nyiso.q4.share_da_above", float(overall["share_da_above"]), fmt_pct(overall["share_da_above"], 0), src,
            "share of zone-hours with day-ahead above real-time")
    res.add("nyiso.q4.mean_da", float(h["da"].mean()), fmt_usd(h["da"].mean()), src, "mean day-ahead price")
    res.add("nyiso.q4.mean_rt", float(h["rt"].mean()), fmt_usd(h["rt"].mean()), src, "mean hourly real-time price")
    res.add("nyiso.q4.mean_abs_share", float(overall["mean_abs"] / h["rt"].mean()),
            fmt_pct(overall["mean_abs"] / h["rt"].mean(), 0), src, "mean absolute spread as a share of the mean real-time price")
    corr = float(np.corrcoef(h["da"], h["rt"])[0, 1])
    res.add("nyiso.q4.corr", corr, fmt_num(corr, 2), src, "correlation of hourly day-ahead and real-time prices")

    by_zone = spreads.summary(h, ["zone"]).merge(spreads.zone_tests(h), on="zone", suffixes=("", "_test"))
    tables["spread_zone"] = by_zone
    for r in by_zone.itertuples():
        k = f"nyiso.q4.zone.{letter(r.zone)}"
        res.add(f"{k}.mean", float(r.mean), fmt_usd(r.mean), src, f"{label(r.zone)}: mean day-ahead minus real-time")
        res.add(f"{k}.t", float(r.t), fmt_num(r.t, 1), src, f"{label(r.zone)}: Newey-West t-statistic, daily means, 7 lags")
        res.add(f"{k}.mean_abs", float(r.mean_abs), fmt_usd(r.mean_abs), src, f"{label(r.zone)}: mean absolute spread")
    n_sig = int((by_zone["p"] < 0.05).sum())
    res.add("nyiso.q4.zones_significant", n_sig, str(n_sig), src, "zones (of 11) whose mean spread differs from zero at 5%")
    n_pos = int((by_zone["mean"] > 0).sum())
    res.add("nyiso.q4.zones_positive", n_pos, str(n_pos), src, "zones (of 11) with a positive mean spread")
    widest = by_zone.loc[by_zone["mean"].abs().idxmax()]
    res.add("nyiso.q4.widest_zone", label(widest["zone"]), label(widest["zone"]), src, "zone with the largest mean spread in absolute terms")

    by_year = spreads.summary(h, ["local_year"])
    tables["spread_year"] = by_year
    for r in by_year.itertuples():
        res.add(f"nyiso.q4.year.{r.local_year}.mean", float(r.mean), fmt_usd(r.mean), src, f"mean spread in {r.local_year}")
        res.add(f"nyiso.q4.year.{r.local_year}.mean_abs", float(r.mean_abs), fmt_usd(r.mean_abs), src,
                f"mean absolute spread in {r.local_year}")
    tables["spread_season"] = spreads.summary(h, ["season"])
    tables["spread_hour"] = spreads.summary(h, ["local_hour"])
    tables["spread_zone_year"] = spreads.summary(h, ["zone", "local_year"])

    grid = spreads.zone_hour_grid(h)
    tables["spread_grid"] = grid
    n_cells, n_keep = len(grid), int(grid["significant"].sum())
    res.add("nyiso.q4.grid_cells", n_cells, str(n_cells), src, "zone-by-hour cells tested")
    res.add("nyiso.q4.grid_significant", n_keep, str(n_keep), src,
            "cells whose mean spread differs from zero after Benjamini-Hochberg at 5%")
    res.add("nyiso.q4.grid_significant_positive", int((grid["significant"] & (grid["mean"] > 0)).sum()),
            str(int((grid["significant"] & (grid["mean"] > 0)).sum())), src, "surviving cells with day-ahead above real-time")
    res.add("nyiso.q4.grid_significant_negative", int((grid["significant"] & (grid["mean"] < 0)).sum()),
            str(int((grid["significant"] & (grid["mean"] < 0)).sum())), src, "surviving cells with real-time above day-ahead")
    hi, lo = grid.loc[grid["mean"].idxmax()], grid.loc[grid["mean"].idxmin()]
    res.add("nyiso.q4.grid_max", float(hi["mean"]), fmt_usd(hi["mean"]), src,
            f"largest cell mean: {label(hi['zone'])}, hour {int(hi['local_hour'])}")
    res.add("nyiso.q4.grid_min", float(lo["mean"]), fmt_usd(lo["mean"]), src,
            f"smallest cell mean: {label(lo['zone'])}, hour {int(lo['local_hour'])}")

    # Spread in H1 spike hours against all other hours
    hf = store.read_table("nyiso_hourly_flagged")
    s = spreads.spread(hf)
    in_spike, other = s[hf["rt_spike"]], s[~hf["rt_spike"]]
    res.add("nyiso.q4.mean_in_spike", float(in_spike.mean()), fmt_usd(in_spike.mean()), src,
            "mean day-ahead minus real-time in H1 spike hours")
    res.add("nyiso.q4.mean_outside_spike", float(other.mean()), fmt_usd(other.mean()), src,
            "mean day-ahead minus real-time in all other hours")
    res.add("nyiso.q4.share_da_above_outside_spike", float((other > 0).mean()), fmt_pct(float((other > 0).mean()), 0), src,
            "share of non-spike hours with day-ahead above real-time")
    total_gap = float(s.sum())
    res.add("nyiso.q4.spike_hours_share_of_shortfall", float(-in_spike.sum() / other.sum()) if other.sum() > 0 else 0.0,
            fmt_pct(float(-in_spike.sum() / other.sum()) if other.sum() > 0 else 0.0, 0), src,
            "real-time excess in spike hours as a share of the day-ahead premium earned in all other hours")
    res.add("nyiso.q4.total_gap_sign", "positive" if total_gap > 0 else "negative",
            "positive" if total_gap > 0 else "negative", src, "sign of the summed spread over all zone-hours")


# ---------------------------------------------------------------------------------------------
# Q5: data quality
# ---------------------------------------------------------------------------------------------

def register_plan(res: Results) -> None:
    """Thresholds fixed in docs/plan.md, registered so pages can cite them like any other number."""
    src = "ppf.config"
    res.drop_prefix("plan.")
    res.add("plan.spike_floor", config.SPIKE_FLOOR, fmt_usd(config.SPIKE_FLOOR, 0), src, "spike rule: dollar floor")
    res.add("plan.spike_mult", config.SPIKE_MULT, fmt_num(config.SPIKE_MULT, 0), src, "spike rule: multiple of the trailing median")
    res.add("plan.baseline_days", config.BASELINE_DAYS, str(config.BASELINE_DAYS), src, "spike rule: days in the trailing median")
    res.add("plan.baseline_min_days", config.BASELINE_MIN_DAYS, str(config.BASELINE_MIN_DAYS), src,
            "spike rule: fewest prior days with data for a baseline")
    res.add("plan.event_gap", config.EVENT_GAP_MIN, str(config.EVENT_GAP_MIN), src, "events: largest gap in minutes merged into one event")
    res.add("plan.tier1", config.SEVERITY_TIERS[0], fmt_usd(config.SEVERITY_TIERS[0], 0), src, "first severity tier")
    res.add("plan.tier2", config.SEVERITY_TIERS[1], fmt_usd(config.SEVERITY_TIERS[1], 0), src, "second severity tier")
    res.add("plan.r2_pct", config.R2_PERCENTILE, f"{config.R2_PERCENTILE:.0f}th", src, "robustness rule R2 percentile")
    res.add("plan.da_pctl", config.DA_ELEVATED_PCTL, f"{config.DA_ELEVATED_PCTL:.0f}th", src, "day-ahead 'elevated' percentile")
    res.add("plan.hac_lags", config.HAC_LAGS, str(config.HAC_LAGS), src, "Newey-West lags, in days")
    res.add("plan.fdr", config.FDR_ALPHA, fmt_pct(config.FDR_ALPHA, 0), src, "false discovery rate")
    res.add("plan.missing_flag", config.MISSING_FLAG, str(config.MISSING_FLAG), src, "missing intervals that flag a zone-day")
    res.add("plan.extreme", config.EXTREME_PRICE, fmt_usd(config.EXTREME_PRICE, 0), src, "prices at or beyond this are logged")
    res.add("plan.energy_tol", config.ENERGY_TOLERANCE, fmt_usd(config.ENERGY_TOLERANCE), src, "allowed disagreement in implied energy price")
    res.add("plan.recon_tol", config.HOURLY_RECON_TOLERANCE, fmt_usd(config.HOURLY_RECON_TOLERANCE, 0), src,
            "5-minute mean against hourly price: logged beyond this")
    res.add("plan.zones", len(ZONES), str(len(ZONES)), src, "NYISO load zones")
    res.add("plan.proxies", len(config.NYISO_PROXIES), str(len(config.NYISO_PROXIES)), src, "NYISO proxy buses, not analyzed")
    res.add("plan.cold", 20, "20", src, "cold temperature bin edge, deg F")
    res.add("plan.hot", 85, "85", src, "hot temperature bin edge, deg F")
    res.add("plan.error_big", 3, "3", src, "large forecast error bin edge, percent")


def q5(quality: pd.DataFrame, res: Results) -> None:
    src = f"{SRC}.q5"
    res.drop_prefix("nyiso.q5.")
    res.drop_prefix("nyiso.q5detail.")
    res.drop_prefix("nyiso.q5action.")
    res.drop_prefix("nyiso.data.")
    register_plan(res)
    for r in quality.itertuples():
        res.add(f"nyiso.q5.{r.dataset}.{r.check}", int(r.n), fmt_int(r.n), src, r.found)
        res.add(f"nyiso.q5action.{r.dataset}.{r.check}", r.action, r.action, src, "what was done about it")
        if isinstance(r.detail, str) and r.detail:
            res.add(f"nyiso.q5detail.{r.dataset}.{r.check}", r.detail, r.detail, src, "detail for the check of the same name")
    manifest = json.loads((config.LAKE / "manifest.json").read_text())
    rows = sum(v["rows"] for k, v in manifest.items() if k.startswith("nyiso/"))
    res.add("nyiso.data.rows", rows, fmt_int(rows), src, "rows in the NYISO store, six datasets, Dec 2020 to Dec 2025")
    res.add("nyiso.data.rows_millions", rows / 1e6, fmt_num(rows / 1e6, 1), src, "the same in millions")
    res.add("nyiso.data.partitions", len(manifest), fmt_int(len(manifest)), src, "Parquet partitions")
    raw = json.loads((config.RAW / "manifest.json").read_text())
    data_files = [k for k in raw["files"] if k.split("/")[0] in ("nyiso", "weather")]
    res.add("nyiso.data.raw_files", len(data_files), fmt_int(len(data_files)), src,
            "price, load, forecast, fuel and weather files downloaded and checksummed")
    res.add("nyiso.data.revisions", len(raw["revisions"]), fmt_int(len(raw["revisions"])), src,
            "source files whose content changed between downloads")


# ---------------------------------------------------------------------------------------------

def analyze(res: Results, log=print) -> dict:
    rt = store.read_table("nyiso_rt5m")
    hourly = store.read_table("nyiso_hourly")
    for col in ("zone",):
        rt[col] = pd.Categorical(rt[col], categories=ZONES)
        hourly[col] = pd.Categorical(hourly[col], categories=ZONES)
    res.drop_prefix("nyiso.q1.")
    res.drop_prefix("nyiso.q2.")
    res.drop_prefix("nyiso.q3.")
    res.drop_prefix("nyiso.q4.")
    tables: dict[str, pd.DataFrame] = {}
    rep = q1(rt, res, tables)
    log("Q1 spikes done")
    sp = store.read_table("nyiso_spikes")
    sp["zone"] = pd.Categorical(sp["zone"], categories=ZONES)
    q2(sp, res, tables)
    log("Q2 anatomy done")
    q3(rep, hourly, res, tables)
    log("Q3 causes done")
    q4(hourly, res, tables)
    log("Q4 convergence done")
    for name, table in tables.items():
        store.write_table(f"t_{name}", table)
    return tables
