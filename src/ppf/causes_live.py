"""Why the latest day's highest price was what it was, and the store that needs (docs/plan.md, section 10,
"The daily page").

The highest hour of the latest finished day in each market is explained with the study's own code and its
forward fit, which sees the 90 days before the day and nothing later. New York keeps its files for good and they
are small, so each run reads the last months again. SPP's and California's are large or slow to ask for, so their
price parts, what they held or paid for reserves, and the lines with a cost are stored here one day at a time.
Texas deletes its files within a week, so each finished day is cut down and stored as well. The months before the
first of those days came from the archive behind ERCOT's free account, which the daily job never uses.

A market whose files cannot be read gets no explanation that day. Its prices, and the other markets, do not
depend on them.
"""
from __future__ import annotations

import gzip
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, fields
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from . import causes, causes_data, causes_study, checks, clean, drivers, line_names, live, markets, store, weights, yesterday
from .ingest import caiso_causes, daily, ercot_causes, nyiso_causes, spp_causes
from .results import Results, fmt_num, fmt_pct, fmt_usd

EXPLAINED = ("nyiso", "spp", "caiso", "ercot")
RESERVES = {"nyiso": "reserves", "spp": "reserves", "caiso": "held", "ercot": "reserves"}       # the check on reserves each market's files allow
WINDOW = 2 * weights.FORWARD                # days before the day that are read: 90 for its fit, and 90 more for theirs
SHOWN = 0.03                                # a line is listed when it carried at least this share of the charge
ERCOT_PAGE_DAYS = 7                         # how far back ERCOT's page is asked for a day
HOUR = pd.Timedelta(hours=1)
STAMP = "%Y-%m-%dT%H:%M:%SZ"
SPP_KEYS = ["name", "facility", "contingency"]
# What is stored of a market whose files are not read again on every run, and what tells the rows of each table apart.
STORED = {"spp": {"parts": ["zone", "ts_utc"], "lines": ["name", "ts_utc"], "hours": ["ts_utc"]},
          "caiso": {"parts": ["zone", "ts_utc"], "lines": ["constraint", "ts_utc"], "congestion": ["ts_utc"], "hours": ["ts_utc"]}}
ENOUGH = 0.95                               # share of a day's intervals SPP's files, and California's line costs, must cover before it is stored


class NoRise(daily.NotPosted):
    """The price was no higher than usual, so there is no rise to split. It happens on mild days with no spike."""


@dataclass
class Tables:
    """What an explanation is read from."""
    parts: pd.DataFrame                     # zone, ts_utc, energy, losses, congestion by hour
    lines: pd.DataFrame                     # SPP: ts_utc, name, facility, contingency, cost. The others: ts_utc, constraint, cost
    hours: pd.DataFrame                     # ts_utc, and reserve or held; for SPP also how many of the hour's intervals the line file covers
    congestion: pd.DataFrame | None = None  # but for SPP: the intervals whose line costs can be used. Texas's have the end of each run as well

    def between(self, start: pd.Timestamp | None, end: pd.Timestamp) -> "Tables":
        """The same tables from `start` up to `end`, with nothing from `end` on."""
        def cut(t):
            if t is None:
                return None
            stamps = t.index if isinstance(t.index, pd.DatetimeIndex) else t["ts_utc"]
            keep = stamps < end if start is None else (stamps >= start) & (stamps < end)
            return t[np.asarray(keep)]
        return Tables(*(cut(getattr(self, f.name)) for f in fields(self)))


def _day_after(market: str, day) -> pd.Timestamp:
    return daily.day_start(market, (pd.Timestamp(day) + pd.Timedelta(days=1)).date())


# ---------------------------------------------------------------------------------------------
# One day from the operator's files
# ---------------------------------------------------------------------------------------------

def _spp_intervals(files: daily.Files, series: str, day: date, folder: str, parse, workers: int = 8) -> pd.DataFrame:
    """A day's 5-minute files, for a series whose single file for the day is not posted yet."""
    listing = json.loads(files.raw(daily.spp_interval_list_url(day, spp_causes.FOLDER[series])))
    paths = sorted(item["path"] for item in listing if item.get("type") == "file")
    if not paths:
        raise daily.NotPosted(f"SPP has no {series} files for {day}")
    one = lambda path: files.read(spp_causes.file_url(series, path), f"{folder}/{day:%Y%m%d}/{path.rsplit('/', 1)[-1]}", parse)     # noqa: E731
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return pd.concat(list(pool.map(one, paths)), ignore_index=True)


def spp_day(files: daily.Files, day: date, partial: bool = False) -> Tables:
    """One operating day of SPP as the store keeps it. Raises NotPosted when a file is missing or short. SPP never posts
    an interval or more on about one day in four, so a day waits only when over 5% of them or its last one is missing."""
    text = lambda content: content.decode("utf-8-sig", errors="replace")            # noqa: E731
    slots = pd.date_range(daily.day_start("spp", day), periods=12 * daily.expected_hours("spp", day), freq="5min").as_unit("ns")

    def short_of(stamps) -> bool:
        seen = slots.isin(pd.DatetimeIndex(stamps))
        return seen.mean() < ENOUGH or not seen[-1]

    stamp, folder = f"{day:%Y%m%d}", f"/{day:%Y}/{day:%m}/By_Day"

    def single_or_many(series, name, rel, many, parse):
        try:
            return files.read(spp_causes.file_url(series, f"{folder}/{name}"), rel, parse)
        except daily.NotPosted:
            return _spp_intervals(files, series, day, many, parse)

    costs = files.read(spp_causes.file_url("lines", f"{folder}/RTBM-DAILY-BC-{stamp}.csv"), f"live/spp/lines/{day:%Y}/{stamp}.csv",
                       lambda c: spp_causes.parse_lines(spp_causes._frame(text(c))))
    lines = spp_causes.hourly_lines(costs)
    # the daily update has just read the same price files, so these come from its cache
    five = single_or_many("prices", f"RTBM-LMP-DAILY-SL-{stamp}.csv", f"live/spp/rt/{day:%Y}/RTBM-LMP-DAILY-SL-{stamp}.csv",
                          "live/spp/rt_interval", lambda c: spp_causes.parse_parts_day(text(c)))
    reserve = single_or_many("reserves", f"RTBM-MCP-DAILY-{stamp}.csv", f"live/spp/reserves/{day:%Y}/{stamp}.csv", "live/spp/reserve_interval",
                             lambda c: spp_causes.parse_reserves(spp_causes._frame(text(c), dtype={"Reserve Zone": str})))
    five = five.drop_duplicates(["zone", "ts_utc"], keep="last")
    waiting = [w for w, stamps in (("prices", five["ts_utc"]), ("line costs", costs["ts_utc"]), ("reserve prices", reserve["ts_utc"])) if short_of(stamps)]
    # an hour's parts are the mean of the intervals it has, as its price is, and it needs half of them
    g = five.assign(ts_utc=five["ts_utc"].dt.floor("h")).groupby(["zone", "ts_utc"])
    parts = g[["energy", "losses", "congestion"]].mean()[g.size() >= 6].reset_index()
    covered = lines[lines["name"] == ""].set_index("ts_utc")["n"]
    hours = pd.DataFrame({"ts_utc": pd.date_range(daily.day_start("spp", day), periods=daily.expected_hours("spp", day), freq="h").as_unit("ns")})
    hours["reserve"] = hours["ts_utc"].map(reserve.groupby(reserve["ts_utc"].dt.floor("h"))["price"].mean())
    hours["line_intervals"] = hours["ts_utc"].map(covered).fillna(0).astype(int)
    inside = lambda t: t[t["ts_utc"].isin(hours["ts_utc"])].reset_index(drop=True)          # noqa: E731
    out = Tables(inside(parts), inside(lines[lines["name"] != ""])[["ts_utc"] + SPP_KEYS + ["cost"]], hours)
    if waiting and not partial:
        raise daily.NotPosted(f"SPP's {' and '.join(waiting)} for {day} are not complete yet")
    return out


def caiso_day(files: daily.Files, day: date, partial: bool = False) -> Tables:
    """One operating day of California as the store keeps it, from four answers of OASIS. Raises NotPosted when one is
    missing or short."""
    def read(series, parse):
        return files.read(caiso_causes.month_url(series, day, day), f"live/caiso/{series}/{day:%Y}/{day:%Y%m%d}.zip", parse, pause=daily.OASIS_PAUSE)

    def costs_in(series):
        try:
            return read(series, caiso_causes.parse_lines)
        except daily.NotPosted:             # on 3 of the 2,279 days read for the study one of the two reports was empty
            if not partial:
                raise
            return pd.DataFrame({"ts_utc": pd.DatetimeIndex([], tz="UTC"), "line": [], "contingency": [], "cost": []})

    # the daily update has just read the same price file, so this comes from its cache
    five = files.read(daily.caiso_url("rt", day, day), daily.caiso_path("rt", day, day), caiso_causes.parse_prices, pause=daily.OASIS_PAUSE)
    lines = pd.concat([costs_in(series) for series in caiso_causes.LINES], ignore_index=True)
    held = read("reserves", caiso_causes.parse_reserves)
    five = five.dropna().drop_duplicates(["zone", "ts_utc"], keep="last")
    if five["zone"].nunique() < len(daily.LOCATIONS["caiso"]):
        raise daily.NotPosted(f"California's price parts for {day} do not cover every hub")
    congestion, costs, _, _ = causes_data.pair_caiso(five, lines)
    hours = pd.DataFrame({"ts_utc": pd.date_range(daily.day_start("caiso", day), periods=daily.expected_hours("caiso", day), freq="h").as_unit("ns")})
    hours["held"] = hours["ts_utc"].map(held.groupby(held["ts_utc"].dt.floor("h"))["held"].mean())
    parts = causes_data.caiso_hours(five, five.head(0))[["zone", "ts_utc", "energy", "losses", "congestion"]]
    out = Tables(parts[parts["ts_utc"].isin(hours["ts_utc"])].reset_index(drop=True), costs, hours, congestion.rename_axis(columns=None))
    short = [w for w, bad in (("prices", len(five) < ENOUGH * 36 * len(hours) or len(out.parts) < 3 * len(hours)),
                              ("line costs", len(congestion) < ENOUGH * five["ts_utc"].nunique()), ("reserves", hours["held"].isna().any())) if bad]
    if short and not partial:
        raise daily.NotPosted(f"California's {' and '.join(short)} for {day} are not complete yet")
    return out


DAY_OF = {"spp": spp_day, "caiso": caiso_day}


# ---------------------------------------------------------------------------------------------
# The store
# ---------------------------------------------------------------------------------------------

def _text(frame: pd.DataFrame) -> str:
    out = frame.copy()
    for col in out.columns:
        if isinstance(out[col].dtype, pd.DatetimeTZDtype):
            out[col] = out[col].dt.strftime(STAMP)
    return out.to_csv(index=False, lineterminator="\n")


def _save(frame: pd.DataFrame, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_text(frame), encoding="utf-8", newline="\n")
    return path


def write_packed(table: str, market: str, day: date, frame: pd.DataFrame, root=None) -> Path:
    """A table with a row for every interval, compressed. The same rows always make the same bytes."""
    path = live.day_path(table, market, day, root).with_suffix(".csv.gz")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(_text(frame).encode("utf-8"), mtime=0))
    return path


def _stamped(frame: pd.DataFrame, col: str = "ts_utc") -> pd.DataFrame:
    frame[col] = pd.to_datetime(frame[col], utc=True).astype("datetime64[ns, UTC]")
    return frame


def write_day(market: str, day: date, t: Tables, root=None) -> None:
    """A day's tables, as one small file each. A line of SPP's is one row, with a column for each hour counted from
    midnight. California's have a row for every interval and are compressed. The hours come last, since that file
    marks the day as held."""
    parts = t.parts[["zone", "ts_utc", "energy", "losses", "congestion"]].round(4)
    if market == "spp":
        _save(parts, live.day_path("parts", market, day, root))
        hour = ((t.lines["ts_utc"] - daily.day_start(market, day)) / HOUR).round().astype(int)
        wide = t.lines.assign(hour=hour, cost=t.lines["cost"].round(4)).pivot(index=SPP_KEYS, columns="hour", values="cost")
        wide = wide.reindex(columns=range(daily.expected_hours(market, day))).reset_index()
        _save(wide, live.day_path("lines", market, day, root))
    else:
        write_packed("parts", market, day, parts, root)
        write_packed("lines", market, day, t.lines.round(4).sort_values(["constraint", "ts_utc"], kind="stable")[["constraint", "ts_utc", "cost"]], root)
        write_packed("congestion", market, day, t.congestion.rename_axis("ts_utc").round(4).reset_index(), root)
    _save(t.hours.round(4), live.day_path("hours", market, day, root))


def write_history(market: str, t: Tables, root=None) -> None:
    for name in STORED[market]:
        path, table = live.history_path(name, market, root), getattr(t, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        table = table.rename_axis("ts_utc").reset_index() if name == "congestion" else table.reset_index(drop=True)
        table.to_parquet(path, compression="zstd", index=False)


def read_stored(market: str, root=None, since: date | None = None) -> Tables:
    """What is stored for a market, from a day on. A day file is read in place of the same hours in the history file."""
    out = {}
    for name, keys in STORED[market].items():
        parts = [_stamped(pd.read_parquet(p)) for p in [live.history_path(name, market, root)] if p.exists()]
        for path in sorted((live._root(root) / name / market).glob("*/*.csv*")):
            day = date.fromisoformat(path.name[:10])
            if since is not None and day < since:
                continue
            rows = pd.read_csv(path, float_precision="round_trip", keep_default_na=name != "lines", na_values=[""])
            if name == "lines" and market == "spp":
                rows = rows.melt(id_vars=SPP_KEYS, var_name="hour", value_name="cost").dropna(subset=["cost"])
                rows["ts_utc"] = daily.day_start(market, day) + pd.to_timedelta(rows.pop("hour").astype(int), unit="h")
            parts.append(_stamped(rows))
        if not parts:
            raise daily.NotPosted(f"nothing is stored for {markets.MARKETS[market].name} yet")
        rows = pd.concat(parts, ignore_index=True).drop_duplicates(keys, keep="last")
        out[name] = rows[rows["ts_utc"] >= daily.day_start(market, since)].reset_index(drop=True) if since else rows.reset_index(drop=True)
    if "congestion" in out:
        out["congestion"] = out["congestion"].set_index("ts_utc").sort_index()
    return Tables(**out)


def held_days(market: str, root=None, seeded: str = "hours") -> set[date]:
    """The operating days the store can explain: those in the table it was seeded with, and those stored since."""
    path = live.history_path(seeded, market, root)
    held = set() if not path.exists() else {d.date() for d in live.local_days(market, _stamped(pd.read_parquet(path))["ts_utc"])}
    return held | {date.fromisoformat(p.stem) for p in live.day_files("hours", market, root)}


def collect(market: str, files, root=None, now: pd.Timestamp | None = None, log=print, fetch=None) -> list[date]:
    """Store every finished day that is not held yet. Returns the days added."""
    fetch = fetch or DAY_OF[market]
    today, held, added = live.today(market, now or pd.Timestamp.now(tz="UTC")), held_days(market, root), []
    first = today - timedelta(days=live.LOOK_BACK)
    if held:
        first = min(first, max(held) + timedelta(days=1))
    for day in (first + timedelta(days=n) for n in range((today - first).days)):
        if day in held:
            continue
        try:
            write_day(market, day, fetch(files, day, partial=day < today - timedelta(days=live.SETTLE_DAYS)), root)
        except daily.NotPosted as exc:
            log(f"  {market}: {exc}")
            continue
        added.append(day)
    return added


def study_tables(market: str) -> Tables:
    """The same tables from the study's store, which reaches back to 2020. An hour of SPP's the study left out, such
    as one SPP priced again afterwards, is marked as having no line costs."""
    parts = store.read_table(f"causes_{market}_parts")[["zone", "ts_utc", "energy", "losses", "congestion"]]
    hours = store.read_table(f"causes_{market}_conditions")[["ts_utc", checks.CHECKS[RESERVES[market]].column]]
    if market != "spp":
        return Tables(parts, store.read_table(f"causes_{market}_costs"), hours, store.read_table(f"causes_{market}_congestion").set_index("ts_utc"))
    lines, covered = causes_data.spp_hourly()
    how = store.read_table("causes_spp_paired").set_index("ts_utc")["how"]
    hours = hours.assign(line_intervals=np.where(hours["ts_utc"].map(how).eq("exact"), 12, 0))
    lost = hours.loc[(hours["line_intervals"] == 12) & (hours["ts_utc"].map(covered) != 12), "ts_utc"]
    if len(lost):           # an hour counted as covered with no costs reads as one with no line at its limit
        raise ValueError(f"SPP's line costs are missing for {len(lost)} hours the study counts as covered, the last on "
                         f"{lost.max().tz_convert(markets.MARKETS['spp'].tz):%Y-%m-%d}")
    return Tables(parts, lines[["ts_utc"] + SPP_KEYS + ["cost"]].reset_index(drop=True), hours)


# ---------------------------------------------------------------------------------------------
# New York
# ---------------------------------------------------------------------------------------------

def nyiso_tables(files: daily.Files, day: pd.Timestamp, now: pd.Timestamp) -> Tables:
    """The last six months of line costs, 5-minute prices and reserve prices, from NYISO's monthly archives.
    The archive of a month still under way grows every day, so it is read fresh and never kept."""
    settled, day = live.today("nyiso", now) - timedelta(days=live.SETTLE_DAYS), pd.Timestamp(day)

    def month(job) -> pd.DataFrame:
        dataset, y, m = job
        url, parse = nyiso_causes.month_url(dataset, y, m), lambda c: nyiso_causes.parse_month(dataset, c)
        if (pd.Timestamp(y, m, 1) + pd.offsets.MonthEnd(0)).date() < settled:
            return files.read(url, nyiso_causes.raw_path(dataset, y, m), parse)
        return parse(files.raw(url))

    def read(dataset: str, back: int) -> pd.DataFrame:
        first = day - pd.Timedelta(days=back)
        with ThreadPoolExecutor(max_workers=4) as pool:
            return pd.concat(list(pool.map(month, [(dataset, y, m) for y, m in causes_data.month_range((first.year, first.month), (day.year, day.month))])),
                             ignore_index=True)

    end = _day_after("nyiso", day)
    lines, prices, reserve = read("lines", WINDOW), read("prices", WINDOW), read("reserve_prices", checks.DAYS)
    prices = (prices[prices["ts_utc"] < end].drop_duplicates(["zone", "ts_utc", "off_grid"], keep="last")
              .sort_values(["ts_utc", "off_grid", "zone"], kind="stable").reset_index(drop=True))
    congestion, costs, _ = causes_data.pair_nyiso(prices, lines)
    return Tables(causes_data.hourly_parts(prices), costs, causes_data.hourly_reserve(reserve), congestion[daily.LOCATIONS["nyiso"]])


# ---------------------------------------------------------------------------------------------
# The answer
# ---------------------------------------------------------------------------------------------

def panel(market: str, t: Tables) -> weights.Panel:
    if market != "spp":
        congestion, costs = t.congestion, t.lines
    else:
        wide = t.parts.pivot(index="ts_utc", columns="zone", values="congestion").reindex(columns=daily.LOCATIONS[market]).dropna()
        congestion = wide[wide.index.isin(t.hours.loc[t.hours["line_intervals"] == 12, "ts_utc"])].sort_index()
        costs = t.lines.assign(constraint=t.lines["name"].map(causes_data.spp_labels(t.lines.assign(n=1))))
    days = clean.local_parts(congestion.index.to_series(), markets.MARKETS[market].tz)["local_date"]
    return weights.build_panel(congestion, costs.rename(columns={"ts_utc": "stamp"})[["stamp", "constraint", "cost"]], days)


def _number(value) -> float | None:
    return None if value is None or pd.isna(value) else float(value)


def explain(market: str, t: Tables, top: dict, penalty: float, names_lines: bool = True,
            resamples: int = weights.RESAMPLES) -> dict:
    """The day's highest hour, by the rules of Q13 to Q15 with the forward fit. `top` is the day's summary
    from ppf.yesterday."""
    row = pd.DataFrame([{"ts_utc": pd.Timestamp(top["top_utc"]), "rt": top["top_price"], "baseline": top["top_usual"]}])
    return explain_hours(market, t, top["top_zone"], row, penalty, names_lines, resamples)


def explain_hours(market: str, t: Tables, zone: str, hours: pd.DataFrame, penalty: float, names_lines: bool = True,
                  resamples: int = weights.RESAMPLES) -> dict:
    """One location's spike hours taken together, each from the 90 days before its own day. `hours` has the time, the
    price and the usual price of each. Reserves are checked at the highest."""
    tz = markets.MARKETS[market].tz
    days, at = clean.local_parts(hours["ts_utc"], tz)["local_date"], hours.loc[hours["rt"].idxmax(), "ts_utc"]
    first, day = days.min(), days.max()
    t = t.between(None, _day_after(market, day))
    parts = causes.usual_parts(t.parts.assign(shared=t.parts["energy"] + t.parts["losses"]), tz)
    split = causes.split(hours.assign(event="these", zone=zone)[["event", "zone", "ts_utc", "rt", "baseline"]], parts).iloc[0]
    if split["kind"] == "unknown":
        held = parts[(parts["zone"] == zone) & parts["ts_utc"].isin(hours["ts_utc"])].dropna(subset=["usual_shared", "usual_congestion", "shared", "congestion"])
        if len(held) == len(hours):
            raise NoRise(f"{market}'s highest price on {day:%Y-%m-%d} was no higher than usual")
        raise daily.NotPosted(f"{market} has no price parts for the spike hours of {day:%Y-%m-%d}")
    check = checks.CHECKS[RESERVES[market]]
    conditions = checks.Conditions(market, t.hours[["ts_utc", check.column]])
    reserve, line = conditions.level(check, at)
    out = {"kind": split["kind"], "shared_above": float(split["shared_above"]), "congestion_above": float(split["congestion_above"]),
           "congestion": float(split["congestion"]), "reserves": conditions.seen(check.key, at), "reserve": _number(reserve),
           "reserve_line": _number(line), "named": False, "lines": [], "fails": [], "top_fail": None}
    if split["kind"] == "market-wide":
        return out
    p = panel(market, t)
    before = [first - pd.Timedelta(days=weights.FORWARD), day - pd.Timedelta(days=1)]
    fits = causes.Fits(market, p, penalty, {"forward": weights.predictions(p, penalty, "forward", first=before[0], last=before[1])},
                       causes_study.PER_HOUR[market], names_lines)
    got = causes.explain_lines(fits, zone, pd.DatetimeIndex(hours["ts_utc"]), float(split["congestion"]), "forward", resamples)
    clear = [e for e in got["entries"] if e["clear"] and e["dollars"] > 0 and e["dollars"] >= SHOWN * got["actual_paired"]]
    out |= {"named": got["passes"], "r2": _number(got["r2"]), "predicted": got["predicted"], "unexplained": got["unexplained"],
            "matched": got["share_paired"], "matched_charge": got["actual_paired"], "fails": [k for k, ok in got["checks"].items() if not ok]}
    if got["passes"]:
        out["lines"] = [{"line": e["lines"][0], "together": e["lines"][1:], **{k: e[k] for k in ("dollars", "low", "high")}} for e in clear]
    if "top" in out["fails"]:
        out["top_fail"] = "share" if got["entries"] and got["entries"][0]["clear"] else "range"
    return out


def fit_rules(market: str, study) -> tuple[float, bool]:
    """The penalty of a market's fit, and whether its forward fits have been good enough to name a line."""
    return float(study.value(f"causes.{market}.fit.penalty")), study.value(f"causes.{market}.fit.forward.2022_on.all.r2") >= causes.MIN_R2


def run(files, root=None, now: pd.Timestamp | None = None, study=None, log=print, only: list[str] | None = None,
        fetch=None, resamples: int = weights.RESAMPLES, collecting: bool = True, texas=None, read_texas=ercot_causes.read_day) -> dict[str, dict]:
    """The explanation of each market's latest finished day. It is worked out on quiet days too, so a file that
    has moved is noticed before the first day that needs it. `fetch` reads a day in place of the market's own reader.
    `texas` is where ERCOT's reports are read from: its public page, or the copies saved from it."""
    now, out = now or pd.Timestamp.now(tz="UTC"), {}
    for market in only or EXPLAINED:
        prices = live.read("prices", market, root)
        hourly = yesterday.table(market, prices) if len(prices) else None
        day = None if hourly is None else yesterday.latest_day(market, hourly)
        if day is None:
            continue
        answer, error, top = None, None, yesterday.day_summary(market, hourly, day)
        try:
            if market == "ercot":
                if collecting:
                    collect_ercot(texas, root, now, log, read_texas)
                if day.date() not in ercot_days(root):
                    raise daily.NotPosted(f"ERCOT's files for {day:%Y-%m-%d} are not in yet")
                tables = texas_tables(root, (day - pd.Timedelta(days=WINDOW)).date())
            elif market in STORED:
                for added in collect(market, files, root, now, log, fetch) if collecting else []:
                    log(f"  {market}: line costs and price parts stored for {added}")
                if day.date() not in held_days(market, root):
                    raise daily.NotPosted(f"{markets.MARKETS[market].name}'s files for {day:%Y-%m-%d} are not in yet")
                tables = read_stored(market, root, (day - pd.Timedelta(days=WINDOW)).date())
            else:
                tables = nyiso_tables(files, day, now)
            answer = explain(market, tables, top, *fit_rules(market, study), resamples)
        except NoRise:
            pass
        except Exception as exc:            # one market's files must never take the page down
            error = f"{type(exc).__name__}: {exc}"[:300]
            log(f"  {market}: no explanation. {error}")
        found = {"day": f"{day:%Y-%m-%d}"}
        if not top["top_is_spike"]:
            out[market] = found | {"status": "quiet"}
        else:
            out[market] = found | ({"status": "no files"} if answer is None else {"status": "explained", **answer})
        if error or market != "ercot" or not collecting:        # what went wrong on ERCOT's page has been noted already
            _note(market, error, root)
        log(f"  {market}: {day:%Y-%m-%d} " + (out[market]["status"] if answer is None or not top["top_is_spike"] else
                                              f"{answer['kind']}" + (f", {answer['lines'][0]['line']}" if answer["lines"] else "")))
    return out


# The one reason the page gives when a day misses the bar, the plainest first. The last is about the market and not the day.
REASONS = ("paired", "close", "fit", "top", "market")
NAMED_AT_MOST = 2           # lines named in a market's sentence


def register(res: Results, market: str, answer: dict | None, zone: str, is_spike: bool) -> dict:
    """A market's explanation as registered numbers, and the words the page prints around them. A day with
    nothing to explain registers none."""
    from .causes_report import SHARED_IS, usd, whereabouts
    if not is_spike:
        return {"status": "quiet"}
    if market not in EXPLAINED:
        return {"status": "not covered"}
    if answer is None or answer["status"] != "explained":
        return {"status": "no files"}
    name, a = markets.MARKETS[market].name, answer

    def add(key, value, text, note):
        res.add(f"live.{market}.why.{key}", value, text, "ppf.causes_live.explain", f"{name}, the day's highest hour: {note}")

    def side(value: float) -> str:
        return "level" if abs(value) < 0.5 else "above" if value > 0 else "below"

    words = {"status": "explained", "kind": a["kind"], "where": whereabouts(market, zone)["where"], "shared": side(a["shared_above"]),
             "congestion": side(a["congestion_above"]), "reserves": a["reserves"], "named": a["named"], "lines": [],
             "reason": next((r for r in REASONS if r in a["fails"]), None), "top_fail": a["top_fail"],
             "partly": a.get("matched", 1.0) < 0.995}
    for key, what in (("shared", SHARED_IS.get(market, "energy and losses")), ("congestion", "congestion")):
        gap = a[f"{key}_above"]
        add(key, abs(gap), usd(abs(gap)), f"how far {what} stood {'above' if gap >= 0 else 'below'} the usual level")
    if market == "ercot" and a["reserves"]:     # high for the month can still be a few cents there, so the page gives the figure
        add("reserve", a["reserve"], fmt_usd(a["reserve"]), "the price of reserves in that hour, above the 95th percentile of the month before")
    if a["named"]:
        add("charge", a["congestion"], usd(a["congestion"]), "the congestion charge")
        for n, line in enumerate(a["lines"][:NAMED_AT_MOST], start=1):
            label = " and ".join(line_names.label(market, x) for x in [line["line"], *line["together"]])
            add(f"l{n}.dollars", line["dollars"], usd(line["dollars"]), f"{label}: dollars of the congestion charge")
            add(f"l{n}.range", [line["low"], line["high"]], f"{usd(line['low'])} to {usd(line['high'])}", f"{label}: middle 95% over resampled days")
            introduced = any(line_names.bare(x["line"]) == line_names.CABLE for x in a["lines"][:n - 1])
            words["lines"].append({"id": f"l{n}", "plain": line_names.plain(market, line["line"], introduced), "label": label})
    elif words["reason"] == "paired":
        add("matched", a["matched"], fmt_pct(a["matched"], 0), "share of its intervals with usable line costs")
    elif words["reason"] == "close":
        add("predicted", a["predicted"], usd(a["predicted"]), "what the lines at their limit add up to")
        add("matched_charge", a["matched_charge"], usd(a["matched_charge"]), "the congestion charge in the intervals with usable line costs")
    elif words["reason"] == "fit":
        add("r2", a["r2"], fmt_num(a["r2"], 2), "R-squared at this location over the 90 days before")
    return words


def replay(market: str, first: date, last: date, penalty: float, root=None, resamples: int = weights.RESAMPLES,
           tables: Tables | None = None) -> pd.DataFrame:
    """What this page would have said about every day with a spike from `first` to `last`, worked out from the study's
    tables with the same function the daily job calls."""
    t, rows = tables or study_tables(market), []
    hourly = yesterday.table(market, live.read("prices", market, root))
    recent = hourly[hourly["local_date"] >= pd.Timestamp(first) - pd.Timedelta(days=yesterday.BASELINE_LOOKBACK)]
    flagged = drivers.flag_hourly(recent.reset_index(drop=True))
    inside = flagged["rt_spike"] & (flagged["local_date"] >= pd.Timestamp(first)) & (flagged["local_date"] <= pd.Timestamp(last))
    for day in sorted(flagged.loc[inside, "local_date"].unique()):
        top = yesterday.day_summary(market, hourly, day)
        start = daily.day_start(market, (pd.Timestamp(day) - pd.Timedelta(days=WINDOW)).date())
        got = explain(market, t.between(start, _day_after(market, day)), top, penalty, True, resamples)
        rows.append({"day": pd.Timestamp(day), "ts_utc": pd.Timestamp(top["top_utc"]), "zone": top["top_zone"], "price": top["top_price"],
                     "kind": got["kind"], "named": got["named"], "line": got["lines"][0]["line"] if got["lines"] else "",
                     "fails": ";".join(got["fails"]), "predicted": got.get("predicted", np.nan)})
    return pd.DataFrame(rows)


def _note(market: str, error: str | None, root=None) -> None:
    status = live.read_status(root)
    live.write_status({**status, market: {**status.get(market, {}), "why_error": error}}, root)


# ---------------------------------------------------------------------------------------------
# Texas: a cut-down copy of each finished day
# ---------------------------------------------------------------------------------------------

PACKED = ("runs", "lines")          # tables of a row per dispatch run, stored compressed


def ercot_days(root=None) -> set[date]:
    return {date.fromisoformat(p.stem) for p in live.day_files("hours", "ercot", root)}


def collect_ercot(source, root=None, now: pd.Timestamp | None = None, log=print, read_day=ercot_causes.read_day) -> list[date]:
    """Store every finished day ERCOT's page still has and the store does not. Returns the days added."""
    today, added, error = live.today("ercot", now or pd.Timestamp.now(tz="UTC")), [], None
    try:
        wanted = [d for d in (today - timedelta(days=n) for n in range(ERCOT_PAGE_DAYS, 0, -1)) if d not in ercot_days(root)]
        listed = {report: source.list(report) for report in ercot_causes.READ} if wanted else {}
        for day in wanted:
            try:
                got = read_day(day, source, partial=day < today - timedelta(days=live.SETTLE_DAYS), listed=listed)
            except daily.NotPosted as exc:
                log(f"  ercot: {exc}")
                continue
            for table in PACKED:
                write_packed(table, "ercot", day, got[table], root)
            _save(got["hours"], live.day_path("hours", "ercot", day, root))        # last, since it marks the day as held
            added.append(day)
            log(f"  ercot: {len(got['runs'])} dispatch runs and {len(got['lines'])} line costs stored for {day}")
    except Exception as exc:                # a day already held can still be explained
        error = f"{type(exc).__name__}: {exc}"[:300]
        log(f"  ercot: line files could not be read. {error}")
    _note("ercot", error, root)
    return added


def write_texas_history(parts: pd.DataFrame, reserve: pd.Series, runs: pd.DataFrame, lines: pd.DataFrame, root=None) -> None:
    """The time before the first saved run, from the study's tables. The hours are what the first weeks' usual levels are
    read from, and the prices and line costs of each run are what the first months' fits are made on."""
    tables = {"parts": parts[["zone", "ts_utc", "energy", "losses", "congestion"]].round(4), "reserve": reserve.round(4).rename("reserve").rename_axis("ts_utc").reset_index(),
              "runs": runs[["run_utc", "energy", *daily.LOCATIONS["ercot"]]].round(2), "lines": lines[ercot_causes.LINE_COLUMNS].round(2)}
    for name, table in tables.items():
        path = live.history_path(name, "ercot", root)
        path.parent.mkdir(parents=True, exist_ok=True)
        table.reset_index(drop=True).to_parquet(path, compression="zstd", index=False)


def texas_tables(root=None, since: date | None = None) -> Tables:
    """What is stored for Texas from a day on: the saved runs, and what was stored for the time before the first of them.
    A limit's name and direction are worked out over both together, so it is one constraint in both."""
    begins = {"parts": "ts_utc", "reserve": "ts_utc", "runs": "run_utc", "lines": "run_utc"}
    held = {n: [_stamped(pd.read_parquet(p), stamp)] if (p := live.history_path(n, "ercot", root)).exists() else [] for n, stamp in begins.items()}
    saved = read_ercot(root, PACKED, since)
    if len(saved["runs"]):
        split, reserve = causes_data.ercot_run_hours(saved["runs"])
        held["parts"].append(split[["zone", "ts_utc", "energy", "losses", "congestion"]])
        held["reserve"].append(reserve.rename("reserve").rename_axis("ts_utc").reset_index())
        held["runs"].append(saved["runs"])
        held["lines"].append(saved["lines"])
    if not held["parts"]:
        raise daily.NotPosted("no part of a Texas price is stored")
    keys = {"parts": ["zone", "ts_utc"], "reserve": ["ts_utc"], "runs": ["run_utc"], "lines": ["run_utc", "name", "contingency"]}
    t = {n: pd.concat(rows, ignore_index=True).drop_duplicates(keys[n], keep="last") for n, rows in held.items()}
    if since is not None:
        t = {n: rows[rows[begins[n]] >= daily.day_start("ercot", since)] for n, rows in t.items()}
    prices = t["runs"].set_index("run_utc")[daily.LOCATIONS["ercot"]].sort_index()
    congestion, costs, _ = causes_data.pair_ercot(prices, causes_data.ercot_costs(t["lines"]), t["runs"][["run_utc", "energy"]])
    return Tables(t["parts"].reset_index(drop=True), costs, t["reserve"].reset_index(drop=True), congestion)


def read_ercot(root=None, tables=("runs", "lines", "hours"), since: date | None = None) -> dict[str, pd.DataFrame]:
    base, out = live._root(root), {}
    for table, stamp in (("runs", "run_utc"), ("lines", "run_utc"), ("hours", "ts_utc")):
        if table not in tables:
            continue
        paths = [p for p in sorted((base / table / "ercot").glob("*/*.csv*")) if since is None or date.fromisoformat(p.name[:10]) >= since]
        out[table] = pd.concat([_stamped(pd.read_csv(p, float_precision="round_trip", keep_default_na=table != "lines", na_values=[""]), stamp)
                                for p in paths], ignore_index=True) if paths else pd.DataFrame()
    return out
