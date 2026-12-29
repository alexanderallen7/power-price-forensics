"""Runs section 10 of docs/plan.md for one market.

`fit` picks the penalty on 2021 and stores every day's out-of-sample prediction from each kind of fit.
`explain` takes the 50 biggest events and says what kind each was, which lines carried its congestion,
what else the operator's files show, and what the market's monitor said about it.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import causes, causes_data, checks, clean, config, direct, markets, monitors, spikes, store, weights
from .ingest import ercot_years

MARKETS = ("nyiso", "spp", "caiso", "ercot")
TYPICAL = ("nyiso", "caiso", "ercot")       # markets with a second count at the typical location. SPP has two hubs
SECOND = ("nyiso", "caiso", "ercot")        # markets with line costs every few minutes, whose weights can also be read off the prices (ppf.direct)
# Parts of each market that can spike on their own, for showing where its operator measures congestion from. Texas's are
# the four areas its monitor writes about, as in monitors/README.md.
AREAS = {"nyiso": {"long_island": ("Long Island", ("LONGIL",)), "new_york_city": ("New York City", ("N.Y.C.",))},
         "spp": {"south": ("the South Hub", ("South Hub",)), "north": ("the North Hub", ("North Hub",))},
         "caiso": {"south": ("SP-15", ("SP-15",)), "north": ("NP-15", ("NP-15",)), "middle": ("ZP-26", ("ZP-26",))},
         "ercot": {"houston": ("Houston", ("HB_HOUSTON", "LZ_HOUSTON")), "west": ("the west and the Panhandle", ("HB_WEST", "LZ_WEST", "HB_PAN")),
                   "north": ("the north", ("HB_NORTH", "LZ_NORTH", "LZ_RAYBN")), "south": ("the south", ("HB_SOUTH", "LZ_SOUTH", "LZ_AEN", "LZ_CPS", "LZ_LCRA"))}}
PER_HOUR = {"nyiso": 12, "spp": 1, "caiso": 12, "ercot": 12}         # intervals in an hour of each market's line costs. Texas's runs vary, and count in fives of minutes
FITS = {"main": ("main", 45), "week": ("week", 45), "forward": ("forward", 45),
        "main30": ("main", 30), "main90": ("main", 90)}
# The days the daily page's rule is replayed on: this year, as far as each market's files went when they were read.
REPLAYED = {"nyiso": (date(2026, 1, 1), date(2026, 12, 27)), "spp": (date(2026, 1, 1), date(2026, 12, 22)),
            "caiso": (date(2026, 1, 1), date(2026, 12, 27)), "ercot": (date(2026, 1, 1), date(2026, 12, 21))}
SAVED = (date(2026, 12, 23), date(2026, 12, 26))        # days of Texas's saved dispatch runs that ERCOT's yearly files covered when they were read
DRIVERS = {"reserves_short": "reserves", "ramp_short": "reserves", "local_shortage": "reserves",
           "demand_over_forecast": "demand", "low_imports": "imports", "plant_outages": "plants",
           "low_wind": "renewables", "line_outages": "lines_out", "operator_action": "log",
           "thunderstorm_alert": "log"}
# California publishes the reserves it held and not, for these years, their price. Nothing it or ERCOT publishes shows short
# ramping or a shortage in one area.
INSTEAD = {"caiso": {"reserves_short": "held", "ramp_short": None, "local_shortage": None, "thunderstorm_alert": None},
           "ercot": {"ramp_short": None, "local_shortage": None, "thunderstorm_alert": None}}
# the entries of each market's log that answer a reason
LOGGED = {"nyiso": {"operator_action": {"demand response", "emergency purchase", "reserve pickup"}, "thunderstorm_alert": {"thunderstorm alert"}},
          "caiso": {"operator_action": {"Warning", "EEA 2", "EEA 3", "Stage 2 emergency"}},
          "ercot": {"operator_action": {"demand response"}}}


# ---------------------------------------------------------------------------------------------
# The fits
# ---------------------------------------------------------------------------------------------

def stack(panel: weights.Panel, predicted: list[np.ndarray]) -> pd.DataFrame:
    """Each day's predictions as one table by interval."""
    stamps = panel.days[0].stamps.append([d.stamps for d in panel.days[1:]])
    return pd.DataFrame(np.vstack(predicted), columns=panel.zones).assign(ts_utc=stamps)


def unstack(panel: weights.Panel, table: pd.DataFrame) -> list[np.ndarray]:
    """The table of `stack` back to one array per day. The intervals have to be the panel's own."""
    ends = np.cumsum([len(d.stamps) for d in panel.days])
    stamps = panel.days[0].stamps.append([d.stamps for d in panel.days[1:]])
    if len(table) != ends[-1] or not (pd.DatetimeIndex(table["ts_utc"]) == stamps).all():
        raise ValueError("the stored predictions were made from other data: run the fits again")
    return np.split(table[panel.zones].to_numpy(dtype=np.float64), ends[:-1])


def fit(market: str, log=print) -> None:
    panel = causes_data.panel(market)
    year = causes.PENALTY_YEAR
    penalty, table = weights.pick_penalty(panel, pd.Timestamp(year, 1, 1), pd.Timestamp(year, 12, 31))
    store.write_table(f"causes_{market}_penalty", table)
    log(f"{market}: penalty {penalty:g}\n{table.to_string(index=False)}")
    for name, (kind, window) in FITS.items():
        store.write_table(f"causes_{market}_fit_{name}", stack(panel, weights.predictions(panel, penalty, kind, window)))
        log(f"  {name}: {len(panel.days):,} days")


def penalty_of(market: str) -> float:
    table = store.read_table(f"causes_{market}_penalty")
    return float(table.loc[table["mae"].idxmin(), "penalty"])


def load_fits(market: str, names: tuple[str, ...] = tuple(FITS)) -> causes.Fits:
    panel = causes_data.panel(market)
    predicted = {n: unstack(panel, store.read_table(f"causes_{market}_fit_{n}")) for n in names}
    return causes.Fits(market, panel, penalty_of(market), predicted, PER_HOUR[market])


def scores(fits: causes.Fits) -> pd.DataFrame:
    return pd.concat([causes.location_scores(fits, name) for name in fits.predicted], ignore_index=True)


def audit(table: pd.DataFrame) -> tuple[int, int]:
    """(location-years in which the forward fit beats the main one, location-years)."""
    years = table[table["span"].str.fullmatch(r"\d{4}") & (table["zone"] != "all")]
    wide = years.pivot(index=["zone", "span"], columns="fit", values="r2")
    return int((wide["forward"] > wide["main"]).sum()), len(wide)


# ---------------------------------------------------------------------------------------------
# The events
# ---------------------------------------------------------------------------------------------

@dataclass
class Study:
    """One market's events with everything that is read off to explain them."""
    market: str
    events: causes.Events
    parts: pd.DataFrame
    splits: pd.DataFrame            # the split of every run of spike hours, by run number
    spike_days: set                 # local days with a spike anywhere in the market
    conditions: checks.Conditions
    five: pd.DataFrame | None       # 5-minute prices at every location, where the study has them
    ties: pd.DataFrame | None = None        # costs of the limits on schedules over California's ties

    @property
    def tz(self) -> str:
        return markets.MARKETS[self.market].tz


def early_spike_days(parts: pd.DataFrame, before: pd.Timestamp) -> set:
    """Days before the study's window on which rule H1 finds a spike. The first events look back at them."""
    rows = parts[parts["local_date"] < before]
    base = spikes.trailing_quantile(rows, value="price", name="baseline")
    rows = rows.merge(base, on=["zone", "local_date"], how="left")
    return set(rows.loc[rows["price"] >= spikes.threshold(rows["baseline"].to_numpy()), "local_date"])


def hourly(market: str) -> pd.DataFrame:
    """The market's hourly prices over the study's window, with rule H1 applied."""
    rows = store.read_table("main_hourly")
    return rows[rows["market"] == market].assign(zone=lambda d: d["zone"].astype(str)).reset_index(drop=True)


def put_right(hours: pd.DataFrame, moved: pd.DataFrame) -> pd.DataFrame:
    """The study's hourly table with the prices of `moved`, and rule H1 applied again from the first day one of them
    changes. This shows what a mistake in the stored prices does to the published numbers, and saves nothing."""
    from . import compare
    price = hours.merge(moved[["zone", "ts_utc", "price"]], on=["zone", "ts_utc"], how="left")["price"].to_numpy()
    rows = hours.assign(rt=np.where(np.isnan(price), hours["rt"], price))
    first = rows.loc[~np.isnan(price), "local_date"].min()
    late = rows.loc[rows["local_date"] >= first - pd.Timedelta(days=config.BASELINE_DAYS)]
    again = compare.flag(late.drop(columns=["baseline", "da_p90", "threshold", "rt_spike", "da_spike", "da_elevated"]))
    return pd.concat([rows[rows["local_date"] < first], again[again["local_date"] >= first]])[hours.columns.tolist()].reset_index(drop=True)


def in_window(ts: pd.Series, tz: str) -> np.ndarray:
    """Which moments fall on a day of the study's window."""
    days = clean.local_parts(ts, tz)["local_date"]
    return ((days >= causes.FIRST_DAY) & (days <= causes.LAST_DAY)).to_numpy()


def price_parts(market: str) -> pd.DataFrame:
    """The market's hourly price parts with each part's usual level."""
    return causes.usual_parts(store.read_table(f"causes_{market}_parts").assign(zone=lambda d: d["zone"].astype(str)), markets.MARKETS[market].tz)


def typical(market: str, hours: pd.DataFrame) -> pd.DataFrame | None:
    """The second count of Q13 for every event of a market that has one."""
    return causes.typical(hours, price_parts(market)) if market in TYPICAL else None


def load(market: str) -> Study:
    tz = markets.MARKETS[market].tz
    parts = price_parts(market)
    events = causes.find(market, hourly(market))
    days = clean.local_parts(events.hours["ts_utc"], tz)["local_date"]
    five = None
    if market == "nyiso":
        five = causes_data.with_start(causes_data.nyiso_prices())[["zone", "ts_utc", "lbmp", "began_utc"]]
    elif market == "caiso":
        five = store.read_table("causes_caiso_five").assign(zone=lambda d: d["zone"].astype(str), began_utc=lambda d: d["ts_utc"])
    return Study(market, events, parts, causes.split(events.hours, parts, "run").set_index("run"),
                 set(days) | early_spike_days(parts, causes.FIRST_DAY), causes_data.conditions(market), five,
                 store.read_table("causes_caiso_ties") if market == "caiso" else None)


def highest_five(study: Study, zone: str, hours: pd.DatetimeIndex) -> tuple[float, pd.Timestamp] | tuple[None, None]:
    """The highest 5-minute price at a location in the given hours, and the moment its interval began."""
    if study.five is None:
        return None, None
    rows = study.five[(study.five["zone"] == zone) & study.five["ts_utc"].dt.floor("h").isin(hours)]
    if rows.empty:
        return None, None
    top = rows.loc[rows["lbmp"].idxmax()]
    return float(top["lbmp"]), top["began_utc"]


def explain_hours(study: Study, fits: causes.Fits, rows: pd.DataFrame, split, resamples: int = weights.RESAMPLES) -> dict:
    """The answer for some spike hours at one location, and their split."""
    zone, hours = str(rows["zone"].iloc[0]), pd.DatetimeIndex(rows["ts_utc"])
    top = rows.loc[rows["rt"].idxmax()]
    five, five_at = highest_five(study, zone, hours)
    out = {"zone": zone, "hours": hours, "split": split, "peak": float(top["rt"]), "peak_utc": top["ts_utc"],
           "peak5": five, "peak5_utc": five_at, "main": None, "week": None, "verdict": "no line needed"}
    if split["kind"] in ("local", "both"):
        out["main"] = causes.explain_lines(fits, zone, hours, float(split["congestion"]), "main", resamples, top["ts_utc"])
        out["week"] = causes.explain_lines(fits, zone, hours, float(split["congestion"]), "week", resamples)
        out["verdict"] = causes.verdict(out["main"], out["week"])
    return out


def second_reading(study: Study, fits: causes.Fits, zone: str, hours: pd.DatetimeIndex) -> dict | None:
    """The second way to read the lines' weights, where the market's costs are fine enough for it. Added after the results."""
    return direct.read(fits, zone, hours) if study.market in SECOND else None


def has_ties(market: str) -> bool:
    """Whether the market's line reports also hold limits on schedules over a tie, which get no weight."""
    return market == "caiso"


def at_the_ties(ties: pd.DataFrame | None, hours: pd.DatetimeIndex) -> list[str]:
    """Limits on schedules over a tie that had a cost in these hours, the costliest first. California's tariff puts that
    cost in the price at the tie, so none of it is in a hub's price."""
    if ties is None:
        return []
    inside = ties[ties["ts_utc"].dt.floor("h").isin(hours)]
    return inside["cost"].abs().groupby(inside["line"]).sum().sort_values(ascending=False, kind="stable").index.tolist()


def listed(study: Study, fits: causes.Fits, resamples: int = weights.RESAMPLES,
           log=print) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """The 50 biggest events: one table of events, one of lines, one of checks and one of the second readings."""
    mine = study.events.hours[study.events.hours["headline"]]
    heads, splits = dict(tuple(mine.groupby("event"))), causes.kinds(study.events, study.parts).set_index("event")
    highest = mine[mine["ts_utc"] == mine["event"].map(study.events.table.set_index("event")["peak_utc"])]
    peaks = causes.split(highest, study.parts).set_index("event")          # the same split in the hour of the highest price alone
    table, lines, seen, second = [], [], [], []
    for e in study.events.table.head(causes.LIST_SIZE).itertuples():
        a = explain_hours(study, fits, heads[e.event], splits.loc[e.event], resamples)
        s, main, week = a["split"], a["main"], a["week"]
        row = {**{k: getattr(e, k) for k in ("event", "market", "rank", "zone", "size", "hours", "start_utc", "end_utc",
                                             "peak", "peak_utc", "usual", "locations")},
               "peak5": a["peak5"], "peak5_utc": a["peak5_utc"], "kind": s["kind"], "kind_thirds": s["kind_thirds"],
               "q2_class": s["q2_class"], "local_share": s["local_share"], "shared_above": s["shared_above"],
               "congestion_above": s["congestion_above"], "congestion": s["congestion"], "verdict": a["verdict"],
               "peak_share": peaks.loc[e.event, "local_share"], "peak_kind": peaks.loc[e.event, "kind"], "peak_congestion": peaks.loc[e.event, "congestion"],
               "peak_paired": np.nan if main is None else main["peak_actual"], "window_days": np.nan if main is None else main["days"],
               "others_alone": causes.without(fits, a["zone"], a["hours"], main["entries"][0]["lines"]) if a["verdict"] in causes.NAMED else np.nan,
               "worked": worked(study.market, e.peak_utc)}
        if study.ties is not None:
            row["ties"] = at_the_ties(study.ties, a["hours"])
        for name, got in (("", main), ("week_", week)):
            for k in ("r2", "predicted", "actual_paired", "unexplained", "share_paired"):
                row[name + k] = np.nan if got is None else got[k]
            row[name + "fails"] = "" if got is None else ";".join(k for k, ok in got["checks"].items() if not ok)
        table.append(row)
        for n, line in enumerate(main["entries"] if main else [], start=1):
            lines.append({"event": e.event, "order": n, "lines": line["lines"], "contingencies": line["contingencies"],
                          **{k: line[k] for k in ("dollars", "low", "high", "clear", "days", "lead", "peak", "peak_low", "peak_high")}, "rare": False})
        for n, (name, contingency, cost) in enumerate(main["rare"] if main else [], start=1):
            lines.append({"event": e.event, "order": n, "lines": [name], "contingencies": [contingency],
                          "dollars": np.nan, "low": np.nan, "high": np.nan, "clear": False, "rare": True, "cost": cost})
        seen += checked(study.conditions, e.event, a["peak_utc"], a["peak5_utc"], e.zone)
        again = second_reading(study, fits, a["zone"], a["hours"]) if main else None
        if again:
            second.append({"event": e.event, **{k: [x[k] for x in again["lines"]] for k in ("dollars", "read")}, "lines": [x["line"] for x in again["lines"]],
                           **{k: again[k] for k in ("settled", "charge", "held", "r2", "n", "unknown")}, "fails": ";".join(again["fails"])})
        log(f"  {e.rank:2d} {e.event} {e.zone:7s} ${e.size:9,.0f} {s['kind']:11s} {a['verdict']}{', settled by the second reading' if again and again['settled'] else ''}")
    return pd.DataFrame(table), pd.DataFrame(lines), pd.DataFrame(seen), pd.DataFrame(second)


def worked(market: str, ts: pd.Timestamp) -> bool:
    day = ts.tz_convert(markets.MARKETS[market].tz).tz_localize(None).normalize()
    return causes.worked(market, day, day)


def checked(conditions: checks.Conditions, event: str, peak: pd.Timestamp, peak5: pd.Timestamp | None, zone: str | None = None) -> list[dict]:
    """Each check of Q15 for one event, with the figures or entries behind it."""
    out = []
    for key in checks.PUBLISHED[conditions.market]:
        check, detail = checks.CHECKS[key], []
        value = line = np.nan
        if check.column is not None:
            value, line = conditions.level(check, peak)
        elif key == "log":
            detail = [f"{r.ts_utc:%Y-%m-%dT%H:%M:%SZ} {r.kind}" for r in conditions.logged(peak, zone).itertuples()]
        else:
            detail = [f"{r.out_utc:%Y-%m-%dT%H:%M:%SZ} {r.equipment}" for r in conditions.went_out(peak5 if peak5 is not None else peak).itertuples()]
            value, line = conditions.outage_hours(peak), checks.RARE
        out.append({"event": event, "check": key, "seen": conditions.seen(key, peak, peak5, zone), "value": value, "line": line, "detail": detail})
    return out


# ---------------------------------------------------------------------------------------------
# The monitors
# ---------------------------------------------------------------------------------------------

def zone_codes(market: str, names) -> list[str]:
    """The store's locations for the key's letters or hub names."""
    if market == "nyiso":
        code = {config.zone_letter(z): z for z in config.NYISO_ZONE_ORDER}
        return [code[n] for n in names]
    return [monitors.LOCATIONS[market][n] for n in names]


def match(study: Study, entry) -> dict | None:
    """The largest event with a spike hour in the monitor's area on its dates, and that event's largest
    run of spike hours there. None when no price in the area spiked on those dates."""
    hours = study.events.hours
    days = clean.local_parts(hours["ts_utc"], study.tz)["local_date"].to_numpy()
    at = hours["zone"].isin(zone_codes(study.market, entry.zones)).to_numpy() & (days >= entry.first_day) & (days <= entry.last_day)
    touched = hours[at]
    if touched.empty:
        return None
    sizes = study.events.table.set_index("event")
    event = sizes.loc[touched["event"].unique(), "size"].idxmax()
    runs = touched.loc[touched["event"] == event, "run"].unique()
    run = hours[hours["run"].isin(runs)].groupby("run")["above"].sum().idxmax()
    return {"event": event, "rank": int(sizes.loc[event, "rank"]), "run": int(run), "zone": hours.loc[hours["run"] == run, "zone"].iloc[0]}


def _path_names(market: str, line: dict) -> list[str]:
    """What a line is called in the monitors' list of paths."""
    if market == "spp":
        return [c.split(":", 1)[0] for c in line["contingencies"]]
    if market == "ercot":                       # ERCOT's name for the limit, without the ends the study puts after it
        return [name.split(" ", 1)[0] for name in line["lines"]]
    return [name.rsplit(" | ", 1)[0] for name in line["lines"]]


def named_lines(market: str, answer: dict | None) -> list[list[str]]:
    """Each line the page may name, largest first. None when the answer did not clear the bar."""
    if answer is None or not answer["passes"]:
        return []
    return [_path_names(market, e) for e in answer["entries"] if e["clear"]]


def largest_line(market: str, answer: dict | None) -> list[str]:
    """The line with the most dollars, whether or not the bar lets the page name it."""
    return _path_names(market, answer["entries"][0]) if answer and answer["entries"] else []


def driver_seen(study: Study, reason: str, a: dict) -> bool | None:
    check = {**DRIVERS, **INSTEAD.get(study.market, {})}.get(reason)
    if check is None or check not in checks.PUBLISHED[study.market]:
        return None
    if check == "log":
        return bool(study.conditions.logged(a["peak_utc"], a.get("zone"))["kind"].isin(LOGGED[study.market][reason]).any())
    return study.conditions.seen(check, a["peak_utc"], a["peak5_utc"])


def against_monitor(study: Study, fits: causes.Fits, resamples: int = weights.RESAMPLES) -> pd.DataFrame:
    """Every entry of the key next to this study's answer for the same place and dates."""
    paths, rows = monitors.paths(study.market), []
    for entry in monitors.key(study.market).itertuples():
        found = match(study, entry)
        row = {"entry": entry.entry, "use": entry.use, "first_day": entry.first_day, "last_day": entry.last_day,
               "their_kind": entry.kind, "pages": list(entry.pages), "event": found and found["event"], "rank": found and found["rank"],
               "zone": found and found["zone"], "our_kind": None, "verdict": None, "named": [], "path": list(entry.at_limit),
               "on_path": None, "top_on_path": None, "largest": [], "largest_on_path": None, "drivers": [], "seen": [], "not_seen": []}
        if found is not None:
            hours = study.events.hours
            a = explain_hours(study, fits, hours[hours["run"] == found["run"]], study.splits.loc[found["run"]], resamples)
            row |= {"our_kind": a["split"]["kind"], "verdict": a["verdict"]}
            theirs = {line for path in entry.at_limit for line in paths.get(path, [])}
            ours = named_lines(study.market, a["main"])
            row["named"] = [name for names in ours for name in names]
            row["largest"] = largest_line(study.market, a["main"])
            if theirs:
                row["largest_on_path"] = bool(set(row["largest"]) & theirs) if row["largest"] else None
                row["on_path"] = any(set(names) & theirs for names in ours) if ours else None
                row["top_on_path"] = bool(set(ours[0]) & theirs) if ours else None
            for reason in entry.reasons:
                seen = driver_seen(study, reason, a)
                if seen is not None:
                    row["drivers"].append(reason)
                    row["seen" if seen else "not_seen"].append(reason)
        rows.append(row)
    return pd.DataFrame(rows)


def tally(table: pd.DataFrame) -> dict:
    """The scores of Q16 from the comparison table, for the entries that are scored and have a spike."""
    scored = table[table["use"] == "scored"]
    met = scored[scored["event"].notna()]
    theirs, ours = met["their_kind"], met["our_kind"]
    opposite = ((theirs == "market-wide") & (ours == "local")) | ((theirs == "local") & (ours == "market-wide"))
    pathed = met[met["path"].map(len) > 0]
    named = [r for v in met["drivers"] for r in v]
    seen = [r for v in met["seen"] for r in v]
    return {"entries": len(table), "scored": len(scored), "with_spike": len(met), "agree": int((theirs == ours).sum()),
            "common": int(theirs.value_counts().max()) if len(met) else 0,
            "common_kind": theirs.value_counts().index[0] if len(met) else "", "opposite": int(opposite.sum()),
            "paths": len(pathed), "answered": int(pathed["on_path"].notna().sum()), "on_path": int((pathed["on_path"] == True).sum()),  # noqa: E712
            "top_on_path": int((pathed["top_on_path"] == True).sum()), "largest_on_path": int((pathed["largest_on_path"] == True).sum()),  # noqa: E712
            "drivers": len(named), "drivers_seen": len(seen),
            "by_driver": {r: (seen.count(r), named.count(r)) for r in sorted(set(named))}}


def whole_market(market: str) -> set[str]:
    """The entries of the key that are about every location of the market."""
    return {e.entry for e in monitors.key(market).itertuples() if len(e.zones) == len(markets.MARKETS[market].locations)}


def typical_kind(table: pd.DataFrame, typical: pd.DataFrame, whole: set[str]) -> pd.Series:
    """This study's kind for the second comparison. An entry about the whole market gets the kind of its event at
    the typical location. Every other entry keeps the kind at its own place."""
    return table["our_kind"].where(~table["entry"].isin(whole), table["event"].map(typical.set_index("event")["kind"]))


def tally_typical(table: pd.DataFrame, typical: pd.DataFrame, whole: set[str]) -> dict:
    """How often the kinds agree when an entry about the whole market is read at the typical location. Added after
    the first comparison's result, and it changes no score of `tally`."""
    met = table[(table["use"] == "scored") & table["event"].notna()]
    about = met["entry"].isin(whole)
    first, second = met["our_kind"] == met["their_kind"], typical_kind(met, typical, whole) == met["their_kind"]
    return {"whole": int(about.sum()), "whole_agree": int(first[about].sum()), "whole_typical": int(second[about].sum()),
            "rest": int((~about).sum()), "rest_agree": int(first[~about].sum()), "typical_agree": int(second.sum())}


def by_area(table: pd.DataFrame, reasons: dict[str, tuple[str, ...]], whole: set[str]) -> int:
    """How often the kinds agree when a step the operator took in part of the market counts as that area's own cause.
    The key counts every such step as a cause for the whole market, and its scores stay as they are."""
    met = table[(table["use"] == "scored") & table["event"].notna()]
    theirs = [monitors.kind_of(r if e in whole else tuple("local_shortage" if x == "operator_action" else x for x in r))
              for e, r in zip(met["entry"], met["entry"].map(reasons))]
    return int((met["our_kind"] == theirs).sum())


def explain(market: str, resamples: int = weights.RESAMPLES, log=print) -> None:
    """Everything the pages say about a market's events, saved as tables."""
    fits = fitted(market, log)
    study = load(market)
    log(f"{market}: {len(study.events.table):,} events")
    events, lines, seen, second = listed(study, fits, resamples, log)
    everything = study.events.table.merge(causes.kinds(study.events, study.parts), on="event")
    rates = checks.base_rate(study.conditions, events[["peak_utc", "peak5_utc", "zone"]], study.spike_days)
    made = {"events": events, "lines": lines, "checks": seen, "all": everything, "rates": rates, "monitor": against_monitor(study, fits, resamples)}
    made |= {"second": second} if market in SECOND else {}
    for name, t in made.items():
        store.write_table(f"causes_{market}_{name}", t)
    daily(fits, resamples, log)
    if market == "ercot":
        store.write_table("causes_ercot_saved", saved_runs(*saved_inputs()))


def fitted(market: str, log=print) -> causes.Fits:
    """The stored fits of a market, with how good they are saved as tables."""
    fits = load_fits(market)
    table = scores(fits)
    overall = table[(table["fit"] == "main") & (table["span"] == "2022 on") & (table["zone"] == "all")].iloc[0]
    fits.names_lines = bool(overall["r2"] >= causes.MIN_R2)
    ahead, total = audit(table)
    log(f"{market}: R2 {overall['r2']:.3f}, share accounted for {overall['share']:.3f}; the forward fit beats the main fit in {ahead} of {total} location-years")
    store.write_table(f"causes_{market}_scores", table)
    store.write_table(f"causes_{market}_shortcut", causes.shortcut(fits))
    return fits


def stored_prediction(fits: causes.Fits, days: pd.DataFrame) -> pd.Series:
    """The study's own forward prediction of each day's highest hour, in dollars over the hour. Empty where no
    interval of the hour could be paired."""
    def of(zone: str, ts: pd.Timestamp) -> float:
        at = fits.panel.where.get(ts.tz_convert(markets.MARKETS[fits.market].tz).tz_localize(None).normalize())
        held = np.zeros(1) if at is None else weights.counted(fits.panel.days[at], pd.DatetimeIndex([ts]), fits.per_hour)
        return float(fits.predicted["forward"][at][:, fits.panel.zones.index(zone)] @ held) / fits.per_hour if held.any() else np.nan
    return pd.Series([of(r.zone, r.ts_utc) for r in days.itertuples()], index=days.index, dtype=float)


def saved_inputs() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """For the days of SAVED: price parts from the dispatch runs the daily job saves, the settled prices it stores, and
    the shared price of each quarter hour from ERCOT's yearly files."""
    from . import causes_live, live
    from .ingest import daily as operator
    first, last = (operator.day_start("ercot", d) for d in (SAVED[0], SAVED[1] + timedelta(days=1)))
    inside = lambda t: t[(t["ts_utc"] >= first) & (t["ts_utc"] < last)]        # noqa: E731
    runs = causes_live.read_ercot(None, ("runs",))["runs"]
    return (inside(causes_data.ercot_run_hours(runs)[0]), inside(live.read("prices", "ercot")),
            inside(causes_data.ercot_shared(store.read("ercot", "system"), store.read("ercot", "adders"))))


def runs_and_settled(congestion: pd.DataFrame, parts: pd.DataFrame) -> pd.DataFrame:
    """The local part of each location-hour in Texas from the dispatch runs its lines are fit on (`runs`), next to the one from
    the settled price, which is what an event is made of. An hour needs all four of its quarters."""
    quarters = ercot_years.quarter_hours(congestion.drop(columns="until_utc").rename(columns={"ts_utc": "run_utc"}))
    by_hour = quarters.drop(columns="ts_utc").groupby(quarters["ts_utc"].dt.floor("h"))
    whole = by_hour.mean()[by_hour.size() == 4].reset_index().melt("ts_utc", var_name="zone", value_name="runs")
    return whole.merge(parts[["zone", "ts_utc", "congestion"]], on=["zone", "ts_utc"])


def saved_runs(parts: pd.DataFrame, prices: pd.DataFrame, shared: pd.DataFrame) -> pd.DataFrame:
    """The local part of each location-hour as the daily page works it out, from the saved dispatch runs, next to the same
    thing from the settled price and the yearly files (`settled`). An hour needs all four of its quarters."""
    by_hour = shared.groupby(shared["ts_utc"].dt.floor("h"))["shared"].agg(["mean", "size"])
    whole = by_hour.loc[by_hour["size"] == 4, "mean"]
    both = parts[["zone", "ts_utc", "congestion"]].merge(prices[["zone", "ts_utc", "rt"]], on=["zone", "ts_utc"])
    both["settled"] = both["rt"] - both["ts_utc"].map(whole)
    return both.dropna(subset=["congestion", "settled"]).reset_index(drop=True)


def daily(fits: causes.Fits, resamples: int = weights.RESAMPLES, log=print) -> None:
    """The daily page's rule on every spike day of this year. It scores nothing and sets nothing: it shows a
    reader how often the page finds an answer, and that the daily code and the study's agree."""
    from . import causes_live
    market = fits.market
    table = causes_live.replay(market, *REPLAYED[market], fits.penalty, resamples=resamples)
    table["study"] = stored_prediction(fits, table)
    log(f"{market}: {len(table)} spike days this year, {int((table['kind'] == 'market-wide').sum())} market-wide, {int(table['named'].sum())} with a line named")
    store.write_table(f"causes_{market}_daily", table)
