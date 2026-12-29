"""Building the live store from the four-market window's prices, and the checks on the switch of
sources (docs/plan.md, Q11 and section 9).

These steps read the study's tables under data/, which are not in the repository, so they run on a
desktop when the store is first built. The daily job never calls them.
"""
from __future__ import annotations

import tempfile
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from . import compare, config, extend, live, markets, model, store
from .ingest import daily, http
from .results import Results, fmt_int, fmt_pct, fmt_usd

KEYS = live.KEYS
TOLERANCE = 0.01
# The last month in which the first study's copy and the operator's daily files both exist.
OVERLAP = {m: (extend.study_end(m).replace(day=1), extend.study_end(m)) for m in live.MARKETS}
# Hours of the overlap days that CAISO's own records say it changed in its 5-minute market, as (operating day, hour
# ending). They come from the Price Correction Summary on OASIS (oasis.caiso.com, Atlas Reference, Messages), read for
# June 1 to 22, 2025 on December 28, 2026. It lists June 3 as "interval replacement" for a data input error, and the
# minutes of CAISO's June 12, 2025 market update call name the same three hours. It lists the others as "price fill"
# and gives no reason. It also has price fills on June 7, where the two copies agree. It lists hours and no prices.
CAISO_CORRECTED = {(date(2025, 6, 3), 10), (date(2025, 6, 3), 11), (date(2025, 6, 3), 12)}
CAISO_FILLED = {(date(2025, 6, 11), 24), (date(2025, 6, 12), 24), (date(2025, 6, 13), 1), (date(2025, 6, 13), 2)}
CAISO_EXAMPLE = ("NP-15", pd.Timestamp("2025-06-03 10:00", tz="America/Los_Angeles"))      # hour ending 11
CUTOFF_DAYS = 5         # days per market made again from a cut-off store
# The month NYISO's hourly real-time archive is short of days, and the month on each side of it.
NYISO_FILL_MONTHS = [(2026, 6), (2026, 7), (2026, 8)]
NYISO_FILL_SPAN = (date(2026, 1, 1), extend.LAST_DAY)       # the span the built days are weighed within
KEEP_AS_DAY_FILES = live.LOOK_BACK + 1      # the newest days stay as day files, where a final price can still replace one
# What the study's tables hold of the days the daily explanation reads, for the markets it reads from the store.
CAUSES_SEED = {"spp": (date(2026, 6, 1), date(2026, 12, 22)), "caiso": (date(2026, 6, 1), date(2026, 12, 27))}
# The study's Texas prices end on the second day, and ERCOT's page still had the runs of December 23 when they were first
# saved. So the hours of December 22 are in neither, and the usual level of the 30 days after it is read from 29. The prices
# and line costs of each run came from ERCOT's archive and have no such gap.
TEXAS_SEED = (date(2026, 11, 1), date(2026, 12, 21))
TEXAS_RUNS = (date(2026, 6, 1), date(2026, 12, 22))


def agreement(mine: pd.DataFrame, theirs: pd.DataFrame, tolerance: float = TOLERANCE) -> dict:
    """Two copies of the same prices (zone, ts_utc, price), compared where both have the hour."""
    return compare.second_source(mine, theirs, tolerance)


def repeats(mine: pd.DataFrame, theirs: pd.DataFrame, tolerance: float = TOLERANCE) -> dict:
    """Of the hours where the two copies differ, how many have `mine` repeating its own price of the hour before."""
    mine = mine.sort_values(KEYS).reset_index(drop=True)
    before = mine.groupby("zone", sort=False)[["ts_utc", "price"]].shift(1)
    mine["repeat"] = ((mine["ts_utc"] - before["ts_utc"]) == pd.Timedelta(hours=1)) & (mine["price"] == before["price"])
    both = mine.merge(theirs[KEYS + ["price"]], on=KEYS, suffixes=("", "_theirs")).dropna(subset=["price", "price_theirs"])
    outside = (both["price"] - both["price_theirs"]).abs() > tolerance + 1e-9
    return {"n_outside": int(outside.sum()), "n_repeats": int((outside & both["repeat"]).sum())}


def days_outside(market: str, mine: pd.DataFrame, theirs: pd.DataFrame, tolerance: float = TOLERANCE) -> list[date]:
    """The operating days, on the market's clock, with at least one hour where the two copies differ."""
    both = mine.merge(theirs[KEYS + ["price"]], on=KEYS, suffixes=("", "_theirs")).dropna(subset=["price", "price_theirs"])
    outside = both[(both["price"] - both["price_theirs"]).abs() > tolerance + 1e-9]
    return sorted({pd.Timestamp(d).date() for d in live.local_days(market, outside["ts_utc"])}) if len(outside) else []


def outside_in(market: str, mine: pd.DataFrame, theirs: pd.DataFrame, hours: set, tolerance: float = TOLERANCE) -> int:
    """Of the location-hours where the two copies differ, how many fall in a set of (operating day, hour ending)."""
    both = mine.merge(theirs[KEYS + ["price"]], on=KEYS, suffixes=("", "_theirs")).dropna(subset=["price", "price_theirs"])
    outside = both[(both["price"] - both["price_theirs"]).abs() > tolerance + 1e-9]
    local = outside["ts_utc"].dt.tz_convert(markets.MARKETS[market].tz)
    return sum((start.date(), start.hour + 1) in hours for start in local)


def days_text(days: list[date]) -> str:
    """Days as a page would say them: "June 3, June 11 and June 13, 2025". A run of three or more
    days in a row is written as a range: "July 1 to July 18 and July 20, 2026"."""
    if not days:
        return "no days"
    one_year = len({d.year for d in days}) == 1
    runs: list[list[date]] = []
    for day in days:
        if runs and (day - runs[-1][-1]).days == 1:
            runs[-1].append(day)
        else:
            runs.append([day])
    name = (lambda d: f"{d:%B} {d.day}") if one_year else (lambda d: f"{d:%B} {d.day}, {d.year}")
    parts = []
    for run in runs:
        parts.extend([f"{name(run[0])} to {name(run[-1])}"] if len(run) >= 3 else [name(d) for d in run])
    text = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
    return f"{text}, {days[0].year}" if one_year else text


def days_between(first: date, last: date) -> list[date]:
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]


def seed(market: str, study: pd.DataFrame, root=None) -> int:
    """Start a market's history from the four-market window's hourly prices, up to its last day.

    Operator files stored for those days are taken out, so the store holds exactly the prices the
    study's models were fit on. Days from the first live day on are kept. Returns the rows seeded.
    """
    first = live.FIRST_DAY[market]
    study = study[study["local_date"] < first]
    for path in live.day_files("prices", market, root):
        if pd.Timestamp(path.stem) < first:
            path.unlink()
    later = live._empty("prices")
    path = live.history_path("prices", market, root)
    if path.exists():
        old = live._tidy("prices", pd.read_parquet(path))
        later = old[(live.local_days(market, old["ts_utc"]) >= first).to_numpy()]
    live.write_history("prices", market, pd.concat([study[KEYS + ["da", "rt"]], later], ignore_index=True), root)
    return int(len(study))


def seed_causes(market: str, first: date, last: date, root=None) -> int:
    """Start a market's store of price parts, line costs and reserves from the study's tables. Returns the hours seeded."""
    from . import causes_live
    t = causes_live.study_tables(market).between(daily.day_start(market, first), daily.day_start(market, last + timedelta(days=1)))
    causes_live.write_history(market, causes_live.Tables(*(None if x is None else x.round(4) for x in (t.parts, t.lines, t.hours, t.congestion))), root)
    return len(t.hours)


def seed_texas(root=None) -> int:
    """Start Texas's store from the study's tables: hourly parts and reserve prices for the usual levels of the days since,
    and the prices and line costs of each dispatch run for their fits. Returns the location-hours seeded."""
    from . import causes_data, causes_live
    def inside(t: pd.DataFrame, stamp: str, days: tuple[date, date]) -> pd.DataFrame:
        return t[(t[stamp] >= daily.day_start("ercot", days[0])) & (t[stamp] < daily.day_start("ercot", days[1] + timedelta(days=1)))]

    parts, hours = (inside(store.read_table(f"causes_ercot_{name}"), "ts_utc", TEXAS_SEED) for name in ("parts", "conditions"))
    prices = causes_data.ercot_run_prices().reset_index().merge(store.read("ercot", "system", "run_utc, energy"), on="run_utc")
    causes_live.write_texas_history(parts, hours.set_index("ts_utc")["reserve"], inside(prices, "run_utc", TEXAS_RUNS),
                                    inside(store.read("ercot", "lines"), "run_utc", TEXAS_RUNS), root)
    return len(parts)


def overlap(market: str, study: pd.DataFrame, files, fetch=daily.fetch_days) -> dict:
    """The operator's files against the study's copy over the overlap days, per price."""
    days = days_between(*OVERLAP[market])
    out = {}
    for kind in ("da", "rt"):
        parts = [rows for _, rows, _ in fetch(market, kind, days, files, date.max)]
        theirs = pd.concat(parts, ignore_index=True)[KEYS + ["price"]].dropna()
        mine = study[KEYS + [kind]].rename(columns={kind: "price"}).dropna()
        out[kind] = {**agreement(mine, theirs), "n_repeats": repeats(mine, theirs)["n_repeats"],
                     "days_outside": days_outside(market, mine, theirs)}
    return out


def register_caiso_records(res: Results, study: pd.DataFrame, files) -> None:
    """Set CAISO's differing real-time hours against the hours its own records say it changed, and register the counts."""
    days = days_between(*OVERLAP["caiso"])
    theirs = pd.concat([rows for _, rows, _ in daily.fetch_days("caiso", "rt", days, files, date.max)], ignore_index=True)
    mine = study[KEYS + ["rt"]].rename(columns={"rt": "price"})
    k, src = "livecheck.caiso.rt", "ppf.livebuild.register_caiso_records"
    corrected, filled = (outside_in("caiso", mine, theirs, hours) for hours in (CAISO_CORRECTED, CAISO_FILLED))
    res.add(f"{k}.corrected", corrected, fmt_int(corrected), src,
            "CAISO real-time: of the location-hours that differ, those in the three hours of June 3, 2025 that CAISO says it corrected")
    res.add(f"{k}.filled", filled, fmt_int(filled), src,
            "of the location-hours that differ, those in hours of June 11 to 13, 2025 that CAISO lists as price fills")
    zone, start = CAISO_EXAMPLE
    for name, frame, note in (("example_eia", mine, "the price in EIA's copy"), ("example_caiso", theirs, "the price in CAISO's file now")):
        price = float(frame.loc[(frame["zone"] == zone) & (frame["ts_utc"] == start), "price"].iloc[0])
        res.add(f"{k}.{name}", price, fmt_usd(price), src, f"{zone}, June 3, 2025, hour ending 11: {note}")


def spp_month_against_intervals(files, days: list[date]) -> dict:
    """SPP's monthly file of hourly prices against the mean of the same days' 5-minute prices."""
    months = {(d.year, d.month) for d in days}
    monthly = pd.concat([daily.fetch_spp_month("rt", y, m, files) for y, m in sorted(months)], ignore_index=True)
    parts = [daily.fetch_day("spp", "rt", day, files, partial=True)[0] for day in days]
    return agreement(monthly[KEYS + ["price"]], pd.concat(parts, ignore_index=True)[KEYS + ["price"]])


def _plain_hourly(raw: pd.DataFrame) -> pd.DataFrame:
    """The plain mean of the regular 5-minute intervals in each hour, extra dispatch runs left out."""
    from .ingest import nyiso
    tidy = nyiso.parse_prices(raw, "rt5m")
    tidy = tidy[tidy["zone"].isin(config.NYISO_ZONES) & ~tidy["off_grid"]]
    return daily.hourly(pd.DataFrame({"zone": tidy["zone"].to_numpy(), "ts_utc": tidy["ts_utc"].to_numpy(),
                                      "price": tidy["lbmp"].to_numpy()}).assign(ts_utc=lambda d: pd.to_datetime(d["ts_utc"], utc=True)))


def intervals_against_hourly(hourly: dict, five: dict) -> dict:
    """NYISO's 5-minute files turned into hourly prices (`daily.parse_nyiso_intervals`).

    `hourly` and `five` hold each archive's raw daily file by day. On the days both hold, the
    built price is scored against NYISO's own, and so is a plain mean of the regular intervals.
    For the days only the 5-minute archive holds, the built prices are returned.
    """
    both, only = sorted(set(hourly) & set(five)), sorted(set(five) - set(hourly))
    published = pd.concat([daily.parse_nyiso_frame(hourly[d], "rt") for d in both], ignore_index=True)
    built = pd.concat([daily.parse_nyiso_intervals(five[d]) for d in both], ignore_index=True)
    plain = pd.concat([_plain_hourly(five[d]) for d in both], ignore_index=True)
    simple = agreement(published, plain)
    rows = [daily.parse_nyiso_intervals(five[d]) for d in only]
    return {**agreement(published, built), "days_both": len(both),
            "plain_n": simple["n"], "plain_share": simple["share_within"], "plain_max_gap": simple["max_gap"],
            "days_built": only, "built": (pd.concat(rows, ignore_index=True) if rows else built.iloc[:0])[KEYS + ["price"]]}


def weight_of_days(market: str, prices: pd.DataFrame, days: list[date], since: date | None = None,
                   through: date | None = None) -> dict:
    """How much some operating days weigh among a market's days in a span (by default, since the
    first live day): their share of the location-hours that have both prices, and of the
    day-ahead price's absolute error."""
    have = prices.dropna(subset=["da", "rt"])
    local = live.local_days(market, have["ts_utc"])
    inside = (local >= (live.FIRST_DAY[market] if since is None else pd.Timestamp(since))).to_numpy()
    if through is not None:
        inside &= (local <= pd.Timestamp(through)).to_numpy()
    have, local = have[inside], local[inside]
    on = local.isin([pd.Timestamp(d) for d in days]).to_numpy()
    error = (have["rt"] - have["da"]).abs().to_numpy()
    return {"n": int(on.sum()), "hours_share": float(on.mean()), "error_share": float(error[on].sum() / error.sum()),
            "top_price": float(have["rt"].to_numpy()[on].max())}


def last_study_block(market: str) -> pd.Timestamp:
    return model.block_start(live.FIRST_DAY[market] - pd.Timedelta(days=1))


def replay(market: str, study: pd.DataFrame, stored: pd.DataFrame, log=print) -> dict:
    """Run the live forecast code on the window's prices for its last block of test months and
    compare with the forecasts the study stored. They should be the same numbers."""
    block = last_study_block(market)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        live.write_history("prices", market, study[KEYS + ["da", "rt"]], root)
        now = (live.FIRST_DAY[market] + pd.Timedelta(days=2)).tz_localize("UTC")
        live.forecast(market, root, now=now, first=block, models_dir=root / "models", log=log)
        mine = live.read("forecasts", market, root)
    both = mine.merge(stored[KEYS + live.FORECAST_COLUMNS], on=KEYS, suffixes=("", "_study"))
    gaps = np.abs(np.column_stack([both[c].to_numpy() - both[f"{c}_study"].to_numpy() for c in live.FORECAST_COLUMNS]))
    return {"n": int(len(both)), "n_made": int(len(mine)), "n_identical": int((gaps.max(axis=1) == 0).sum()) if len(both) else 0,
            "max_gap": float(gaps.max()) if len(both) else float("nan"), "block": block}


def cutoff(market: str, root=None, days: list[date] | None = None, params: dict = model.PARAMS,
           models_dir=None, log=print) -> dict:
    """Make stored forecasts again from a store that ends where the forecast day begins.

    Every real-time price from the start of the day on is taken out, and every price of any kind
    after the day. A stored forecast that had used one of them would come out different. With no
    days named, a few are taken from the latest block, spread evenly.
    """
    prices = live.read("prices", market, root)
    stored = live.read("forecasts", market, root)
    if days is None:
        have = sorted({pd.Timestamp(d) for d in live.local_days(market, stored["ts_utc"])})
        inside = [d for d in have if model.block_start(d) == model.block_start(have[-1])]
        picks = np.linspace(0, len(inside) - 1, min(CUTOFF_DAYS, len(inside))).round().astype(int)
        days = [inside[i].date() for i in sorted(set(picks))]
    n = same = 0
    for day in days:
        start, end = daily.day_start(market, day), daily.day_start(market, day + timedelta(days=1))
        cut = prices[prices["ts_utc"] < end].copy()
        cut.loc[cut["ts_utc"] >= start, "rt"] = np.nan
        with tempfile.TemporaryDirectory() as tmp:
            live.write_history("prices", market, cut, Path(tmp))
            live.forecast(market, Path(tmp), now=start + pd.Timedelta(hours=12), first=pd.Timestamp(day), params=params,
                          models_dir=models_dir, log=log)
            mine = live.read("forecasts", market, Path(tmp))
        theirs = stored[(stored["ts_utc"] >= start) & (stored["ts_utc"] < end)]
        both = theirs[KEYS + live.FORECAST_COLUMNS].merge(mine[KEYS + live.FORECAST_COLUMNS], on=KEYS, how="left", suffixes=("", "_cut"))
        equal = np.column_stack([both[c].to_numpy() == both[f"{c}_cut"].to_numpy() for c in live.FORECAST_COLUMNS])
        n, same = n + len(both), same + int(equal.all(axis=1).sum())
    return {"days": len(days), "n": int(n), "n_identical": int(same)}


# ---------------------------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------------------------

def build(root=None, now: pd.Timestamp | None = None, log=print, markets_: list[str] | None = None) -> None:
    """Build the store: the four-market window's prices, then every operator day since, then
    every forecast since, made in one pass. Raw files already downloaded are read from the cache.
    Anything stored for a market that no longer updates is removed."""
    now = now or pd.Timestamp.now(tz="UTC")
    panel = model.read_panel(model.MAIN)
    files = daily.Files(http.Cache(config.RAW))
    for gone in live.stored_markets(root) - set(live.MARKETS):
        live.remove_market(gone, root)
        log(f"  {gone}: taken out of the store")
    for market in markets_ or live.MARKETS:
        live.clear("forecasts", market, root)       # made from the prices and models of an earlier build
        rows = seed(market, model.hourly(market, panel, model.MAIN), root)
        log(f"  {market}: {rows:,} study rows up to {live.FIRST_DAY[market] - pd.Timedelta(days=1):%Y-%m-%d}")
        live.update(root, files, now=now, markets=[market], since=live.FIRST_DAY[market].date(), log=log)
        fold = live.today(market, now) - timedelta(days=KEEP_AS_DAY_FILES)
        live.compact("prices", market, fold, root)
        live.forget_models(market)          # fit on the store as it was before this build
        made = live.forecast(market, root, now=now, log=log)
        live.compact("forecasts", market, fold, root)
        log(f"  {market}: {len(made)} days forecast")


def build_causes(root=None, now: pd.Timestamp | None = None, log=print, only: list[str] | None = None) -> None:
    """Build what the daily explanations read: SPP's and California's history from the study's tables and every day since
    from their files, and each Texas day still held in the copies saved here. `only` picks markets."""
    from . import causes_live
    from .ingest import ercot_reports
    now = now or pd.Timestamp.now(tz="UTC")
    for market in (m for m in CAUSES_SEED if not only or m in only):
        log(f"  {market}: {seed_causes(market, *CAUSES_SEED[market], root):,} hours of price parts and line costs from the study")
        for day in causes_live.collect(market, daily.Files(http.Cache(config.RAW)), root, now, log):
            log(f"  {market}: line costs and price parts stored for {day}")
    if not only or "ercot" in only:
        log(f"  ercot: {seed_texas(root):,} location-hours of price parts from the study")
        causes_live.collect_ercot(ercot_reports.SavedFiles(), root, now, log)


def check(res: Results, log=print) -> None:
    """Run and register the overlap checks and the replay of the window's last block."""
    panel = model.read_panel(model.SEVEN)
    main = model.read_panel(model.MAIN)
    files = daily.Files(http.Cache(config.RAW))
    res.drop_prefix("livecheck.")
    src = "ppf.livebuild"
    res.add("livecheck.tolerance", TOLERANCE, fmt_usd(TOLERANCE), f"{src}.agreement", "two prices within this are counted as agreeing")
    worst_share, total = 1.0, 0
    for market in live.MARKETS:
        name = markets.MARKETS[market].name
        study = model.hourly(market, panel)
        first, last = OVERLAP[market]
        got = overlap(market, study, files)
        for kind, label in (("da", "day-ahead"), ("rt", "real-time")):
            g, k = got[kind], f"livecheck.{market}.{kind}"
            note = f"{name} {label}, {first:%Y-%m-%d} to {last:%Y-%m-%d}: "
            res.add(f"{k}.n", g["n"], fmt_int(g["n"]), f"{src}.overlap", note + "location-hours in both the study's copy and the operator's daily files")
            res.add(f"{k}.share", g["share_within"], fmt_pct(g["share_within"], 2), f"{src}.overlap", note + "share of them that agree within a cent")
            res.add(f"{k}.outside", g["n_outside"], fmt_int(g["n_outside"]), f"{src}.overlap", note + "location-hours that differ by more than a cent")
            res.add(f"{k}.max_gap", g["max_gap"], fmt_usd(g["max_gap"]), f"{src}.overlap", note + "largest difference")
            res.add(f"{k}.days_outside", len(g["days_outside"]), fmt_int(len(g["days_outside"])), f"{src}.days_outside",
                    note + "operating days with at least one hour that differs")
            if 0 < len(g["days_outside"]) <= 6:
                res.add(f"{k}.days_outside_text", [f"{d:%Y-%m-%d}" for d in g["days_outside"]], days_text(g["days_outside"]),
                        f"{src}.days_outside", note + "those days")
            res.add(f"{k}.repeats", g["n_repeats"], fmt_int(g["n_repeats"]), f"{src}.repeats",
                    note + "of the hours that differ, those where the study's copy repeats its own price of the hour before")
            worst_share, total = min(worst_share, g["share_within"]), total + g["n"]
            log(f"  {market} {label}: {g['n']:,} hours, {g['share_within']:.4%} within a cent, largest gap ${g['max_gap']:.2f}")
        if market == "caiso":
            register_caiso_records(res, study, files)
    res.add("livecheck.all.n", total, fmt_int(total), f"{src}.check", "location-hours compared across the four markets and both prices")
    res.add("livecheck.all.worst_share", worst_share, fmt_pct(worst_share, 2), f"{src}.check", "lowest share within a cent among the eight comparisons")

    spp = spp_month_against_intervals(files, days_between(*OVERLAP["spp"]))
    res.add("livecheck.spp_month.n", spp["n"], fmt_int(spp["n"]), f"{src}.spp_month_against_intervals",
            "SPP real-time: location-hours in both the monthly hourly file and the 5-minute files, June 1 to 22, 2025")
    res.add("livecheck.spp_month.share", spp["share_within"], fmt_pct(spp["share_within"], 2), f"{src}.spp_month_against_intervals",
            "share of them where the monthly file is within a cent of the mean of the 5-minute prices")
    res.add("livecheck.spp_month.max_gap", spp["max_gap"], fmt_usd(spp["max_gap"]), f"{src}.spp_month_against_intervals",
            "largest difference between the two")
    log(f"  spp monthly file against 5-minute files: {spp['n']:,} hours, {spp['share_within']:.4%} within a cent")

    hourly, five = {}, {}
    for year, month in NYISO_FILL_MONTHS:
        hourly.update(daily.fetch_nyiso_month("rt", year, month, files, closed=True))
        five.update(daily.fetch_nyiso_month("rt5m", year, month, files, closed=True))
    got = intervals_against_hourly(hourly, five)
    stored = model.hourly("nyiso", main, model.MAIN)
    kept = got["built"].merge(stored[KEYS + ["rt"]], on=KEYS, how="left")
    weight = weight_of_days("nyiso", stored, got["days_built"], *NYISO_FILL_SPAN)
    k, fn = "livecheck.nyiso_fill", f"{src}.intervals_against_hourly"
    note = "NYISO real-time, June to August 2026: "
    res.add(f"{k}.days_both", got["days_both"], fmt_int(got["days_both"]), fn, note + "days in both the hourly archive and the 5-minute archive")
    res.add(f"{k}.n", got["n"], fmt_int(got["n"]), fn, note + "zone-hours on those days")
    res.add(f"{k}.share", got["share_within"], fmt_pct(got["share_within"], 2), fn,
            note + "share of them where the price built from 5-minute rows, weighted by time, is within a cent of NYISO's hourly price")
    res.add(f"{k}.max_gap", got["max_gap"], fmt_usd(got["max_gap"]), fn, note + "largest difference under that rule")
    res.add(f"{k}.plain_share", got["plain_share"], fmt_pct(got["plain_share"], 1), fn,
            note + "the same share for a plain mean of the regular 5-minute intervals")
    res.add(f"{k}.plain_max_gap", got["plain_max_gap"], fmt_usd(got["plain_max_gap"]), fn, note + "largest difference for the plain mean")
    res.add(f"{k}.days", len(got["days_built"]), fmt_int(len(got["days_built"])), fn, note + "days only the 5-minute archive holds")
    res.add(f"{k}.days_text", [f"{d:%Y-%m-%d}" for d in got["days_built"]], days_text(got["days_built"]), fn, note + "those days")
    res.add(f"{k}.hours", len(kept), fmt_int(len(kept)), fn, note + "zone-hours built for those days")
    res.add(f"{k}.stored_identical", int((kept["rt"] == kept["price"]).sum()), fmt_int((kept["rt"] == kept["price"]).sum()), f"{src}.check",
            "of those, zone-hours where the four-market table holds exactly the built price")
    res.add(f"{k}.hours_share", weight["hours_share"], fmt_pct(weight["hours_share"]), f"{src}.weight_of_days",
            "the built days' share of New York's zone-hours with both prices, January 1 to November 30, 2026")
    res.add(f"{k}.error_share", weight["error_share"], fmt_pct(weight["error_share"]), f"{src}.weight_of_days",
            "the built days' share of the day-ahead price's absolute error over the same zone-hours")
    res.add(f"{k}.top_price", weight["top_price"], fmt_usd(weight["top_price"]), f"{src}.weight_of_days", "highest hourly real-time price on the built days")
    log(f"  nyiso 5-minute rule: {got['n']:,} zone-hours, {got['share_within']:.4%} within a cent, plain mean {got['plain_share']:.2%}; "
        f"{len(got['days_built'])} days built, {int((kept['rt'] == kept['price']).sum()):,} of {len(kept):,} zone-hours as stored")

    n_total, n_same, worst = 0, 0, 0.0
    for market in live.MARKETS:
        name = markets.MARKETS[market].name
        got = replay(market, model.hourly(market, main, model.MAIN), model.load(market, "prices", model.MAIN), log=log)
        k = f"livecheck.replay.{market}"
        res.add(f"{k}.n", got["n"], fmt_int(got["n"]), f"{src}.replay",
                f"{name}: forecasts for the block from {got['block']:%Y-%m-%d} made by the daily code and compared with the four-market window's")
        res.add(f"{k}.identical", got["n_identical"], fmt_int(got["n_identical"]), f"{src}.replay", f"{name}: of those, identical in all five stored numbers")
        res.add(f"{k}.max_gap", got["max_gap"], fmt_usd(got["max_gap"]), f"{src}.replay", f"{name}: largest difference in any stored number")
        n_total, n_same, worst = n_total + got["n"], n_same + got["n_identical"], max(worst, got["max_gap"])
        log(f"  {market} replay: {got['n_identical']:,} of {got['n']:,} forecasts identical, largest gap {got['max_gap']:.6f}")
    res.add("livecheck.replay.n", n_total, fmt_int(n_total), f"{src}.check", "forecasts replayed through the daily code across the four markets")
    res.add("livecheck.replay.identical", n_same, fmt_int(n_same), f"{src}.check", "of those, identical to the study's stored forecast")
    res.add("livecheck.replay.max_gap", worst, fmt_usd(worst), f"{src}.check", "largest difference between a replayed and a stored forecast")

    n_total, n_same, n_days = 0, 0, 0
    for market in live.MARKETS:
        name = markets.MARKETS[market].name
        got = cutoff(market, log=log)
        k = f"livecheck.cutoff.{market}"
        res.add(f"{k}.n", got["n"], fmt_int(got["n"]), f"{src}.cutoff",
                f"{name}: stored forecasts of {got['days']} days made again with every real-time price from the forecast day on removed")
        res.add(f"{k}.identical", got["n_identical"], fmt_int(got["n_identical"]), f"{src}.cutoff", f"{name}: of those, identical in all five stored numbers")
        n_total, n_same, n_days = n_total + got["n"], n_same + got["n_identical"], n_days + got["days"]
        log(f"  {market} cut-off: {got['n_identical']:,} of {got['n']:,} forecasts identical over {got['days']} days")
    res.add("livecheck.cutoff.days", n_days, fmt_int(n_days), f"{src}.check", "market-days in the cut-off check, five per market from its latest block")
    res.add("livecheck.cutoff.n", n_total, fmt_int(n_total), f"{src}.check", "stored forecasts made again from a store cut off at the forecast day")
    res.add("livecheck.cutoff.identical", n_same, fmt_int(n_same), f"{src}.check", "of those, identical to the stored forecast")
