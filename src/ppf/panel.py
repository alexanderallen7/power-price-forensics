"""Build the NYISO analysis tables from the Parquet store, logging every data exception on the way.

Two tables come out:
  - nyiso_rt5m:   one row per load zone and on-grid 5-minute interval
  - nyiso_hourly: one row per load zone and hour, with day-ahead and real-time prices, load,
                  load forecast, temperature and the statewide fuel mix
"""
from __future__ import annotations

import pandas as pd

from . import clean, config, store
from .results import fmt_usd

TZ = config.NYISO_TZ
ZONES = config.NYISO_ZONE_ORDER
KEYS = ["zone", "ts_utc"]


class QualityLog:
    """Collects exceptions for data/quality/nyiso_exceptions.csv."""

    def __init__(self):
        self.rows: list[dict] = []
        self.counts: dict[str, int] = {}

    def add(self, check: str, dataset: str, found: str, action: str, n: int, detail: str = "") -> None:
        self.rows.append({"check": check, "dataset": dataset, "found": found, "action": action,
                          "n": int(n), "detail": detail})
        self.counts[f"{dataset}.{check}"] = int(n)

    def frame(self) -> pd.DataFrame:
        return pd.DataFrame(self.rows, columns=["check", "dataset", "found", "action", "n", "detail"])


def _ordered(dataset: str, columns: str) -> pd.DataFrame:
    """Read a whole dataset in file order (month, then row within the month's file)."""
    con = store.connect()
    try:
        sql = (f"SELECT {columns} FROM read_parquet('{store.glob('nyiso', dataset)}', "
               "filename = true, file_row_number = true) ORDER BY filename, file_row_number")
        df = con.sql(sql).to_arrow_table().to_pandas()
    finally:
        con.close()
    return store._utc_ns(df)


def _window(df: pd.DataFrame, col: str = "local_date") -> pd.DataFrame:
    lo, hi = pd.Timestamp(config.WARMUP_START), pd.Timestamp(config.END)
    return df[(df[col] >= lo) & (df[col] <= hi)]


def _dedupe(df: pd.DataFrame, dataset: str, values: list[str], log: QualityLog, keys=KEYS) -> pd.DataFrame:
    dup = clean.find_duplicates(df, keys, values)
    conflicts = int(dup["conflict"].sum()) if len(dup) else 0
    log.add("duplicates", dataset, f"{len(dup):,} duplicated keys, {conflicts:,} with differing values",
            "kept the last row in file order", len(dup),
            "; ".join(f"{r.zone} {r.ts_utc}" for r in dup.head(5).itertuples()) if "zone" in dup else "")
    return clean.drop_duplicates(df, keys) if len(dup) else df


def _summarize_days(rows: pd.DataFrame, limit: int = 8) -> str:
    if rows.empty:
        return ""
    by_day = rows.groupby("local_date")["missing"].agg(["size", "max"]).sort_values("max", ascending=False)
    return "; ".join(f"{d} ({int(r['size'])} zones, up to {int(r['max'])} missing)" for d, r in by_day.head(limit).iterrows())


def build_rt5m(log: QualityLog) -> pd.DataFrame:
    raw = _ordered("rt5m", "ts_utc, zone, lbmp, losses, congestion, off_grid")
    n_off = int(raw["off_grid"].sum())
    off_stamps = raw.loc[raw["off_grid"], "ts_utc"].nunique()
    log.add("off_grid_rows", "rt5m", f"{n_off:,} rows at {off_stamps:,} time stamps between the regular 5-minute marks",
            "kept in the store and flagged, left out of interval counts", n_off)
    df = raw[~raw["off_grid"]].drop(columns="off_grid")
    df = _dedupe(df, "rt5m", ["lbmp", "losses", "congestion"], log)

    bad = clean.find_energy_disagreement(df)
    log.add("energy_disagreement", "rt5m",
            f"{len(bad):,} intervals where zones imply energy prices more than ${config.ENERGY_TOLERANCE:.2f} apart",
            "energy taken as the median across locations", len(bad),
            f"largest gap ${bad['spread'].max():.2f}" if len(bad) else "")
    implied = df["lbmp"] - df["losses"] - df["congestion"]
    df = df.assign(energy=implied.groupby(df["ts_utc"]).transform("median").round(2))

    df = df[df["zone"].isin(ZONES)].copy()
    df = pd.concat([df, clean.local_parts(df["ts_utc"], TZ)], axis=1)
    df = _window(df)
    df["zone"] = pd.Categorical(df["zone"], categories=ZONES)

    report = df[df["local_date"] >= pd.Timestamp(config.START)]
    missing = clean.find_missing_intervals(report, TZ, 5, ZONES, config.START, config.END)
    short = missing[missing["missing"] > 0]
    flagged = short[short["missing"] > config.MISSING_FLAG]
    log.add("missing_intervals", "rt5m",
            f"{int(short['missing'].sum()):,} missing zone-intervals on {short['local_date'].nunique():,} days",
            "left missing, never filled", int(short["missing"].sum()), _summarize_days(short))
    log.add("days_flagged_incomplete", "rt5m",
            f"{len(flagged):,} zone-days missing more than {config.MISSING_FLAG} intervals",
            "flagged, kept", len(flagged), _summarize_days(flagged))
    extra = missing[missing["missing"] < 0]
    log.add("extra_intervals", "rt5m", f"{len(extra)} zone-days with more intervals than the calendar allows",
            "investigated" if len(extra) else "none found, nothing to do", len(extra))

    extreme = clean.find_extreme_prices(report)
    log.add("extreme_prices", "rt5m",
            f"{len(extreme):,} zone-intervals at or beyond {fmt_usd(config.EXTREME_PRICE, 0)} in either direction "
            f"(lowest {fmt_usd(report['lbmp'].min())}, highest {fmt_usd(report['lbmp'].max())})",
            "logged, nothing clipped or removed", len(extreme))
    return df.sort_values(["zone", "ts_utc"], kind="stable").reset_index(drop=True)


def _hourly_prices(dataset: str, prefix: str, log: QualityLog) -> pd.DataFrame:
    raw = _ordered(dataset, "ts_utc, zone, lbmp, losses, congestion")
    raw = _dedupe(raw, dataset, ["lbmp", "losses", "congestion"], log)
    bad = clean.find_energy_disagreement(raw)
    log.add("energy_disagreement", dataset,
            f"{len(bad):,} hours where zones imply energy prices more than ${config.ENERGY_TOLERANCE:.2f} apart",
            "energy taken as the median across locations", len(bad),
            f"largest gap ${bad['spread'].max():.2f}" if len(bad) else "")
    implied = raw["lbmp"] - raw["losses"] - raw["congestion"]
    raw = raw.assign(energy=implied.groupby(raw["ts_utc"]).transform("median").round(2))
    raw = raw[raw["zone"].isin(ZONES)]
    return raw.rename(columns={"lbmp": prefix, "losses": f"{prefix}_losses",
                               "congestion": f"{prefix}_congestion", "energy": f"{prefix}_energy"})


def build_hourly(rt5m: pd.DataFrame, log: QualityLog) -> pd.DataFrame:
    rt = _hourly_prices("rth", "rt", log)
    da = _hourly_prices("da", "da", log)
    df = rt.merge(da, on=KEYS, how="outer")
    df = pd.concat([df, clean.local_parts(df["ts_utc"], TZ)], axis=1)
    df = _window(df)

    report = df[df["local_date"] >= pd.Timestamp(config.START)]
    for name in ("rt", "da"):
        present = report.dropna(subset=[name])
        missing = clean.find_missing_intervals(present, TZ, 60, ZONES, config.START, config.END)
        short = missing[missing["missing"] != 0]
        log.add("missing_hours", "rth" if name == "rt" else "da",
                f"{int(short['missing'].clip(lower=0).sum())} missing zone-hours on {short['local_date'].nunique()} days",
                "left missing, never filled", int(short["missing"].clip(lower=0).sum()), _summarize_days(short))
        counts = present[present["zone"] == ZONES[0]].groupby("local_date").size()
        log.add("clock_change_days", "rth" if name == "rt" else "da",
                f"{int((counts == 23).sum())} days of 23 hours and {int((counts == 25).sum())} of 25",
                "kept as is: every hour is its own UTC interval", int(((counts == 23) | (counts == 25)).sum()))
        extreme = present[present[name].abs() >= config.EXTREME_PRICE]
        log.add("extreme_prices", "rth" if name == "rt" else "da",
                f"{len(extreme):,} zone-hours at or beyond {fmt_usd(config.EXTREME_PRICE, 0)} in either direction "
                f"(lowest {fmt_usd(present[name].min())}, highest {fmt_usd(present[name].max())})",
                "logged, nothing clipped or removed", len(extreme))

    recon = clean.compare_hourly(rt5m[rt5m["local_date"] >= pd.Timestamp(config.START)][["zone", "ts_utc", "lbmp"]],
                                 report[["zone", "ts_utc", "rt"]].rename(columns={"rt": "lbmp"}).dropna())
    log.add("five_minute_vs_hourly", "rt5m",
            f"{len(recon):,} zone-hours where the average of the regular 5-minute prices is more than "
            f"${config.HOURLY_RECON_TOLERANCE:.0f} from NYISO's own hourly price",
            "hourly analyses use NYISO's published hourly price", len(recon),
            f"largest gap ${recon['diff'].abs().max():,.2f}" if len(recon) else "")

    # Load
    load = _ordered("load", "ts_utc, zone, load_mw")
    load = _dedupe(load, "load", ["load_mw"], log)
    bad_load = load[load["load_mw"] <= 0]
    log.add("non_positive_load", "load", f"{len(bad_load)} zone-hours with load at or below zero",
            "set to missing", len(bad_load))
    load = load[load["load_mw"] > 0]
    df = df.merge(load, on=KEYS, how="left")
    n_missing_load = int(df.loc[df["local_date"] >= pd.Timestamp(config.START), "load_mw"].isna().sum())
    log.add("missing_load", "load", f"{n_missing_load} zone-hours with a price and no load", "left missing",
            n_missing_load)
    df["nyca_load_mw"] = df.groupby("ts_utc")["load_mw"].transform(lambda s: s.sum(min_count=len(ZONES)))

    # Load forecast: the file dated the operating day, posted the morning before.
    fc = _ordered("loadfc", "file_date, ts_utc, zone, forecast_mw")
    fc["file_date"] = pd.to_datetime(fc["file_date"])
    fc["target_date"] = fc["ts_utc"].dt.tz_convert(TZ).dt.tz_localize(None).dt.normalize()
    vintages = set(fc["file_date"].unique())
    wanted = pd.date_range(config.START, config.END, freq="D")
    absent = [d for d in wanted if d not in vintages]
    log.add("missing_forecast_files", "loadfc", f"{len(absent)} operating days with no forecast file",
            "forecast left missing for those days", len(absent),
            ", ".join(d.strftime("%Y-%m-%d") for d in absent[:12]))
    same_day = fc[fc["file_date"] == fc["target_date"]]
    same_day = clean.drop_duplicates(same_day, ["zone", "ts_utc"])
    zone_fc = same_day[same_day["zone"] != "NYISO"][["zone", "ts_utc", "forecast_mw"]]
    nyca_fc = (same_day[same_day["zone"] == "NYISO"][["ts_utc", "forecast_mw"]]
               .rename(columns={"forecast_mw": "nyca_forecast_mw"}))
    df = df.merge(zone_fc, on=KEYS, how="left").merge(nyca_fc, on="ts_utc", how="left")

    # Weather
    wx = store.read("nyiso", "weather", "ts_utc, zone, temp_f")
    wx = clean.drop_duplicates(wx, KEYS)
    df = df.merge(wx, on=KEYS, how="left")
    n_missing_wx = int(df.loc[df["local_date"] >= pd.Timestamp(config.START), "temp_f"].isna().sum())
    log.add("missing_temperature", "weather", f"{n_missing_wx:,} zone-hours with no temperature", "left missing",
            n_missing_wx)

    # Statewide fuel mix, hourly mean of on-grid 5-minute values
    fm = _ordered("fuelmix", "ts_utc, fuel, gen_mw, off_grid")
    fm = fm[~fm["off_grid"]]
    fm = clean.drop_duplicates(fm, ["fuel", "ts_utc"])
    fm["hour"] = fm["ts_utc"].dt.floor("h")
    wide = fm.pivot_table(index="hour", columns="fuel", values="gen_mw", aggfunc="mean")
    mix = pd.DataFrame({
        "gen_total_mw": wide.sum(axis=1, min_count=1),
        "wind_mw": wide["Wind"],
        "gas_mw": wide["Natural Gas"] + wide["Dual Fuel"],
        "nuclear_mw": wide["Nuclear"],
        "hydro_mw": wide["Hydro"],
    })
    mix["wind_share"] = mix["wind_mw"] / mix["gen_total_mw"]
    mix["gas_share"] = mix["gas_mw"] / mix["gen_total_mw"]
    mix["wind_change_mw"] = mix["wind_mw"].diff().where(mix.index.to_series().diff() == pd.Timedelta(hours=1))
    df = df.merge(mix.reset_index().rename(columns={"hour": "ts_utc"}), on="ts_utc", how="left")
    n_missing_mix = int(df.loc[(df["local_date"] >= pd.Timestamp(config.START)) & (df["zone"] == ZONES[0]),
                               "gen_total_mw"].isna().sum())
    log.add("missing_fuel_mix", "fuelmix", f"{n_missing_mix} hours with no fuel mix", "left missing", n_missing_mix)

    df["zone"] = pd.Categorical(df["zone"], categories=ZONES)
    return df.sort_values(["zone", "ts_utc"], kind="stable").reset_index(drop=True)
