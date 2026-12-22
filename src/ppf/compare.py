"""Seven markets on one footing (docs/plan.md, Q6).

`build` reads every market's hourly day-ahead and real-time prices from the store into one table,
flags rule H1 the same way everywhere and logs every data exception. `analyze` computes the
comparison over the window all seven markets share and registers its numbers.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from . import clean, config, drivers, markets, spreads, store
from .panel import QualityLog
from .results import Results, fmt_int, fmt_num, fmt_pct, fmt_usd

KEYS = ["zone", "ts_utc"]
PARTS_TOLERANCE = 0.03
SOURCE_TOLERANCE = 0.01
FULL_DAY_HOURS = 23

# market -> day-ahead datasets, real-time datasets, minutes per real-time interval
SOURCES = {
    "ercot": (["da"], ["rt15"], 15),
    "pjm": (["eia_da_hr_hubs", "eia_da_hr_zones"], ["eia_rt_hr_hubs", "eia_rt_hr_zones"], 60),
    "miso": (["eia_da_hr_hubs"], ["eia_rt_hr_hubs"], 60),
    "spp": (["eia_da_hr_hubs"], ["eia_rt_5min_hubs"], 5),
    "caiso": (["eia_da_hr_zones"], ["eia_rt_5min_zones"], 5),
    "isone": (["eia_da_hr_hubs", "eia_da_hr_zones"], ["eia_rt_hr_hubs", "eia_rt_hr_zones"], 60),
}
SOURCE_NAME = {"nyiso": "NYISO", "ercot": "ERCOT", "pjm": "EIA", "miso": "EIA", "spp": "EIA", "caiso": "EIA",
               "isone": "EIA"}
MEASURES = ["spike_rate", "rt_mean", "da_mean", "rt_sd", "abs_change", "tail", "spread_mean", "spread_mean_abs"]


# ---------------------------------------------------------------------------------------------
# Reading the store
# ---------------------------------------------------------------------------------------------

def read_ordered(market: str, dataset: str, columns: str, lake: Path | None = None) -> pd.DataFrame:
    """A whole dataset in file order, so "keep the last row" means the last one published."""
    con = store.connect()
    try:
        sql = (f"SELECT {columns} FROM read_parquet('{store.glob(market, dataset, lake)}', "
               "filename = true, file_row_number = true) ORDER BY filename, file_row_number")
        df = con.sql(sql).to_arrow_table().to_pandas()
    finally:
        con.close()
    return store._utc_ns(df)


def _dedupe(df: pd.DataFrame, label: str, log: QualityLog) -> pd.DataFrame:
    dup = clean.find_duplicates(df, KEYS, ["lbmp"])
    conflicts = int(dup["conflict"].sum()) if len(dup) else 0
    log.add("duplicates", label, f"{len(dup):,} repeated location-times, {conflicts:,} with differing prices",
            "kept the last row in file order", len(dup))
    return clean.drop_duplicates(df, KEYS) if len(dup) else df


def _check_parts(df: pd.DataFrame, label: str, log: QualityLog) -> None:
    have = df.dropna(subset=["energy", "congestion", "losses"])
    if have.empty:
        return
    gap = (have["lbmp"] - have["energy"] - have["congestion"] - have["losses"]).abs()
    bad = int((gap > PARTS_TOLERANCE + 1e-9).sum())
    log.add("parts_vs_price", label,
            f"{bad:,} of {len(have):,} rows where price differs from energy plus congestion plus loss by more "
            f"than ${PARTS_TOLERANCE:.2f}", "logged, the published price is used", bad,
            f"largest gap ${gap.max():,.2f}" if bad else "")


def _read_prices(market: str, datasets: list[str], label: str, log: QualityLog, lake: Path | None,
                 kind: str = "") -> pd.DataFrame:
    frames = [read_ordered(market, d, "ts_utc, zone, lbmp, energy, congestion, losses", lake) for d in datasets]
    df = pd.concat(frames, ignore_index=True)
    df = df[df["zone"].isin(markets.MARKETS[market].keys)]
    df = _dedupe(df, label, log)
    fixes = _corrections(market, kind, lake)
    if fixes is not None:
        before = df.merge(fixes[KEYS + ["lbmp"]], on=KEYS, suffixes=("", "_new"))
        moved = (before["lbmp"] - before["lbmp_new"]).abs()
        df, replaced, added = apply_corrections(df, fixes)
        log.add("repriced", label,
                f"{replaced:,} prices replaced by values SPP posted later, {added:,} repriced intervals EIA's "
                f"copy did not have; {int((moved > 1).sum()):,} moved by more than $1",
                "SPP's latest revision is used", replaced + added,
                f"largest change {fmt_usd(moved.max())}" if len(moved) else "")
        log.counts[f"{label}.repriced"] = replaced
        log.counts[f"{label}.reprice_added"] = added
        log.counts[f"{label}.reprice_moved"] = int((moved > 1).sum())
        log.counts[f"{label}.reprice_largest"] = float(moved.max()) if len(moved) else 0.0
    _check_parts(df, label, log)
    return df


def apply_corrections(df: pd.DataFrame, fixes: pd.DataFrame | None) -> tuple[pd.DataFrame, int, int]:
    """Lay an operator's repriced values over the first-published ones. Returns the table, how many
    rows were replaced and how many repriced rows had no first-published row and were added."""
    if fixes is None or fixes.empty:
        return df, 0, 0
    cols = KEYS + ["lbmp", "energy", "congestion", "losses"]
    fixes = fixes[cols]
    keyed = pd.MultiIndex.from_frame(df[KEYS])
    fixed = pd.MultiIndex.from_frame(fixes[KEYS])
    stale = keyed.isin(fixed)
    replaced = int(stale.sum())
    added = int(len(fixes) - fixed.isin(keyed).sum())
    out = pd.concat([df.loc[~stale, cols], fixes], ignore_index=True)
    return out.sort_values(KEYS, kind="stable").reset_index(drop=True), replaced, added


def _corrections(market: str, kind: str, lake: Path | None) -> pd.DataFrame | None:
    """SPP posts repriced intervals. No other market in this study has such a folder."""
    if market != "spp":
        return None
    path = Path(lake or config.LAKE) / market / f"reprice_{kind}"
    if not path.exists():
        return None
    fixes = store.read(market, f"reprice_{kind}", lake=lake)
    return fixes[fixes["zone"].isin(markets.MARKETS[market].keys)]


def hourly_from_intervals(df: pd.DataFrame, minutes: int) -> tuple[pd.DataFrame, int]:
    """Plain mean of the settlement intervals in each hour. Hours with fewer than half of their
    intervals are dropped. Returns the hourly rows and how many hours were dropped."""
    hour = df["ts_utc"].dt.floor("h").rename("ts_utc")
    g = df.groupby([df["zone"], hour], observed=True)["lbmp"].agg(["mean", "size"])
    enough = g["size"] >= (60 // minutes) / 2
    out = g.loc[enough, "mean"].rename("rt").reset_index()
    return out, int((~enough).sum())


def market_hourly(market: str, log: QualityLog, lake: Path | None = None) -> pd.DataFrame:
    """One market's hourly table from the store: zone, ts_utc, da, rt."""
    da_sets, rt_sets, minutes = SOURCES[market]
    da = _read_prices(market, da_sets, f"{market} day-ahead", log, lake, "da")[KEYS + ["lbmp"]].rename(columns={"lbmp": "da"})
    rt = _read_prices(market, rt_sets, f"{market} real-time", log, lake, "rt")
    if minutes == 60:
        rt = rt[KEYS + ["lbmp"]].rename(columns={"lbmp": "rt"})
    else:
        rt, dropped = hourly_from_intervals(rt, minutes)
        log.add("thin_hours", f"{market} real-time",
                f"{dropped:,} location-hours with fewer than half of their {minutes}-minute prices",
                "no hourly real-time price for those hours", dropped)
    out = da.merge(rt, on=KEYS, how="outer").sort_values(KEYS, kind="stable").reset_index(drop=True)
    return out[["zone", "ts_utc", "da", "rt"]]


def flag(df: pd.DataFrame) -> pd.DataFrame:
    """Rule H1 on one market's hourly rows (needs zone, local_date, da, rt)."""
    return drivers.flag_hourly(df)


# ---------------------------------------------------------------------------------------------
# Measures
# ---------------------------------------------------------------------------------------------

def location_measures(f: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    """Per location (and any extra grouping): the Q6 measures on flagged hourly rows.

    Rates are per 1,000 hours that have a real-time price and a defined baseline. The spread and
    the two price means use only hours where both prices exist.
    """
    f = f.sort_values(KEYS, kind="stable")
    by_zone = f.groupby("zone", observed=True)
    step = by_zone["ts_utc"].diff()
    change = by_zone["rt"].diff().abs().where(step == pd.Timedelta(hours=1))
    spread = f["da"] - f["rt"]
    paired = spread.notna()
    counted = f["rt"].notna() & f["threshold"].notna()
    work = f.assign(_change=change, _spread=spread, _abs=spread.abs(), _paired=paired, _counted=counted,
                    _spike=f["rt_spike"] & counted, _rt=f["rt"].where(paired), _da=f["da"].where(paired))
    g = work.groupby(["zone"] + by, observed=True)
    out = pd.DataFrame({
        "hours": g["_counted"].sum(),
        "spike_hours": g["_spike"].sum(),
        "rt_hours": g["rt"].count(),
        "da_hours": g["da"].count(),
        "paired_hours": g["_paired"].sum(),
        "rt_mean": g["_rt"].mean(),
        "da_mean": g["_da"].mean(),
        "rt_sd": g["rt"].std(),
        "abs_change": g["_change"].mean(),
        "tail": g["rt"].quantile(0.99) - g["rt"].median(),
        "rt_max": g["rt"].max(),
        "spread_mean": g["_spread"].mean(),
        "spread_median": g["_spread"].median(),
        "spread_mean_abs": g["_abs"].mean(),
    })
    out["spike_rate"] = 1000.0 * out["spike_hours"] / out["hours"].where(out["hours"] > 0)
    return out.reset_index()


def market_measures(loc: pd.DataFrame, market: markets.Market, by: list[str]) -> pd.DataFrame:
    """Equal-weighted mean of each measure across the market's locations, with the reference
    location's own value next to it as ref_<measure>."""
    numeric = [c for c in loc.columns if c not in ["zone"] + by and pd.api.types.is_numeric_dtype(loc[c])]
    key = by if by else [pd.Series(0, index=loc.index, name="_all")]
    mean = loc.groupby(key, observed=True)[numeric].mean()
    mean["locations"] = loc.groupby(key, observed=True)["zone"].nunique()
    ref = loc[loc["zone"] == market.reference]
    ref = ref.groupby(key if by else [pd.Series(0, index=ref.index, name="_all")], observed=True)[numeric].mean()
    out = mean.join(ref.add_prefix("ref_"))
    out = out.reset_index()
    return out.drop(columns="_all") if not by else out


def window_end(panel: pd.DataFrame, references: dict[str, str]) -> pd.Timestamp:
    """The last operating day on which every market's reference location has a full day (at least
    23 hours) of both prices."""
    ends = []
    for market, ref in references.items():
        rows = panel[(panel["market"] == market) & (panel["zone"] == ref)]
        rows = rows[rows["da"].notna() & rows["rt"].notna()]
        per_day = rows.groupby("local_date").size()
        ends.append(per_day[per_day >= FULL_DAY_HOURS].index.max())
    return min(ends)


def spread_tests(panel: pd.DataFrame) -> pd.DataFrame:
    """Per market, the mean day-ahead minus real-time spread tested against zero on daily means,
    at the reference location and across all locations, with Benjamini-Hochberg over every test."""
    rows = []
    for market in [m for m in markets.ORDER if m in set(panel["market"])]:
        sub = panel[panel["market"] == market]
        spread = sub["da"] - sub["rt"]
        ref = sub["zone"] == markets.MARKETS[market].reference
        for name, values, days in (("reference", spread[ref], sub.loc[ref, "local_date"]),
                                   ("all locations", spread, sub["local_date"])):
            daily = values.groupby(days).mean().dropna()
            test = spreads.hac_mean_test(daily.to_numpy())
            rows.append({"market": market, "series": name, "mean": test["mean"], "se": test["se"],
                         "t": test["t"], "p": test["p"], "n_days": test["n"]})
    out = pd.DataFrame(rows)
    out["significant"] = spreads.benjamini_hochberg(out["p"].to_numpy())
    return out


def second_source(mine: pd.DataFrame, theirs: pd.DataFrame, tolerance: float = SOURCE_TOLERANCE) -> dict:
    """Compare two copies of the same prices (columns zone, ts_utc, price) where both have a row."""
    both = mine.merge(theirs, on=KEYS, suffixes=("", "_other"))
    gap = (both["price"] - both["price_other"]).abs()
    return {"n": int(len(both)), "share_within": float((gap <= tolerance + 1e-9).mean()) if len(both) else np.nan,
            "max_gap": float(gap.max()) if len(both) else np.nan,
            "n_outside": int((gap > tolerance + 1e-9).sum())}


def repeated_hours(table: pd.DataFrame) -> pd.DataFrame:
    """Hours in which every location's real-time price equals, exactly, its own price the hour
    before. Prices at several locations do not all stand still at once, so such an hour is a fault
    in the copy. One row per hour, with its local day and hour and the number of locations."""
    t = table.sort_values(["zone", "ts_utc"], kind="stable")
    before = t.groupby("zone")["rt"].shift(1)
    step = t.groupby("zone")["ts_utc"].diff()
    same = (t["rt"].notna() & t["rt"].eq(before) & step.eq(pd.Timedelta(hours=1))).to_numpy()
    hours = t.assign(same=same).groupby("ts_utc", as_index=False).agg(
        local_date=("local_date", "first"), local_hour=("local_hour", "first"), same=("same", "sum"), locations=("zone", "size"))
    out = hours[hours["same"] == t["zone"].nunique()]
    return out[["ts_utc", "local_date", "local_hour", "locations"]].reset_index(drop=True)


# ---------------------------------------------------------------------------------------------
# Build: store -> one flagged hourly table for all seven markets
# ---------------------------------------------------------------------------------------------

_EIA_ERCOT = {"Houston": "HB_HOUSTON", "North": "HB_NORTH", "Panhandle": "HB_PAN", "South": "HB_SOUTH",
              "West": "HB_WEST", "Bus average": "HB_BUSAVG", "Hub average": "HB_HUBAVG"}


def _eia_nyiso_name(name: str) -> str:
    by_letter = {config.zone_letter(z): z for z in config.NYISO_ZONES}
    return by_letter[name[0]]


def _copy(market: str, dataset: str, rename, lake: Path | None = None) -> pd.DataFrame:
    df = read_ordered(market, dataset, "ts_utc, zone, lbmp", lake)
    df = clean.drop_duplicates(df, KEYS)
    return df.assign(zone=df["zone"].map(rename)).rename(columns={"lbmp": "price"})


def _second_sources(log: QualityLog) -> None:
    lo, hi = pd.Timestamp(config.START, tz="UTC"), pd.Timestamp(config.END, tz="UTC") + pd.Timedelta(days=2)
    pairs = [
        ("nyiso day-ahead", "nyiso", "da", "eia_da_hr_zones", _eia_nyiso_name, "this project's NYISO store"),
        ("nyiso real-time", "nyiso", "rth", "eia_rt_hr_zones", _eia_nyiso_name, "this project's NYISO store"),
        ("ercot day-ahead", "ercot", "da", "eia_da_hr_hubs", _EIA_ERCOT.get, "ERCOT's own files"),
        ("ercot real-time", "ercot", "rt15", "eia_rt_15min_hubs", _EIA_ERCOT.get, "ERCOT's own files"),
    ]
    for label, market, own, other, rename, what in pairs:
        mine = _copy(market, own, lambda z: z)
        theirs = _copy(market, other, rename)
        mine = mine[(mine["ts_utc"] >= lo) & (mine["ts_utc"] < hi)]
        out = second_source(mine, theirs)
        log.add("second_source", label,
                f"{out['n']:,} prices also in EIA's copy; {fmt_pct(out['share_within'], 2)} within "
                f"${SOURCE_TOLERANCE:.2f} of {what}", "this project's own source is used", out["n_outside"],
                f"largest gap {fmt_usd(out['max_gap'])}")
        log.counts[f"{label}.second_source_n"] = out["n"]
        log.counts[f"{label}.second_source_share"] = out["share_within"]
        log.counts[f"{label}.second_source_max"] = out["max_gap"]


def _coverage(panel: pd.DataFrame, end: pd.Timestamp, log: QualityLog, order: list[str] | None = None) -> pd.DataFrame:
    """Missing hours per market and price over the shared window, never filled."""
    rows = []
    days = pd.date_range(config.START, end, freq="D")
    for key in order or markets.ORDER:
        m = markets.MARKETS[key]
        expected_day = pd.Series({d: clean.hours_in_day(d.date(), m.tz) for d in days})
        expected = int(expected_day.sum())
        sub = panel[(panel["market"] == key) & (panel["local_date"] >= days[0]) & (panel["local_date"] <= end)]
        for price, name in (("da", "day-ahead"), ("rt", "real-time")):
            have = sub[sub[price].notna()]
            per_loc = have.groupby("zone", observed=True).size().reindex(m.keys, fill_value=0)
            missing = expected - per_loc
            ref_days = set(have.loc[have["zone"] == m.reference, "local_date"].unique())
            gone = [d for d in days if d not in ref_days]
            total = int(missing.clip(lower=0).sum())
            share = total / (expected * len(m.keys))
            log.add("missing_hours", f"{key} {name}",
                    f"{total:,} of {expected * len(m.keys):,} location-hours missing ({fmt_pct(share, 2)}); "
                    f"{len(gone)} days with no price at all at the reference location",
                    "left missing, never filled", total,
                    ", ".join(d.strftime("%Y-%m-%d") for d in gone[:10]) + (" and more" if len(gone) > 10 else ""))
            rows.append({"market": key, "price": price, "expected_hours": expected * len(m.keys),
                         "missing_hours": total, "missing_share": share, "days_absent": len(gone),
                         "worst_location": missing.idxmax(), "worst_missing": int(missing.max())})
    return pd.DataFrame(rows)


def build(res: Results, log=print) -> None:
    quality = QualityLog()
    frames = []
    for key in markets.ORDER:
        m = markets.MARKETS[key]
        if key == "nyiso":
            raw = store.read_table("nyiso_hourly")[["zone", "ts_utc", "da", "rt"]]
            raw["zone"] = raw["zone"].astype(str)
        else:
            raw = market_hourly(key, quality)
        raw = pd.concat([raw, clean.local_parts(raw["ts_utc"], m.tz)], axis=1)
        raw = raw[(raw["local_date"] >= pd.Timestamp(config.WARMUP_START)) & (raw["local_date"] <= pd.Timestamp(config.END))]
        flagged = flag(raw.reset_index(drop=True))
        flagged.insert(0, "market", key)
        frames.append(flagged[flagged["local_date"] >= pd.Timestamp(config.START)])
        for price, name in (("da", "day-ahead"), ("rt", "real-time")):
            shown = frames[-1][price].dropna()
            extreme = int((shown.abs() >= config.EXTREME_PRICE).sum())
            quality.add("extreme_prices", f"{key} {name}",
                        f"{extreme:,} location-hours at or beyond {fmt_usd(config.EXTREME_PRICE, 0)} in either "
                        f"direction (lowest {fmt_usd(shown.min())}, highest {fmt_usd(shown.max())})",
                        "logged, nothing clipped or removed", extreme)
        log(f"  {key}: {len(frames[-1]):,} location-hours at {len(m.keys)} locations")
    panel = pd.concat(frames, ignore_index=True)
    end = window_end(panel, {k: markets.MARKETS[k].reference for k in markets.ORDER})
    coverage = _coverage(panel, end, quality)
    _second_sources(quality)

    store.write_table("markets_hourly", panel)
    store.write_table("t_markets_coverage", coverage)
    frame = quality.frame()
    store.write_table("t_markets_quality", frame)
    config.QUALITY.mkdir(parents=True, exist_ok=True)
    frame.to_csv(config.QUALITY / "markets_exceptions.csv", index=False, lineterminator="\n")

    res.drop_prefix("markets.data.")
    src = "ppf.compare.build"
    res.add("markets.data.rows", int(len(panel)), fmt_int(len(panel)), src,
            "location-hours in the seven-market table, 2021 through 2025")
    res.add("markets.data.locations", int(panel.groupby("market")["zone"].nunique().sum()),
            fmt_int(panel.groupby("market")["zone"].nunique().sum()), src, "hubs and zones across the seven markets")
    for label, n, share, biggest in _second_source_rows(quality):
        slug = label.replace(" ", "_").replace("-", "_")
        res.add(f"markets.data.{slug}.n", n, fmt_int(n), src, f"{label} prices compared with EIA's copy")
        res.add(f"markets.data.{slug}.share", share, fmt_pct(share, 2), src,
                f"share of those within ${SOURCE_TOLERANCE:.2f}")
        res.add(f"markets.data.{slug}.max_gap", biggest, fmt_usd(biggest), src, "largest difference between the two copies")
    for row in coverage.itertuples():
        k = f"markets.data.{row.market}.{row.price}"
        res.add(f"{k}.missing_share", float(row.missing_share), fmt_pct(row.missing_share, 1), src,
                f"{markets.MARKETS[row.market].name} {'day-ahead' if row.price == 'da' else 'real-time'}: "
                "share of location-hours in the shared window with no price")
        res.add(f"{k}.days_absent", int(row.days_absent), fmt_int(row.days_absent), src,
                "days with no price at all at the reference location")
    eia = coverage[coverage["market"].map(SOURCE_NAME) == "EIA"]
    res.add("markets.data.eia_missing_low", float(eia["missing_share"].min()), fmt_pct(eia["missing_share"].min(), 1), src,
            "lowest share of missing location-hours among the series taken from EIA")
    res.add("markets.data.eia_missing_high", float(eia["missing_share"].max()), fmt_pct(eia["missing_share"].max(), 1), src,
            "highest share of missing location-hours among the series taken from EIA")
    own = coverage[coverage["market"].map(SOURCE_NAME) != "EIA"]
    res.add("markets.data.own_missing_hours", int(own["missing_hours"].sum()), fmt_int(own["missing_hours"].sum()), src,
            "missing location-hours in the two markets read from the operator's own files")
    for kind, name in (("day-ahead", "da"), ("real-time", "rt")):
        if f"spp {kind}.repriced" in quality.counts:
            k = f"markets.data.spp_reprice.{name}"
            res.add(f"{k}.replaced", int(quality.counts[f"spp {kind}.repriced"]), fmt_int(quality.counts[f"spp {kind}.repriced"]),
                    src, f"SPP {kind} prices replaced by values SPP posted later")
            res.add(f"{k}.added", int(quality.counts[f"spp {kind}.reprice_added"]),
                    fmt_int(quality.counts[f"spp {kind}.reprice_added"]), src,
                    f"repriced SPP {kind} prices for times EIA's copy did not have")
            res.add(f"{k}.largest", float(quality.counts[f"spp {kind}.reprice_largest"]),
                    fmt_usd(quality.counts[f"spp {kind}.reprice_largest"]), src,
                    f"largest change SPP made to a {kind} hub price")
    log(f"markets: {len(panel):,} location-hours, shared window ends {end.date()}")


def _second_source_rows(quality: QualityLog):
    for label in ("nyiso day-ahead", "nyiso real-time", "ercot day-ahead", "ercot real-time"):
        yield (label, int(quality.counts[f"{label}.second_source_n"]),
               float(quality.counts[f"{label}.second_source_share"]),
               float(quality.counts[f"{label}.second_source_max"]))


# ---------------------------------------------------------------------------------------------
# Analyze: the comparison over the shared window
# ---------------------------------------------------------------------------------------------

def references(order: list[str] | None = None) -> dict[str, str]:
    return {k: markets.MARKETS[k].reference for k in order or markets.ORDER}


COUNT_WORDS = {2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven"}


def common_days(panel: pd.DataFrame, refs: dict[str, str]) -> pd.DatetimeIndex:
    """Operating days on which every market's reference location has a full day of both prices."""
    days = None
    for market, ref in refs.items():
        rows = panel[(panel["market"] == market) & (panel["zone"] == ref) & panel["da"].notna() & panel["rt"].notna()]
        per_day = rows.groupby("local_date").size()
        full = set(per_day[per_day >= FULL_DAY_HOURS].index)
        days = full if days is None else days & full
    return pd.DatetimeIndex(sorted(days))


def _per_market(panel: pd.DataFrame, by: list[str], order: list[str] | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    loc_frames, market_frames = [], []
    for key in order or markets.ORDER:
        loc = location_measures(panel[panel["market"] == key], by)
        loc.insert(0, "market", key)
        loc_frames.append(loc)
        mk = market_measures(loc.drop(columns="market"), markets.MARKETS[key], by)
        mk.insert(0, "market", key)
        market_frames.append(mk)
    return pd.concat(loc_frames, ignore_index=True), pd.concat(market_frames, ignore_index=True)


def _date_text(day: pd.Timestamp) -> str:
    return f"{day:%B} {day.day}, {day.year}"


def analyze(res: Results, log=print) -> dict:
    """The seven-market comparison over the window EIA's copy covers."""
    return comparison(res, store.read_table("markets_hourly"), markets.ORDER, "markets.q6", "t_markets", log=log)


def comparison(res: Results, panel: pd.DataFrame, order: list[str], prefix: str, tables_prefix: str,
               end: pd.Timestamp | None = None, src: str = "ppf.compare.analyze", log=print) -> dict:
    """Rule H1, the Q6 measures and the spread tests for the markets in `order`, registered under
    `prefix`. The window runs from the study's start to `end`, or to the last day every market's
    reference location has a full day of both prices."""
    res.drop_prefix(prefix + ".")
    every = f"all {COUNT_WORDS[len(order)]} markets"
    panel = panel[panel["market"].isin(order)]
    refs = references(order)
    start = pd.Timestamp(config.START)
    end = window_end(panel, refs) if end is None else pd.Timestamp(end)
    panel = panel[(panel["local_date"] >= start) & (panel["local_date"] <= end)].copy()
    panel["season"] = drivers.season(panel["local_month"])
    n_days = (end - start).days + 1
    shared = common_days(panel, refs)

    loc, mk = _per_market(panel, [], order)
    loc_year, mk_year = _per_market(panel, ["local_year"], order)
    _, mk_season = _per_market(panel, ["season"], order)
    _, mk_common = _per_market(panel[panel["local_date"].isin(shared)], [], order)
    tests = spread_tests(panel)

    spikes = panel[panel["rt_spike"] & panel["threshold"].notna()]
    by_year = spikes.groupby(["market", "local_year"]).size()
    by_month = spikes.groupby(["market", spikes["local_date"].dt.to_period("M")]).size()

    res.add(f"{prefix}.window_start", str(start.date()), _date_text(start), src, "first operating day compared")
    res.add(f"{prefix}.window_end", str(end.date()), _date_text(end), src,
            "last operating day on which every market's reference location has a full day of both prices")
    res.add(f"{prefix}.window_days", n_days, fmt_int(n_days), src, "days in the shared window")
    res.add(f"{prefix}.common_days", int(len(shared)), fmt_int(len(shared)), src,
            f"days in the window with a full day of both prices in {every}")
    res.add(f"{prefix}.common_share", len(shared) / n_days, fmt_pct(len(shared) / n_days, 0), src,
            f"share of the window's days that {every} cover")
    res.add(f"{prefix}.partial_year", int(end.year), str(end.year), src, "the last year in the window is a part year")

    money = {"rt_mean": "mean hourly real-time price over paired hours",
             "da_mean": "mean hourly day-ahead price over paired hours",
             "rt_sd": "standard deviation of the hourly real-time price",
             "abs_change": "mean absolute hour-to-hour change in the real-time price",
             "tail": "99th percentile minus median of the hourly real-time price",
             "spread_mean": "mean day-ahead minus real-time",
             "spread_median": "median day-ahead minus real-time",
             "spread_mean_abs": "mean absolute day-ahead minus real-time"}
    for row in mk.itertuples():
        k = f"{prefix}.{row.market}"
        name = markets.MARKETS[row.market].name
        ref_label = markets.label(row.market, refs[row.market])
        res.add(f"{k}.locations", int(row.locations), fmt_int(row.locations), src, f"{name} locations compared")
        res.add(f"{k}.spike_rate", float(row.spike_rate), fmt_num(row.spike_rate, 1), src,
                f"{name}: H1 spike hours per 1,000 hours, mean across locations")
        res.add(f"{k}.ref_spike_rate", float(row.ref_spike_rate), fmt_num(row.ref_spike_rate, 1), src,
                f"{name}: H1 spike hours per 1,000 hours at {ref_label}")
        res.add(f"{k}.spike_hours_per_year", float(row.spike_rate * 8.766), fmt_int(row.spike_rate * 8.766), src,
                f"{name}: the same rate as hours per location per year")
        for col, what in money.items():
            res.add(f"{k}.{col}", float(getattr(row, col)), fmt_usd(getattr(row, col)), src,
                    f"{name}: {what}, mean across locations")
        res.add(f"{k}.ref_rt_sd", float(row.ref_rt_sd), fmt_usd(row.ref_rt_sd), src,
                f"{name}: standard deviation of the hourly real-time price at {ref_label}")
        res.add(f"{k}.ref_spread_mean", float(row.ref_spread_mean), fmt_usd(row.ref_spread_mean), src,
                f"{name}: mean day-ahead minus real-time at {ref_label}")
        peak = loc[loc["market"] == row.market]["rt_max"].max()
        res.add(f"{k}.rt_max", float(peak), fmt_usd(peak), src, f"{name}: highest hourly real-time price at any location")
        res.add(f"{k}.abs_share", float(row.spread_mean_abs / row.rt_mean), fmt_pct(row.spread_mean_abs / row.rt_mean, 0),
                src, f"{name}: mean absolute spread as a share of the mean real-time price")
        total = int(by_year.get(row.market, pd.Series(dtype=int)).sum())
        res.add(f"{k}.spike_hours", total, fmt_int(total), src, f"{name}: H1 spike location-hours in the window")
        if total:
            top_year = by_year[row.market].idxmax()
            top_month = by_month[row.market].idxmax()
            res.add(f"{k}.top_year", int(top_year), str(top_year), src, f"{name}: year with the most spike hours")
            res.add(f"{k}.top_year_share", float(by_year[row.market].max() / total),
                    fmt_pct(by_year[row.market].max() / total, 0), src, f"{name}: that year's share of its spike hours")
            res.add(f"{k}.top_month", str(top_month), f"{top_month.strftime('%B %Y')}", src,
                    f"{name}: month with the most spike hours")
            res.add(f"{k}.top_month_share", float(by_month[row.market].max() / total),
                    fmt_pct(by_month[row.market].max() / total, 0), src, f"{name}: that month's share of its spike hours")
            # looked at after the comparison was first run: how much of the average gap is one month
            rest = panel[(panel["market"] == row.market) & (panel["local_date"].dt.to_period("M") != top_month)]
            rest_loc = location_measures(rest, [])
            res.add(f"{k}.spread_mean_ex_top_month", float(rest_loc["spread_mean"].mean()),
                    fmt_usd(rest_loc["spread_mean"].mean()), src,
                    f"{name}: mean day-ahead minus real-time with {top_month.strftime('%B %Y')} left out, mean across locations")
    for row in mk_year.itertuples():
        k = f"{prefix}.{row.market}.y{row.local_year}"
        res.add(f"{k}.spike_rate", float(row.spike_rate), fmt_num(row.spike_rate, 1), src,
                "H1 spike hours per 1,000 hours that year, mean across locations")
        res.add(f"{k}.rt_mean", float(row.rt_mean), fmt_usd(row.rt_mean), src, "mean hourly real-time price that year")
    for row in mk_season.itertuples():
        res.add(f"{prefix}.{row.market}.{row.season}.spike_rate", float(row.spike_rate), fmt_num(row.spike_rate, 1),
                src, "H1 spike hours per 1,000 hours in that season, mean across locations")
    for row in mk_common.itertuples():
        k = f"{prefix}.{row.market}.common"
        res.add(f"{k}.spike_rate", float(row.spike_rate), fmt_num(row.spike_rate, 1), src,
                f"H1 spike hours per 1,000 hours on days {every} cover")
        res.add(f"{k}.rt_sd", float(row.rt_sd), fmt_usd(row.rt_sd), src,
                f"standard deviation of the hourly real-time price on days {every} cover")
        res.add(f"{k}.spread_mean", float(row.spread_mean), fmt_usd(row.spread_mean), src,
                f"mean day-ahead minus real-time on days {every} cover")
    for row in tests.itertuples():
        k = f"{prefix}.{row.market}.test_{'ref' if row.series == 'reference' else 'all'}"
        res.add(f"{k}.mean", float(row.mean), fmt_usd(row.mean), src, f"mean daily spread, {row.series}")
        res.add(f"{k}.p", float(row.p), f"{row.p:.3f}" if row.p >= 0.001 else "below 0.001", src,
                f"Newey-West p-value, {row.series}")
    pooled = tests[tests["series"] == "all locations"]
    res.add(f"{prefix}.markets", int(len(pooled)), fmt_int(len(pooled)), src, "markets compared")
    res.add(f"{prefix}.markets_with_gap", int(pooled["significant"].sum()), fmt_int(pooled["significant"].sum()), src,
            "markets whose mean day-ahead minus real-time gap differs from zero after Benjamini-Hochberg at 5%")
    res.add(f"{prefix}.markets_without_gap", int((~pooled["significant"]).sum()), fmt_int((~pooled["significant"]).sum()),
            src, "markets whose mean gap cannot be told apart from zero")
    res.add(f"{prefix}.tests", int(len(tests)), fmt_int(len(tests)), src, "spread tests run")
    res.add(f"{prefix}.tests_significant", int(tests["significant"].sum()), fmt_int(tests["significant"].sum()), src,
            "spread tests significant after Benjamini-Hochberg at 5%")

    order = mk.sort_values("spike_rate", ascending=False)
    res.add(f"{prefix}.rank.most", order.iloc[0]["market"], markets.MARKETS[order.iloc[0]["market"]].name, src,
            "market with the highest spike rate")
    res.add(f"{prefix}.rank.least", order.iloc[-1]["market"], markets.MARKETS[order.iloc[-1]["market"]].name, src,
            "market with the lowest spike rate")
    if order.iloc[-1]["spike_rate"] > 0:
        ratio = float(order.iloc[0]["spike_rate"] / order.iloc[-1]["spike_rate"])
        res.add(f"{prefix}.rank.ratio", ratio, fmt_num(ratio, 1), src, "highest market spike rate over the lowest")
    common_order = mk_common.sort_values("spike_rate", ascending=False)["market"].tolist()
    same = common_order == order["market"].tolist()
    res.add(f"{prefix}.rank.same_on_common_days", int(same), "the same" if same else "not the same", src,
            f"whether the spike-rate ranking is unchanged on days {every} cover")

    tables = {"market": mk, "location": loc, "year": mk_year, "location_year": loc_year, "season": mk_season,
              "common": mk_common, "tests": tests}
    tables = {f"{tables_prefix}_{name}": table for name, table in tables.items()}
    for name, table in tables.items():
        store.write_table(name, table)
    log(f"compare: window {start.date()} to {end.date()}, {len(shared)} of {n_days} days covered by {every}")
    return tables
