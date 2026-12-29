"""The two worked examples of docs/plan.md, section 10, five minutes at a time.

Long Island on June 24, 2025 is a spike that was partly a line at its limit. SPP on December 13, 2026
is one that no line explains. Both had been looked at before the rules were fixed, so neither counts in
any score. Each gets a page like the storms of Q7.

`run` registers the numbers those pages print and returns what their charts draw.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import (cases, causes, causes_data, causes_report, causes_study, checks, clean, config, line_names, markets, spikes, store,
               weights)
from .ingest import nyiso_causes, spp_causes
from .results import Results, fmt_int, fmt_num, fmt_pct, fmt_usd

SRC = "ppf.causes_cases.run"
FIVE = pd.Timedelta(minutes=5)
HOUR = pd.Timedelta(hours=1)
NY_DAY, NY_ZONE = pd.Timestamp("2025-06-24"), "LONGIL"
NY_FROM = 12                        # the page's charts start at this hour and run to midnight
NY_LINES = 3                        # lines drawn on their own in the chart of the evening
# Sprain Brook to East Garden City, under both names of its far end, with the short section at that end
OTHER_CABLE = r"SPRNBRK.*(?:EGRDNCTR|UNIONHBS)|_345_Y49"
SPP_DAY = pd.Timestamp("2026-12-13")
SPP_HOURS = (17, 22)                # the evening its page covers
COSTLY = 1000.0                     # a line this costly is counted on SPP's page
REGULATION_CAP = 600.0
GRID_FUELS = {"wind": "Wind", "gas": "Natural Gas", "coal": "Coal", "hydro": "Hydro"}


def clock(ts: pd.Timestamp, tz: str) -> str:
    """The time alone: "5:41 p.m."."""
    return cases.when(ts, tz).split(" at ")[1]


def local(day: pd.Timestamp, hour: float, tz: str) -> pd.Timestamp:
    return (day + pd.Timedelta(hours=hour)).tz_localize(tz).tz_convert("UTC")


def on_grid(values: pd.Series, grid: pd.DatetimeIndex, decimals: int = 2) -> list:
    """A series on the chart's five-minute steps. A step without a value is null."""
    return [None if pd.isna(v) else round(float(v), decimals) for v in values.reindex(grid)]


def covering(values: pd.Series, at: pd.Timestamp) -> float:
    """The value in force at a moment, from a series stamped when each interval ends."""
    return float(values.iloc[values.index.searchsorted(at, side="right")])


# ---------------------------------------------------------------------------------------------
# One interval, line by line
# ---------------------------------------------------------------------------------------------

def interval_lines(market: str, panel: weights.Panel, penalty: float, zone: str, at: pd.Timestamp,
                   resamples: int = weights.RESAMPLES) -> tuple[pd.DataFrame, dict]:
    """The lines at their limit in one interval, with what each limit cost and what it added to one
    location's price. The weights are the main fit's, with the interval's own day hidden."""
    day = at.tz_convert(markets.MARKETS[market].tz).tz_localize(None).normalize()
    d, z = panel.days[panel.where[day]], panel.zones.index(zone)
    i = d.stamps.get_loc(at)
    fitted = weights.fit(panel, weights.days_used(panel, day, "main"), penalty)
    active = np.flatnonzero(d.X[i] != 0)
    known = active[fitted.knows(d)[active]]
    w, draws = fitted.on(d)[:, z], np.zeros((resamples, len(d.cols)))
    if len(known):
        draws[:, known] = weights.resampled(panel, fitted, z, penalty, resamples, only=np.searchsorted(fitted.cols, d.cols[known]))
    rows: dict[str, dict] = {}
    for j in active:
        line = causes.split_name(panel.names[d.cols[j]])[0]
        row = rows.setdefault(line, {"line": line, "cost": 0.0, "dollars": 0.0, "draws": np.zeros(resamples), "known": True})
        cost = float(d.X[i, j])
        row["cost"] = cost if abs(cost) > abs(row["cost"]) else row["cost"]
        row["dollars"] += cost * float(w[j])
        row["draws"] = row["draws"] + cost * draws[:, j]
        row["known"] &= bool(j in known)
    out = []
    for row in rows.values():
        low, high = np.quantile(row.pop("draws"), causes.RANGE)
        out.append({**row, "low": float(low), "high": float(high)})
    table = pd.DataFrame(out).sort_values("dollars", key=lambda s: -s.abs(), kind="stable").reset_index(drop=True)
    actual = float(d.Y[i, z])
    return table, {"actual": actual, "predicted": float(d.X[i] @ w), "lines": len(table)}


# ---------------------------------------------------------------------------------------------
# Long Island, June 24, 2025
# ---------------------------------------------------------------------------------------------

def ny_timeline(day: pd.Timestamp, record: pd.Timestamp) -> dict[str, pd.Timestamp]:
    """When the day's turns came, read from the operator's two logs and its outage file."""
    start, end = local(day, 0, config.NYISO_TZ), local(day, 24, config.NYISO_TZ)
    log = pd.concat([store.read("nyiso", t) for t in ("events_log", "messages")]).sort_values("ts_utc", kind="stable")
    log = log[(log["ts_utc"] >= start) & (log["ts_utc"] < end)]

    def first(pattern: str) -> pd.Timestamp:
        return log.loc[log["message"].str.contains(pattern, regex=True), "ts_utc"].iloc[0]

    out = store.read("nyiso", "line_outages")
    out = out[(out["out_utc"] > record - checks.BEFORE) & (out["out_utc"] <= record) & (out["kv"] >= checks.MIN_KV)]
    return {"called": first(r"SCR resources have been activated"), "out": out["out_utc"].min(),
            "pickup": first("NYISO has initiated reserve pick-up"), "purchase": first("^NYISO Emergency transaction added"),
            "record": record, "pickup_end": first("NYISO has terminated reserve pick-up"),
            "emergency": first("now operating in major emergency state"), "alert": first("now operating in alert state"),
            "normal": first("now operating in normal state")}


def other_cable(day: pd.Timestamp) -> dict[str, int]:
    """Rows of NYISO's files for one day that have the second cable from Westchester at its limit, and that list it
    as out of service. Read from the files as they came, because the store keeps only when each outage began."""
    found = {}
    for name, dataset, column in (("full", "lines", "Limiting Facility"), ("out", "line_outages", "Equipment Name")):
        month = (config.RAW / nyiso_causes.raw_path(dataset, day.year, day.month)).read_bytes()
        text = dict(nyiso_causes.days_in_zip(month))[day.date()]
        found[name] = int(nyiso_causes.frame(text)[column].astype(str).str.contains(OTHER_CABLE, regex=True).sum())
    return found


def long_island(res: Results, resamples: int = weights.RESAMPLES) -> dict:
    """The highest 5-minute price in New York's data, and the ten hours around it."""
    tz, prefix = config.NYISO_TZ, "causes.nyiso.case."

    def add(name: str, value, text: str, note: str) -> None:
        res.add(prefix + name, value, text, SRC, note)

    every = causes_data.nyiso_prices()
    prices = causes_data.with_start(every)
    window = causes_study.in_window(prices["ts_utc"], tz)
    top = prices.loc[prices.loc[window, "lbmp"].idxmax()]
    record, began = top["ts_utc"], top["began_utc"]         # its place on the five-minute grid, and the moment it took effect
    if top["zone"] != NY_ZONE or record.tz_convert(tz).tz_localize(None).normalize() != NY_DAY:
        raise ValueError(f"the highest price is at {top['zone']} on {record}, not the one the page is about")
    start, end = local(NY_DAY, NY_FROM, tz), local(NY_DAY, 24, tz)
    grid = pd.date_range(start, end - FIVE, freq=FIVE)
    day = prices[prices["ts_utc"].isin(grid)]
    wide = {c: day.pivot(index="ts_utc", columns="zone", values=c) for c in ("lbmp", "losses", "congestion")}
    mine = {c: w[NY_ZONE] for c, w in wide.items()}
    energy = mine["lbmp"] - mine["losses"] - mine["congestion"]
    last = record
    while mine["lbmp"].get(last + FIVE) == top["lbmp"]:
        last += FIVE

    add("record.price", float(top["lbmp"]), fmt_usd(top["lbmp"]), "Long Island's price in the record interval, dollars per megawatt-hour")
    add("record.at", str(began), clock(began, tz), "when the record price began, Eastern time")
    add("record.until", str(last + FIVE), clock(last + FIVE, tz), "when it ended")
    for name, value in (("energy", energy[record]), ("losses", mine["losses"][record]), ("congestion", mine["congestion"][record])):
        add(f"record.{name}", float(value), fmt_usd(value), f"the {name} part of that price")
    shared = float(energy[record] + mine["losses"][record])
    add("record.shared", shared, fmt_usd(shared), "energy and losses together")
    others = wide["lbmp"].loc[record].drop(NY_ZONE)
    label = {x.key: x.label for x in markets.MARKETS["nyiso"].locations}
    add("record.lowest", float(others.min()), fmt_usd(others.min()), "lowest price of any zone in that interval")
    add("record.lowest_zone", label[others.idxmin()], label[others.idxmin()], "the zone it was in")
    add("record.next", float(others.max()), fmt_usd(others.max()), "highest price of any other zone in that interval")
    add("record.next_zone", label[others.idxmax()], label[others.idxmax()], "the zone it was in")

    costs = store.read("nyiso", "lines", "cost")["cost"].abs()
    add("ceiling", float(costs.max()), fmt_usd(costs.max(), 0), "highest cost of any line in New York's files since October 2020")
    add("ceiling_rows", len(costs), fmt_int(len(costs)), "line costs those files hold")

    panel, penalty = causes_data.panel("nyiso"), causes_study.penalty_of("nyiso")
    lines, total = interval_lines("nyiso", panel, penalty, NY_ZONE, record, resamples)
    add("record.predicted", total["predicted"], fmt_usd(total["predicted"]), "what the line costs add up to, with June 24 hidden from the fit")
    add("record.unexplained", total["actual"] - total["predicted"], fmt_usd(total["actual"] - total["predicted"]), "the congestion part less that sum")
    add("record.lines", total["lines"], fmt_int(total["lines"]), "lines at their limit in that interval")
    tied = int((lines["cost"].abs() == costs.max()).sum())
    add("record.tied", tied, fmt_int(tied), "of those, lines at the ceiling")
    rows = []
    for r in lines.itertuples():
        name = line_names.bare(r.line)
        key, words = causes_report.slug(name), line_names.label("nyiso", name)
        add(f"record.line.{key}.cost", r.cost, fmt_usd(abs(r.cost), 0), f"{words}: what its limit cost in that interval, without the sign")
        add(f"record.line.{key}.dollars", r.dollars, fmt_usd(r.dollars, 0), f"{words}: dollars of Long Island's price")
        add(f"record.line.{key}.range", [r.low, r.high], f"{fmt_usd(r.low, 0)} to {fmt_usd(r.high, 0)}", "middle 95% over resampled days")
        rows.append({"key": key, "label": words, "plain": line_names.plain("nyiso", name, after=True), "cost": abs(round(r.cost, 2)),
                     "dollars": round(r.dollars, 2), "low": round(r.low, 2), "high": round(r.high, 2)})
    cable = lines.iloc[0]
    add("record.cable_share", cable["dollars"] / total["actual"], fmt_pct(cable["dollars"] / total["actual"], 0), "the Dunwoodie cable's dollars over the congestion part")
    other = other_cable(NY_DAY)
    add("other_cable.full", other["full"], fmt_int(other["full"]), "rows of that day's line cost file with the other cable from Westchester, Sprain Brook to East Garden City, at its limit")
    add("other_cable.out", other["out"], fmt_int(other["out"]), "rows of that day's outage file that list it as out of service")

    # the hour's day-ahead price, and the reserve price before and in the record interval
    hourly = causes_study.hourly("nyiso")
    hourly = hourly[(hourly["zone"] == NY_ZONE) & hourly["ts_utc"].isin(pd.date_range(start, end - HOUR, freq="h"))].set_index("ts_utc")
    hour = record.floor("h")
    add("dayahead", float(hourly.loc[hour, "da"]), fmt_usd(hourly.loc[hour, "da"]), "day-ahead price for the hour that holds the record")
    add("realtime", float(hourly.loc[hour, "rt"]), fmt_usd(hourly.loc[hour, "rt"]), "real-time price of that hour")
    add("dayahead_high", float(hourly["da"].max()), fmt_usd(hourly["da"].max()), "highest day-ahead price of the afternoon and evening")
    reserve = store.read("nyiso", "reserve_prices").set_index("run_utc")["price"].sort_index()
    add("reserve.during", covering(reserve, began), fmt_usd(covering(reserve, began)), "highest reserve price in the state as the record began")
    # the largest rise in the reserve price in the hour before, which took effect where the row before it ends
    near = reserve[(reserve.index > began - HOUR) & (reserve.index <= began)]
    jump = near.index[near.index.get_loc(near.diff().idxmax()) - 1]
    here = every[(every["zone"].astype(str) == NY_ZONE) & every["ts_utc"].between(start, end)]
    here = here.assign(end=here["ts_utc"] + pd.to_timedelta(here["interval_min"], unit="min")).set_index("end")["lbmp"].sort_index()
    add("jump.at", str(jump), clock(jump, tz), "when the highest reserve price in the state rose the most in the hour before the record")
    add("jump.reserve_before", near[jump], fmt_usd(near[jump]), "highest reserve price just before that")
    add("jump.reserve", covering(reserve, jump), fmt_usd(covering(reserve, jump)), "highest reserve price from that moment")
    add("jump.price", covering(here, jump), fmt_usd(covering(here, jump)), "Long Island's price from that moment")

    when = ny_timeline(NY_DAY, began)
    for name, ts in when.items():
        add(f"log.{name}", str(ts), clock(ts, tz), f"New York's own files: {name.replace('_', ' ')}, Eastern time")
    for name, moment, words in (("gap", began, "the start of the record price"), ("jump_gap", jump, "the jump in reserve prices before it")):
        minutes = (moment - when["out"]) / pd.Timedelta(minutes=1)
        add(f"log.{name}", minutes, fmt_int(minutes), f"minutes from the two circuits going out to {words}")
    same = causes_data.conditions("nyiso").outage_hours(record, kv=checks.MIN_KV)
    add("out_share_same", same, fmt_pct(same), "share of the previous 30 days' hours in which a circuit of 138 kV, the voltage of those two, went out")
    message = store.read("nyiso", "messages")
    bought = message[(message["ts_utc"] >= start) & (message["ts_utc"] < end) & message["message"].str.contains("^NYISO Emergency transaction added", regex=True)]
    first = int(bought["message"].iloc[0].split(" added ")[1].split()[0])
    add("log.purchases", len(bought), fmt_int(len(bought)), "emergency purchases logged that afternoon and evening")
    add("log.purchase_mw", first, fmt_int(first), "megawatts of the first one")

    # every interval of the afternoon and evening
    d = panel.days[panel.where[NY_DAY]]
    fitted = weights.fit(panel, weights.days_used(panel, NY_DAY, "main"), penalty)
    by_line = pd.DataFrame(d.X * fitted.on(d)[:, panel.zones.index(NY_ZONE)], index=d.stamps,
                           columns=[line_names.bare(causes.split_name(panel.names[c])[0]) for c in d.cols])
    by_line = by_line.T.groupby(level=0).sum().T
    spike = by_line[by_line.index.floor("h").isin(hourly.index[hourly["rt_spike"]])]
    named = list(spike.sum().sort_values(ascending=False).index[:NY_LINES])
    payload = {
        "case": "longisland", "clock": "Eastern", "minutes": 5, "start": f"{NY_DAY + NY_FROM * HOUR:%Y-%m-%dT%H:%M}", "steps": len(grid),
        "peak": int((last - start) / FIVE), "threshold": float(spikes.threshold(np.array([hourly.loc[hour, "baseline"]]))[0]),
        "zones": [{"id": config.zone_letter(z), "label": label[z], "price": on_grid(wide["lbmp"][z], grid)} for z in config.NYISO_ZONE_ORDER],
        "at": config.zone_letter(NY_ZONE), "shared": on_grid(energy + mine["losses"], grid), "congestion": on_grid(mine["congestion"], grid),
        "lines": [{"label": line_names.plain("nyiso", n, after=True), "name": line_names.label("nyiso", n), "values": on_grid(by_line[n], grid)} for n in named]
                 + [{"label": "all other lines", "name": "", "values": on_grid(by_line.drop(columns=named).sum(axis=1), grid)}],
        "reserve": on_grid(reserve, grid + FIVE),
        "dayahead": [round(float(hourly["da"].get(t.floor("h"))), 2) for t in grid],
        "log": [{"key": k, "step": round((ts - start) / FIVE, 3)} for k, ts in when.items() if ts >= start],
        "record": {"at": clock(began, tz), "actual": round(total["actual"], 2), "predicted": round(total["predicted"], 2), "rows": rows}}
    return payload


# ---------------------------------------------------------------------------------------------
# SPP, December 13, 2026
# ---------------------------------------------------------------------------------------------

def spp_files(day: pd.Timestamp) -> dict[str, pd.DataFrame]:
    """The day's five-minute files, each on the start of the interval."""
    raw = config.RAW
    prices = spp_causes.parse_parts_day((raw / f"live/spp/rt/{day:%Y}/RTBM-LMP-DAILY-SL-{day:%Y%m%d}.csv").read_text(encoding="utf-8-sig"))
    lines = pd.read_csv(raw / f"spp/lines/{day:%Y}/{day:%Y%m%d}.csv")
    lines.columns = [c.strip() for c in lines.columns]
    reserves = spp_causes.east(spp_causes._frame((raw / f"spp/reserves/{day:%Y}/{day:%Y%m%d}.csv").read_text(encoding="utf-8-sig"), dtype={"Reserve Zone": str}))
    stamps = spp_causes._gmt(reserves["GMTIntervalEnd"], FIVE)
    products = reserves[["RegUPService", "RampUP", "Spin"]].apply(pd.to_numeric, errors="coerce").groupby(stamps).max()
    mix = pd.read_csv(sorted((raw / "spp/mix").glob(f"GenMix_{day:%Y}*.csv"))[-1])
    mix.columns = [c.strip() for c in mix.columns]
    made = pd.DataFrame({key: sum(pd.to_numeric(mix[f"{fuel} {how}"], errors="coerce").fillna(0) for how in ("Market", "Self"))
                         for key, fuel in GRID_FUELS.items()})
    made.index = pd.DatetimeIndex(pd.to_datetime(mix["GMT MKT Interval"], utc=True)) - FIVE     # the file marks an interval by its end
    return {"prices": prices, "lines": spp_causes.parse_lines(lines), "states": spp_causes.by_state(lines), "reserves": products,
            "mix": made[~made.index.duplicated()].sort_index()}


def step(output: pd.Series, at: pd.Timestamp, back: pd.Timedelta) -> tuple[float, float]:
    """How much output changed over the time before a moment, and the share of the month's steps of that length that
    went at least as far the same way. A step across a gap in the file isn't one."""
    before = output.reindex(output.index - back)
    change = pd.Series(output.to_numpy() - before.to_numpy(), index=output.index).dropna()
    here, month = float(change[at]), change[(change.index >= at - pd.Timedelta(days=config.BASELINE_DAYS)) & (change.index < at)]
    return here, float((month >= here).mean() if here > 0 else (month <= here).mean())


def spp(res: Results) -> dict:
    """Two hubs that jumped together for five minutes while the costly lines sat elsewhere."""
    tz, prefix = markets.MARKETS["spp"].tz, "causes.spp.case."

    def add(name: str, value, text: str, note: str) -> None:
        res.add(prefix + name, value, text, SRC, note)

    files = spp_files(SPP_DAY)
    start, end = (local(SPP_DAY, h, tz) for h in SPP_HOURS)
    grid = pd.date_range(start, end - FIVE, freq=FIVE)
    wide = {c: files["prices"].pivot(index="ts_utc", columns="zone", values=c) for c in ("price", "energy", "losses", "congestion")}
    hubs = {"north": "North Hub", "south": "South Hub"}
    at = wide["price"].loc[grid].max(axis=1).idxmax()
    add("at", str(at), clock(at, tz), "start of the highest 5-minute price, Central time")
    add("until", str(at + FIVE), clock(at + FIVE, tz), "end of that interval")
    for key, hub in hubs.items():
        for part in ("price", "energy", "losses", "congestion"):
            add(f"{key}.{part}", float(wide[part][hub][at]), fmt_usd(wide[part][hub][at]), f"{hub}: {part} in that interval, dollars per megawatt-hour")
        for name, ts in (("before", at - FIVE), ("after", at + FIVE)):
            add(f"{key}.{name}", float(wide["price"][hub][ts]), fmt_usd(wide["price"][hub][ts]), f"{hub}: price five minutes {name}")
    second = wide["price"].loc[at + FIVE: at + HOUR].max(axis=1)
    add("second.at", str(second.idxmax()), clock(second.idxmax(), tz), "start of the next highest price in the hour that followed")
    for key, hub in hubs.items():
        add(f"second.{key}", float(wide["price"][hub][second.idxmax()]), fmt_usd(wide["price"][hub][second.idxmax()]), f"{hub}: price in that interval")
    up = files["reserves"]["RegUPService"]
    calm = next(t for t in pd.date_range(second.idxmax(), end - FIVE, freq=FIVE) if up[t] < 2 * up[at - FIVE])
    for name, ts, note in (("before", at - FIVE, "five minutes before"), ("during", at, "in that interval"), ("calm", calm, "once it had settled")):
        add(f"regulation.{name}", float(up[ts]), fmt_usd(up[ts]), f"highest regulation-up price in any reserve zone, {note}")
    spin, ramp = float(files["reserves"]["Spin"][at]), float(files["reserves"]["RampUP"][at])
    add("regulation.over_spin", round(float(up[at]) - spin, 2), fmt_usd(float(up[at]) - spin), "how far that is above the price of spinning reserve, a slower kind, in that interval")
    add("regulation.cap", REGULATION_CAP, fmt_usd(REGULATION_CAP, 0), "the most SPP charges for a shortage of regulation (its market monitor's report on 2025, page 106)")
    add("ramp.during", ramp, fmt_usd(ramp), "highest price of ramp capability in that interval")
    add("regulation.calm_at", str(calm), clock(calm, tz), "start of the first interval after the second jump with regulation-up below twice what it was before")

    # the costly lines of the evening
    held = files["lines"][files["lines"]["name"] != ""]
    held = held[held["ts_utc"].isin(grid)].assign(size=lambda d: d["cost"].abs())
    top = held.loc[held.groupby("ts_utc")["size"].idxmax()].set_index("ts_utc")
    costly = top.index[top["size"] >= COSTLY]
    add("lines.intervals", len(grid), fmt_int(len(grid)), "5-minute intervals from 5 to 10 p.m.")
    add("lines.costly", len(costly), fmt_int(len(costly)), "of those, intervals in which some line cost $1,000 or more")
    add("lines.level", COSTLY, fmt_usd(COSTLY, 0), "the cost that counts as high here")
    high = files["states"][files["states"]["ts_utc"].isin(grid) & (files["states"]["cost"] >= COSTLY)]
    add("lines.high", len(high), fmt_int(len(high)), "line costs of $1,000 or more in those intervals")
    add("lines.high_over", int((high["state"] == "BREACHED").sum()), fmt_int(int((high["state"] == "BREACHED").sum())), "of those, costs on lines SPP marks as over their limit")
    most = wide["congestion"].loc[costly].abs().max(axis=1)
    add("lines.congestion", float(most.max()), fmt_usd(most.max()), "most congestion at either hub in those intervals, without the sign")
    peak = top["size"].idxmax()
    add("lines.top", float(top.loc[peak, "size"]), fmt_usd(top.loc[peak, "size"]), f"highest cost of the evening: {line_names.label('spp', top.loc[peak, 'facility'])}")
    add("lines.top_at", str(peak), clock(peak, tz), "start of the first interval at that cost")
    for key, hub in hubs.items():
        add(f"lines.top_{key}", float(wide["price"][hub][peak]), fmt_usd(wide["price"][hub][peak]), f"{hub}: price in that interval")
    add("lines.at_peak", float(top.loc[at, "size"]), fmt_usd(top.loc[at, "size"]), f"costliest line as the hubs peaked: {line_names.label('spp', top.loc[at, 'facility'])}")

    # the hour, by the study's own rules
    hour = at.floor("h")
    parts = store.read_table("causes_spp_parts").assign(zone=lambda d: d["zone"].astype(str))
    parts["local_date"] = clean.local_parts(parts["ts_utc"], tz)["local_date"].to_numpy()
    usual = spikes.trailing_quantile(parts, value="price", name="baseline")
    rows = parts.merge(usual, on=["zone", "local_date"], how="left")
    rows = rows[rows["ts_utc"] == hour][["zone", "ts_utc", "price", "baseline"]].rename(columns={"price": "rt"})
    split = causes.split(rows.assign(event=rows["zone"]), causes.usual_parts(parts.drop(columns="local_date"), tz)).set_index("event")
    ahead = pd.read_csv(config.ROOT / f"live/prices/spp/{SPP_DAY:%Y}/{SPP_DAY:%Y-%m-%d}.csv")
    ahead = ahead[pd.to_datetime(ahead["ts_utc"], utc=True) == hour].set_index("zone")
    for key, hub in hubs.items():
        r = rows.set_index("zone").loc[hub]
        add(f"hour.{key}.rt", float(r["rt"]), fmt_usd(r["rt"]), f"{hub}: average real-time price of the hour from 8 p.m.")
        add(f"hour.{key}.da", float(ahead.loc[hub, "da"]), fmt_usd(ahead.loc[hub, "da"]), f"{hub}: day-ahead price of that hour")
        add(f"hour.{key}.usual", float(r["baseline"]), fmt_usd(r["baseline"]), f"{hub}: median price of the 30 days before")
        add(f"hour.{key}.local_share", float(split.loc[hub, "local_share"]), fmt_pct(split.loc[hub, "local_share"], 0), f"{hub}: congestion above usual as a share of the rise")
    kinds = set(split["kind"])
    if kinds != {"market-wide"}:
        raise ValueError(f"the page calls this spike market-wide and the rule says {kinds}")

    conditions = causes_data.conditions("spp")
    seen = {}
    for key in checks.PUBLISHED["spp"]:
        value, line = conditions.level(checks.CHECKS[key], hour)
        seen[key] = conditions.seen(key, hour)
        side = "5th" if checks.CHECKS[key].side == "low" else "95th"
        add(f"check.{key}.value", value, causes_report.UNITS[key](value), f"{causes_report.MEANS[key]}, in the hour from 8 p.m.")
        add(f"check.{key}.line", line, causes_report.UNITS[key](line), f"{side} percentile of the 30 days before")
    mix = files["mix"]
    for fuel in GRID_FUELS:
        for name, ts in (("hour_ago", at - HOUR), ("before", at - FIVE), ("during", at)):
            add(f"mix.{fuel}.{name}", float(mix[fuel][ts]), fmt_int(mix[fuel][ts]), f"megawatts of {GRID_FUELS[fuel].lower()} output, {name.replace('_', ' ')}")
    for name, output, back, words in (("plants", mix["coal"] + mix["gas"], FIVE, "coal and gas output together over the five minutes to the peak"),
                                      ("hydro", mix["hydro"], FIVE, "hydro output over the same five minutes"), ("wind", mix["wind"], HOUR, "wind output over the hour to the peak")):
        change, share = step(output, at, back)
        add(f"step.{name}", change, fmt_int(abs(change)), f"megawatts of change in {words}, without the sign")
        add(f"step.{name}_share", share, fmt_pct(share), "share of the previous 30 days' steps of that length that went at least as far the same way")

    return {"case": "spp1213", "clock": "Central", "minutes": 5, "start": f"{SPP_DAY + SPP_HOURS[0] * HOUR:%Y-%m-%dT%H:%M}", "steps": len(grid),
            "peak": int((at - start) / FIVE), "threshold": config.SPIKE_FLOOR,
            "hubs": [{"label": hub.replace("Hub", "hub"), "price": on_grid(wide["price"][hub], grid), "congestion": on_grid(wide["congestion"][hub], grid)}
                     for hub in hubs.values()],
            "energy": on_grid(wide["energy"]["North Hub"], grid), "regulation": on_grid(up, grid),
            "costliest": [{"cost": None if t not in top.index else round(float(top.loc[t, "size"]), 2),
                           "label": "" if t not in top.index else line_names.label("spp", top.loc[t, "facility"])} for t in grid],
            "named": {name: {"plain": line_names.plain("spp", top.loc[ts, "facility"]), "label": line_names.label("spp", top.loc[ts, "facility"])}
                      for name, ts in (("top", peak), ("at_peak", at))}, "seen": seen}


def run(res: Results, resamples: int = weights.RESAMPLES) -> dict[str, dict]:
    for market in ("nyiso", "spp"):
        res.drop_prefix(f"causes.{market}.case.")
    return {"longisland": long_island(res, resamples), "spp1213": spp(res)}
