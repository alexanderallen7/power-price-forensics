"""The four-market window (docs/plan.md, section 9).

EIA's copy of the prices stops on June 22, 2025. Four operators publish their own files under
terms that allow a study to republish them: NYISO, ERCOT, SPP and CAISO. This module carries those
four through the last complete month their files cover. Everything here was added after the
seven-market results were known, and none of it changes them.
"""
from __future__ import annotations

from datetime import date

import pandas as pd

from . import config, markets

MARKETS = ["nyiso", "ercot", "spp", "caiso"]            # operators whose own files may be republished
EIA_ONLY = [m for m in markets.ORDER if m not in MARKETS]
LAST_DAY = date(2026, 11, 30)       # the end of the last complete month when the extension was made
EIA_LAST_DAY = date(2025, 6, 22)    # where EIA's copy ends
FIRST_INPUT_DAY = date(2020, 7, 1)  # load and forecast history kept before the study starts


def last_day(market: str) -> date:
    """The last operating day this study holds for a market."""
    return LAST_DAY if market in MARKETS else EIA_LAST_DAY


def ingest(log=print) -> None:
    """Download what the extension and the exploratory model read. Everything is cached."""
    from .ingest import eia930, http, nyiso, sync, tempfc, weather
    cache = http.Cache(config.RAW)
    log("nyiso load and load forecast files, 2026:")
    nyiso.ingest(cache, date(LAST_DAY.year, 1, 1), LAST_DAY, datasets=["load", "loadfc"], log=log)
    weather.ingest_nyiso(cache, LAST_DAY.year, LAST_DAY.year, last=LAST_DAY, log=log)
    log("eia-930:")
    sync.run(cache, eia930.sources(FIRST_INPUT_DAY.year, LAST_DAY.year, first_half=2), log=log, pause=1.0)
    for market in markets.ORDER:
        tempfc.ingest(cache, market, config.START, last_day(market) + pd.Timedelta(days=2), log=log)


# ---------------------------------------------------------------------------------------------
# Hours EIA's copy lacks, and the operator's own days after it ends
# ---------------------------------------------------------------------------------------------

KEYS = ["zone", "ts_utc"]
FILLED = ["spp", "caiso"]           # markets whose study copy is EIA's and whose own archive may be used
SPP_ZIPPED_THROUGH = 2024           # SPP keeps each year up to this one as a single zip
OASIS_GIVE_UP = 3                   # runs in a row with no answer before older days are left alone


def study_end(market: str) -> date:
    """The last operating day of a market in the first study's copy."""
    return EIA_LAST_DAY if market in FILLED else config.END


def days_between(first: date, last: date) -> list[date]:
    from datetime import timedelta
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]


def months_of(days: list[date]) -> list[tuple[int, int]]:
    return sorted({(d.year, d.month) for d in days})


def days_missing(prices: pd.DataFrame, market: str, kind: str, first: date, last: date) -> list[date]:
    """Operating days on which at least one location-hour has no price of this kind."""
    from . import live
    full = live.complete_days(market, prices, kind)
    return [d for d in days_between(first, last) if d not in full]


def lay_in(prices: pd.DataFrame, fetched: pd.DataFrame, kind: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Put fetched hourly prices (zone, ts_utc, price) into hours that have none. A price already
    there is never replaced. Returns the table and the fetched rows that were used."""
    fetched = fetched[KEYS + ["price"]].dropna().drop_duplicates(KEYS, keep="last")
    merged = prices.merge(fetched, on=KEYS, how="outer")
    fill = merged[kind].isna() & merged["price"].notna()
    merged.loc[fill, kind] = merged.loc[fill, "price"]
    used = merged.loc[fill, KEYS + ["price"]].reset_index(drop=True)
    out = merged.drop(columns="price").sort_values(KEYS, kind="stable").reset_index(drop=True)
    return out, used


def join(study: pd.DataFrame, later: pd.DataFrame, market: str, end: date) -> pd.DataFrame:
    """The study's copy through `end`, then the operator's own days after it."""
    from . import live
    cols = KEYS + ["da", "rt"]
    keep = (live.local_days(market, study["ts_utc"]) <= pd.Timestamp(end)).to_numpy()
    after = (live.local_days(market, later["ts_utc"]) > pd.Timestamp(end)).to_numpy()
    out = pd.concat([study.loc[keep, cols], later.loc[after, cols]], ignore_index=True)
    return out.sort_values(KEYS, kind="stable").reset_index(drop=True)


def spp_month(kind: str, year: int, month: int, files) -> pd.DataFrame:
    """SPP's monthly file of hourly prices. For a year SPP has zipped, the file is read out of the
    year's archive with range requests, and only that file is kept."""
    from .ingest import daily, spp, zipfetch
    if year > SPP_ZIPPED_THROUGH:
        return daily.fetch_spp_month(kind, year, month, files)
    stem = "DA" if kind == "da" else "RTBM"
    name = f"{year:04d}/{month:02d}/{stem}-LMP-MONTHLY-SL-{year:04d}{month:02d}.csv"
    url = f"{spp.API}/download/{daily.SPP_FOLDER[kind]}?path=%2F{year:04d}%2F{year:04d}.zip"
    rel = f"spp/archive/{kind}/{name.rsplit('/', 1)[-1]}"
    if files.cache.has(rel):
        content = (files.cache.raw_dir / rel).read_bytes()
    else:
        try:
            content = zipfetch.member(url, name)
        except KeyError:
            raise daily.NotPosted(f"{name} is not in SPP's {year} archive") from None
        files.cache.get(f"{url}#{name}", rel, fetch=lambda _: content)
    return daily.parse_spp_month(daily._text(content))[KEYS + ["price"]]


def caiso_days(kind: str, days: list[date], files, log=print) -> pd.DataFrame:
    """Hourly prices for the days asked, newest first. OASIS answers only for about the last
    three years, so after a few runs in a row with no answer the older days are left alone."""
    from .ingest import daily
    parts, misses = [], 0
    for run in reversed(daily._runs(days, daily.OASIS_MAX_DAYS)):
        try:
            rows = daily.fetch_caiso(kind, run[0], run[-1], files)
        except daily.NotPosted:
            misses += 1
            if misses >= OASIS_GIVE_UP:
                log(f"    caiso {kind}: no answer for {run[0]} and the two runs after it, older days left as they are")
                break
            continue
        misses = 0
        parts.append(daily.hourly(rows))
    if not parts:
        return pd.DataFrame({"zone": pd.Series(dtype=object), "ts_utc": pd.Series(dtype="datetime64[ns, UTC]"),
                             "price": pd.Series(dtype=float)})
    return pd.concat(parts, ignore_index=True)


def fetch_fill(market: str, kind: str, days: list[date], files, log=print) -> pd.DataFrame:
    """The operator's own hourly prices covering the days asked: zone, ts_utc, price."""
    from .ingest import daily
    if market == "spp":
        parts = []
        for year, month in months_of(days):
            try:
                parts.append(spp_month(kind, year, month, files))
            except daily.NotPosted as exc:
                log(f"    spp {kind} {year}-{month:02d}: {exc}")
        return pd.concat(parts, ignore_index=True) if parts else caiso_days(kind, [], files)
    if market == "caiso":
        return caiso_days(kind, days, files, log)
    raise KeyError(market)


def study_copy(market: str) -> pd.DataFrame:
    """The first study's hourly prices for a market, December 2020 warm-up included."""
    from . import compare, live, store
    from .panel import QualityLog
    if market == "nyiso":
        raw = store.read_table("nyiso_hourly")[KEYS + ["da", "rt"]]
        raw["zone"] = raw["zone"].astype(str)
    else:
        raw = compare.market_hourly(market, QualityLog())
    local = live.local_days(market, raw["ts_utc"])
    keep = (local >= pd.Timestamp(config.WARMUP_START)) & (local <= pd.Timestamp(study_end(market)))
    return raw.loc[keep.to_numpy(), KEYS + ["da", "rt"]].reset_index(drop=True)


def _nyiso_days(kind: str, days: list[date], files):
    """New York's settled days straight from its monthly archives: the hourly file, and for a
    real-time day that file lacks, the 5-minute file (docs/plan.md, amendment 21)."""
    from .ingest import daily
    for year, month in months_of(days):
        held = daily.fetch_nyiso_month(kind, year, month, files, closed=True)
        five = None
        for day in [d for d in days if (d.year, d.month) == (year, month)]:
            try:
                yield daily._whole_day(daily.parse_nyiso_frame(held.get(day), kind), "nyiso", day, True)
            except daily.NotPosted:
                if kind != "rt":
                    continue
                if five is None:
                    five = daily.fetch_nyiso_month("rt5m", year, month, files, closed=True)
                try:
                    yield daily._whole_day(daily.parse_nyiso_intervals(five.get(day)), "nyiso", day, True)
                except daily.NotPosted:
                    continue


def operator_days(market: str, first: date, last: date, files) -> pd.DataFrame:
    """The operator's own hourly prices for every day from `first` to `last`: zone, ts_utc, da, rt."""
    from .ingest import daily
    days = days_between(first, last)
    frames = {}
    for kind in ("da", "rt"):
        if market == "nyiso":
            parts = list(_nyiso_days(kind, days, files))
        else:
            parts = [rows for _, rows, _ in daily.fetch_days(market, kind, days, files, date.max)]
        frames[kind] = pd.concat(parts, ignore_index=True)[KEYS + ["price"]].rename(columns={"price": kind})
    out = frames["da"].merge(frames["rt"], on=KEYS, how="outer")
    return out.sort_values(KEYS, kind="stable").reset_index(drop=True)


# ---------------------------------------------------------------------------------------------
# Build and compare
# ---------------------------------------------------------------------------------------------

PANEL = "main_hourly"
SRC = "ppf.extend"


def month_end_on_or_before(day: pd.Timestamp) -> pd.Timestamp:
    """The last day of the last complete month ending on or before a day."""
    day = pd.Timestamp(day)
    if (day + pd.Timedelta(days=1)).day == 1:
        return day
    return day.replace(day=1) - pd.Timedelta(days=1)


def assemble(market: str, files, log=print) -> tuple[pd.DataFrame, list[dict]]:
    """One market's hourly prices for the window, and what was filled for each price."""
    from . import compare
    base = study_copy(market)
    notes = []
    if market in FILLED:
        for kind in ("da", "rt"):
            wanted = days_missing(base, market, kind, config.START, study_end(market))
            fetched = fetch_fill(market, kind, wanted, files, log)
            held = base[KEYS + [kind]].rename(columns={kind: "price"}).dropna()
            check = compare.second_source(held, fetched)
            base, used = lay_in(base, fetched, kind)
            left = days_missing(base, market, kind, config.START, study_end(market))
            notes.append({"market": market, "kind": kind, "days_asked": len(wanted), "days_left": len(left),
                          "hours_filled": int(len(used)), "check": check, "used": used.assign(kind=kind, market=market)})
            log(f"  {market} {kind}: {len(wanted)} days with a hole, {len(used):,} location-hours filled, "
                f"{len(left)} days still short; {check['n']:,} fetched hours also in EIA's copy, "
                f"{check['share_within']:.2%} within a cent")
    first = study_end(market) + pd.Timedelta(days=1)
    later = operator_days(market, first, LAST_DAY, files)
    return join(base, later, market, study_end(market)), notes


def build(res, log=print) -> None:
    """Build the four-market hourly table and register what went into it."""
    from . import clean, compare, live, store
    from .ingest import daily, http
    from .panel import QualityLog
    from .results import fmt_int, fmt_pct, fmt_usd
    files = daily.Files(http.Cache(config.RAW))
    frames, notes = [], []
    for market in MARKETS:
        table, filled = assemble(market, files, log)
        notes += filled
        tz = markets.MARKETS[market].tz
        table = pd.concat([table, clean.local_parts(table["ts_utc"], tz)], axis=1)
        table = table[table["local_date"] <= pd.Timestamp(LAST_DAY)]
        flagged = compare.flag(table.reset_index(drop=True))
        flagged.insert(0, "market", market)
        frames.append(flagged[flagged["local_date"] >= pd.Timestamp(config.START)])
        log(f"  {market}: {len(frames[-1]):,} location-hours through {frames[-1]['local_date'].max().date()}")
    panel = pd.concat(frames, ignore_index=True)
    refs = compare.references(MARKETS)
    end = month_end_on_or_before(compare.window_end(panel, refs))
    panel = panel[panel["local_date"] <= end].reset_index(drop=True)
    quality = QualityLog()
    coverage = compare._coverage(panel, end, quality, MARKETS)
    store.write_table(PANEL, panel)
    store.write_table("t_main_coverage", coverage)
    used = [n["used"] for n in notes if len(n["used"])]
    store.write_table("main_filled", pd.concat(used, ignore_index=True) if used else
                      pd.DataFrame(columns=KEYS + ["price", "kind", "market"]))

    res.drop_prefix("main.data.")
    res.drop_prefix("main.fill.")
    res.drop_prefix("main.window.")
    start = pd.Timestamp(config.START)
    text = lambda d: f"{d:%B} {d.day}, {d.year}"      # noqa: E731
    res.add("main.window.start", str(start.date()), text(start), SRC, "first operating day of the four-market window")
    res.add("main.window.end", str(end.date()), text(end), SRC,
            "end of the last complete month in which every market's reference location has both prices")
    res.add("main.window.end_month", f"{end:%Y-%m}", f"{end:%B} {end.year}", SRC, "the last month of the four-market window")
    res.add("main.window.start_month", f"{start:%Y-%m}", f"{start:%B} {start.year}", SRC, "the first month of the four-market window")
    res.add("main.window.markets", len(MARKETS), compare.COUNT_WORDS[len(MARKETS)], SRC, "markets in the window")
    res.add("main.window.left_out", len(EIA_ONLY), compare.COUNT_WORDS[len(EIA_ONLY)], SRC,
            "markets that end where EIA's copy does, because their own files may not be republished")
    eia_end = pd.Timestamp(EIA_LAST_DAY)
    res.add("main.window.eia_end", str(eia_end.date()), text(eia_end), SRC, "last operating day in EIA's copy")
    after = {m: int((panel.loc[panel["market"] == m, "local_date"] > pd.Timestamp(study_end(m))).sum()) for m in MARKETS}
    res.add("main.data.rows", int(len(panel)), fmt_int(len(panel)), SRC, "location-hours in the four-market table")
    res.add("main.data.rows_added", int(sum(after.values())), fmt_int(sum(after.values())), SRC,
            "location-hours after the first study's copy of each market ends, from the operators' own files")
    n_loc = int(panel.groupby("market")["zone"].nunique().sum())
    res.add("main.data.locations", n_loc, fmt_int(n_loc), SRC, "hubs and zones across the four markets")
    for row in coverage.itertuples():
        k = f"main.data.{row.market}.{row.price}"
        name = f"{markets.MARKETS[row.market].name} {'day-ahead' if row.price == 'da' else 'real-time'}"
        res.add(f"{k}.missing_share", float(row.missing_share), fmt_pct(row.missing_share, 1), SRC,
                f"{name}: share of location-hours in the four-market window with no price")
        res.add(f"{k}.missing_hours", int(row.missing_hours), fmt_int(row.missing_hours), SRC,
                f"{name}: location-hours in the four-market window with no price")
        res.add(f"{k}.days_absent", int(row.days_absent), fmt_int(row.days_absent), SRC,
                f"{name}: days with no price at all at the reference location")
    for n in notes:
        k = f"main.fill.{n['market']}.{n['kind']}"
        name = f"{markets.MARKETS[n['market']].name} {'day-ahead' if n['kind'] == 'da' else 'real-time'}"
        res.add(f"{k}.days_asked", n["days_asked"], fmt_int(n["days_asked"]), SRC,
                f"{name}: days before {text(eia_end)} with at least one hour EIA's copy lacks")
        res.add(f"{k}.hours_filled", n["hours_filled"], fmt_int(n["hours_filled"]), SRC,
                f"{name}: location-hours filled from the operator's own archive")
        res.add(f"{k}.days_left", n["days_left"], fmt_int(n["days_left"]), SRC,
                f"{name}: of those days, the ones still short of an hour after filling")
        c = n["check"]
        if c["n"]:
            res.add(f"{k}.check_n", c["n"], fmt_int(c["n"]), SRC,
                    f"{name}: fetched location-hours that EIA's copy also has")
            res.add(f"{k}.check_share", c["share_within"], fmt_pct(c["share_within"], 2), SRC,
                    f"{name}: share of them within a cent of EIA's copy")
            res.add(f"{k}.check_max_gap", c["max_gap"], fmt_usd(c["max_gap"]), SRC, f"{name}: largest difference from EIA's copy")
    total = int(sum(n["hours_filled"] for n in notes))
    res.add("main.fill.hours_filled", total, fmt_int(total), SRC, "location-hours filled from SPP's and CAISO's own archives")
    for market in MARKETS:      # a look at the live store, which fetched the same later days one at a time
        stored = live.read("prices", market)
        mine = panel[panel["market"] == market][KEYS + ["da", "rt"]]
        both = mine.merge(stored, on=KEYS, suffixes=("", "_live"))
        late = both[(live.local_days(market, both["ts_utc"]) > pd.Timestamp(study_end(market))).to_numpy()]
        same = int(((late["da"].eq(late["da_live"]) | (late["da"].isna() & late["da_live"].isna()))
                    & (late["rt"].eq(late["rt_live"]) | (late["rt"].isna() & late["rt_live"].isna()))).sum())
        log(f"  {market}: {same:,} of {len(late):,} later location-hours equal to the live store's")
    log(f"four-market window: {len(panel):,} location-hours, {start.date()} to {end.date()}")


def analyze(res, log=print) -> dict:
    """Q6 again on the four-market window."""
    from . import compare, store
    panel = store.read_table(PANEL)
    end = pd.Timestamp(res.entries["main.window.end"]["value"])
    copy_checks(res, log)
    return compare.comparison(res, panel, MARKETS, "main.q6", "t_main", end=end, src=f"{SRC}.analyze", log=log)


def register_repeats(res, market: str, table: pd.DataFrame) -> None:
    """Hours in which a market's copy repeats the price of the hour before at every location,
    counted from that copy alone (docs/plan.md, amendment log)."""
    from . import compare
    from .livebuild import days_text
    from .results import fmt_int, fmt_pct
    found = compare.repeated_hours(table)
    name, k, src = markets.MARKETS[market].name, f"markets.copy.{market}", f"{SRC}.register_repeats"
    last = int((found["local_hour"] == found["local_hour"].max()).sum()) if len(found) else 0
    days = sorted({pd.Timestamp(d).date() for d in found["local_date"]})
    cells = int(found["locations"].sum())
    priced = int(table["rt"].notna().sum())
    res.drop_prefix(f"{k}.")
    res.add(f"{k}.repeat_hours", int(len(found)), fmt_int(len(found)), src,
            f"{name}: hours in which every location's real-time price equals its own price the hour before")
    res.add(f"{k}.repeat_location_hours", cells, fmt_int(cells), src, f"{name}: location-hours in those hours")
    res.add(f"{k}.repeat_last_hours", last, fmt_int(last), src, f"{name}: of those hours, the ones that are the last hour of a day")
    res.add(f"{k}.repeat_days", len(days), fmt_int(len(days)), src, f"{name}: days with at least one such hour")
    res.add(f"{k}.repeat_days_text", [str(d) for d in days], days_text(days), src, f"{name}: those days")
    res.add(f"{k}.repeat_share", cells / priced if priced else 0.0, fmt_pct(cells / priced if priced else 0.0, 2), src,
            f"{name}: those location-hours as a share of its location-hours with a real-time price")


def copy_checks(res, log=print) -> None:
    """Checks on the federal copy that need no other source. MISO is the one market where the first
    comparison found hours the copy repeats."""
    from . import store
    seven = store.read_table("markets_hourly")
    register_repeats(res, "miso", seven[seven["market"] == "miso"])
    log(f"  miso: {res.text('markets.copy.miso.repeat_hours')} hours repeat the hour before, on {res.text('markets.copy.miso.repeat_days_text')}")


def nyiso_extras_after() -> pd.DataFrame:
    """New York's zonal load, statewide load and temperature for the hours after the first study
    ends, by the first study's rules: the last row in file order wins, load at or below zero is
    missing, and the statewide load needs all eleven zones."""
    from . import clean, panel, store
    first = pd.Timestamp(config.END, tz=config.NYISO_TZ) + pd.Timedelta(days=1)
    zones = config.NYISO_ZONE_ORDER
    load = panel._ordered("load", "ts_utc, zone, load_mw")
    load = load[(load["ts_utc"] >= first) & load["zone"].isin(zones)]
    load = clean.drop_duplicates(load, KEYS)
    load = load[load["load_mw"] > 0]
    count = load.groupby("ts_utc")["load_mw"].transform("size")
    load = load.assign(nyca_load_mw=load.groupby("ts_utc")["load_mw"].transform("sum").where(count == len(zones)))
    wx = store.read("nyiso", "weather", "ts_utc, zone, temp_f")
    wx = clean.drop_duplicates(wx[wx["ts_utc"] >= first], KEYS)
    out = load[KEYS + ["load_mw", "nyca_load_mw"]].merge(wx[KEYS + ["temp_f"]], on=KEYS, how="outer")
    out["zone"] = out["zone"].astype(str)
    return out.sort_values(KEYS, kind="stable").reset_index(drop=True)
