"""Why prices spiked (docs/plan.md, section 10): the events, what kind each was, and which lines.

An event is a run of spike hours. Its price is split into the part every location shares and the
part that belongs to the location. For the second part, each line at its limit is given a dollar
figure from weights estimated on other days (ppf.weights). A line is named only when the fit clears
a bar set before any event was explained.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
import pandas as pd

from . import clean, config, decompose, markets, spikes, weights

FIRST_DAY, LAST_DAY = pd.Timestamp("2021-01-01"), pd.Timestamp("2026-11-30")
PENALTY_YEAR = 2021                 # the penalty is picked on this year alone
LIST_SIZE = 50                      # events explained in each market
GAP_HOURS = 1                       # hours between spike hours that still make one event
WORKED = {"nyiso": ("2025-06-23", "2025-06-25"), "spp": ("2026-12-13", "2026-12-13")}  # never scored. California has none
HOUR = pd.Timedelta(hours=1)

# Q13
SHARED_MAX, LOCAL_MIN = 0.25, 0.75
OTHER_LINES = (1 / 3, 2 / 3)        # the lines of the robustness count

# Q14, the bar for naming a line
MIN_R2 = 0.5
WITHIN = 0.20
TOP_SHARE = 1 / 3
NAMED = ("firm", "leans on nearby days")       # the verdicts under which a line is named
MIN_PAIRED = 0.5
RANGE = (0.025, 0.975)
SHORTCUT_FROM = 200.0               # fitted congestion at which the shortcut is compared
SAME_COST = 0.005                   # dollars within which two costs are the same figure
APART, FAR_APART = 5.0, 50.0        # how far apart a market's prices are in the hours that fit, and that test, the average its energy part behaves like


# ---------------------------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------------------------

def location_events(hourly: pd.DataFrame) -> pd.DataFrame:
    """Spike hours at each location with the event they belong to. Two spike hours with at most
    `GAP_HOURS` hours between them are in the same event. Adds `event` and `above`, the price minus
    the usual price."""
    hits = hourly[hourly["rt_spike"]].sort_values(["zone", "ts_utc"], kind="stable").copy()
    gap = hits.groupby("zone", observed=True)["ts_utc"].diff()
    hits["event"] = (gap.isna() | (gap > (GAP_HOURS + 1) * HOUR)).cumsum()
    hits["above"] = hits["rt"] - hits["baseline"]
    return hits.reset_index(drop=True)


def _join(groups: pd.Series, links: pd.Series) -> dict:
    """Union of groups that share a link. Returns group -> the smallest group it is joined to."""
    parent = {g: g for g in groups.unique()}

    def root(g):
        while parent[g] != g:
            parent[g] = parent[parent[g]]
            g = parent[g]
        return g

    first: dict = {}
    for g, link in zip(groups, links):
        if link in first:
            a, b = root(first[link]), root(g)
            if a != b:
                parent[max(a, b)] = min(a, b)
        else:
            first[link] = g
    return {g: root(g) for g in parent}


def worked(market: str, first: pd.Timestamp, last: pd.Timestamp) -> bool:
    """Whether a run of the market's own days touches the example that was worked out before the rules were set."""
    if market not in WORKED:
        return False
    begins, ends = (pd.Timestamp(d) for d in WORKED[market])
    return bool(first <= ends and last >= begins)


@dataclass
class Events:
    table: pd.DataFrame             # one row per market event, largest first
    hours: pd.DataFrame             # every spike hour with its market event

    def of(self, event: str, zone: str | None = None) -> pd.DataFrame:
        rows = self.hours[self.hours["event"] == event]
        return rows if zone is None else rows[rows["zone"] == zone]


def find(market: str, hourly: pd.DataFrame) -> Events:
    """Every market event, largest first. The size is that of its headline location: dollars above the
    usual price, added over that location's spike hours."""
    tz = markets.MARKETS[market].tz
    hits = location_events(hourly)
    hits["market_event"] = hits["event"].map(_join(hits["event"], hits["ts_utc"]))
    # a location can spike, stop and spike again inside one market event, when another location bridges the gap. All of its hours count
    sizes = (hits.groupby(["market_event", "zone"], as_index=False, observed=True)
             .agg(size=("above", "sum"), hours=("rt", "size"), start_utc=("ts_utc", "min"), end_utc=("ts_utc", "max")))
    head = (sizes.sort_values(["size", "zone"], ascending=[False, True], kind="stable")
            .drop_duplicates("market_event").set_index("market_event"))
    hits["headline"] = hits["zone"].astype(str) == hits["market_event"].map(head["zone"].astype(str))
    rows = []
    for number, h in head.iterrows():
        everyone = hits[hits["market_event"] == number]
        mine = everyone[everyone["headline"]]
        top = mine.loc[mine["rt"].idxmax()]
        start = h["start_utc"].tz_convert(tz)
        rows.append({"event": f"{market}-{start:%Y%m%d}-{start:%H}", "market": market, "zone": h["zone"],
                     "size": float(h["size"]), "hours": int(h["hours"]), "start_utc": h["start_utc"],
                     "end_utc": h["end_utc"] + HOUR, "peak": float(top["rt"]), "peak_utc": top["ts_utc"],
                     "usual": float(top["baseline"]), "locations": int(everyone["zone"].nunique()),
                     "number": number})
    table = pd.DataFrame(rows).sort_values(["size", "event"], ascending=[False, True], kind="stable")
    twins = table.groupby("event").cumcount()           # two events that start in the same hour in different places
    table["event"] = np.where(twins > 0, table["event"] + "-" + (twins + 1).astype(str), table["event"])
    table = table.reset_index(drop=True)
    table.insert(0, "rank", np.arange(1, len(table) + 1))
    names = table.set_index("number")["event"]
    hits = hits.rename(columns={"event": "run", "market_event": "number"})
    hits["event"] = hits["number"].map(names)
    keep = ["event", "run", "zone", "ts_utc", "rt", "baseline", "above", "headline"]
    return Events(table.drop(columns="number"), hits[keep].reset_index(drop=True))


# ---------------------------------------------------------------------------------------------
# Q13. What kind of spike was it?
# ---------------------------------------------------------------------------------------------

def usual_parts(parts: pd.DataFrame, tz: str) -> pd.DataFrame:
    """Hourly price parts (zone, ts_utc, shared, congestion) with each part's own 30-day median."""
    out = parts.copy()
    out["local_date"] = clean.local_parts(out["ts_utc"], tz)["local_date"].to_numpy()
    for col in ("shared", "congestion"):
        usual = spikes.trailing_quantile(out, value=col, name=f"usual_{col}")
        out = out.merge(usual, on=["zone", "local_date"], how="left")
    return out


def kind_of(share: float, shared_max: float = SHARED_MAX, local_min: float = LOCAL_MIN) -> str:
    if np.isnan(share):
        return "unknown"
    return "market-wide" if share <= shared_max else "local" if share >= local_min else "both"


def split(hours: pd.DataFrame, parts: pd.DataFrame, by: str | list[str] = "event") -> pd.DataFrame:
    """The split of each group of spike hours: what each part added above its usual level, and the kind."""
    rows = hours.merge(parts, on=["zone", "ts_utc"], how="left")
    rows["shared_above"] = rows["shared"] - rows["usual_shared"]
    rows["congestion_above"] = rows["congestion"] - rows["usual_congestion"]
    # the classes of Q2 on the same hours, and the one most of them fall in
    rows["q2"] = decompose.classify(rows["energy"], rows["losses"], spikes.threshold(rows["baseline"].to_numpy()))
    g = rows.groupby(by).agg(shared=("shared", "sum"), congestion=("congestion", "sum"),
                             shared_above=("shared_above", "sum"), congestion_above=("congestion_above", "sum"),
                             n=("rt", "size"), hours_split=("shared_above", "count"),
                             q2_class=("q2", lambda c: c.value_counts().index[0])).reset_index()
    total = g["shared_above"] + g["congestion_above"]
    whole = g["hours_split"] == g["n"]              # a group missing a part of any hour is not classed
    g["local_share"] = np.where(whole & (total > 0), g["congestion_above"] / total, np.nan)
    g["kind"] = [kind_of(s) for s in g["local_share"]]
    g["kind_thirds"] = [kind_of(s, *OTHER_LINES) for s in g["local_share"]]
    return g.drop(columns=["n", "hours_split"])


def kinds(events: Events, parts: pd.DataFrame) -> pd.DataFrame:
    """The split of each event at its headline location, in the order of the list."""
    return events.table[["event"]].merge(split(events.hours[events.hours["headline"]], parts), on="event", how="left")


def typical(hours: pd.DataFrame, parts: pd.DataFrame) -> pd.DataFrame:
    """A second count, added after the first one's result. An event's headline is the location where prices
    rose the most, which is usually the most congested one too. Here each location that spiked is split over
    its own spike hours, and the median local share across those locations gives the kind. `most_congested`
    is the location whose congestion rose by the most dollars, or None when two are level."""
    each = split(hours, parts, ["event", "zone"])
    middle = lambda shares: float(np.median(shares.to_numpy()))        # noqa: E731  one missing share leaves the event unclassed
    out = each.groupby("event")["local_share"].agg(zones="size", local_share=middle).reset_index()
    top = each[each["congestion_above"] == each.groupby("event")["congestion_above"].transform("max")].groupby("event")["zone"].agg(list)
    return out.assign(kind=[kind_of(s) for s in out["local_share"]],
                      most_congested=[top[e][0] if len(top.get(e, [])) == 1 else None for e in out["event"]])


def charges(events: Events, added: pd.DataFrame) -> pd.DataFrame:
    """For each event, the dollars of each amount an operator added to every price, over the spike hours of the headline
    location. An amount that did not exist in all of those hours is left empty. Added after Texas's results."""
    head = events.hours.loc[events.hours["headline"], ["event", "ts_utc"]].merge(added, on="ts_utc", how="left")
    return head.groupby("event")[[c for c in added.columns if c != "ts_utc"]].agg(lambda x: x.sum(skipna=False)).reset_index()


def spared(events: Events, hourly: pd.DataFrame) -> pd.DataFrame:
    """How much every other location's price rose over the spike hours of each event's headline location (`rise`), and the
    share of the headline's rise that it was spared (`gap`). It needs no reference point, so it does not turn on where an
    operator measures congestion from. A location without a price in every one of those hours is left out."""
    head = events.hours.loc[events.hours["headline"], ["event", "zone", "ts_utc"]]
    rows = head.merge(hourly[["zone", "ts_utc", "rt", "baseline"]], on="ts_utc", suffixes=("_head", ""))
    rows["rise"] = rows["rt"] - rows["baseline"]
    each = rows.groupby(["event", "zone_head", "zone"])["rise"].agg(["sum", "count"]).reset_index().rename(columns={"sum": "rise"})
    own = each["zone"] == each["zone_head"]
    others = each[~own & (each["count"] == each["event"].map(head.groupby("event").size()))]
    return others.assign(gap=1 - others["rise"] / others["event"].map(each[own].set_index("event")["rise"]))[["event", "zone", "rise", "gap"]]


def least(events: Events, hourly: pd.DataFrame) -> pd.DataFrame:
    """For each event, the other location whose price rose the least, by how many dollars, and the kind that the share it
    was spared gives. Added after the first results."""
    others = spared(events, hourly)
    low = others.loc[others.groupby("event")["rise"].idxmin()].set_index("event")
    out = events.table[["event"]].copy()
    out["least"] = [low["zone"].get(e) for e in out["event"]]
    out["least_rise"], out["gap"] = (out["event"].map(low[c]).astype(float) for c in ("rise", "gap"))
    return out.assign(gap_kind=[kind_of(s) for s in out["gap"]])


def one_other(events: Events, hourly: pd.DataFrame) -> pd.DataFrame:
    """For each event, the share of the other locations against which its rise would be each kind. A market with many
    locations is more likely to hold one that was spared, so the count by the least affected one can't be set side by side
    across markets. This one can. Added after the results."""
    others = spared(events, hourly)
    shares = pd.crosstab(others["event"], others["gap"].map(kind_of), normalize="index").reindex(columns=["local", "both", "market-wide"], fill_value=0.0)
    return shares.reindex(events.table["event"]).reset_index()


# ---------------------------------------------------------------------------------------------
# Where congestion is measured from. Added after the results
# ---------------------------------------------------------------------------------------------

@dataclass
class Reference:
    """The average that the energy part of a market's prices behaves like."""
    weights: pd.Series              # how much each location's price counts, adding up to one
    miss: float                     # median distance between the energy part and that average, in later hours with prices far apart
    apart: float                    # median distance between the highest and the lowest price in those hours


def reference(parts: pd.DataFrame, fit_from: str = "2021-03-01", judged_from: str = "2024-01-01") -> Reference:
    """How much each location's price counts in the energy part that an operator gives to all of them. Congestion is
    measured from a reference point. When that point is an average over the market, a spike in one big place raises the
    part that every other place shares. Least squares with weights that add up to one, fit on hours in which prices were
    more than $5 apart and judged on later ones in which they were more than $50 apart. The first two months of 2021 are
    left out, because one storm's prices would outweigh everything after them."""
    price = parts.pivot(index="ts_utc", columns="zone", values="price")
    energy = parts.groupby("ts_utc")["energy"].first()
    whole = price.notna().all(axis=1) & energy.notna() & (price.index >= pd.Timestamp(fit_from, tz="UTC"))
    price, energy = price[whole], energy[whole]
    apart, late = price.max(axis=1) - price.min(axis=1), price.index >= pd.Timestamp(judged_from, tz="UTC")
    x, y = (t[(apart > APART) & ~late].to_numpy() for t in (price, energy))
    b, *_ = np.linalg.lstsq(x[:, :-1] - x[:, -1:], y - x[:, -1], rcond=None)
    weight, far = pd.Series(np.append(b, 1 - b.sum()), price.columns), (apart > FAR_APART) & late
    return Reference(weight, float((energy[far] - price[far] @ weight).abs().median()), float(apart[far].median()))


def alone(events: Events, kinds: pd.DataFrame, places) -> dict[str, int]:
    """The kinds of the events that hit these locations and nowhere else. `kinds` has a row for each event."""
    elsewhere = events.hours.loc[~events.hours["zone"].isin(list(places)), "event"].unique()
    counts = kinds.loc[~kinds["event"].isin(elsewhere), "kind"].value_counts()
    return {kind: int(counts.get(kind, 0)) for kind in ("local", "both", "market-wide")}


# ---------------------------------------------------------------------------------------------
# Q14. Which lines, and how many dollars each?
# ---------------------------------------------------------------------------------------------

@dataclass
class Fits:
    """Everything needed to explain events in one market: its panel, its penalty and each day's
    out-of-sample prediction from each kind of fit."""
    market: str
    panel: weights.Panel
    penalty: float
    predicted: dict[str, list]              # kind of fit -> one array per day
    per_hour: float                         # intervals in an hour, to turn sums into dollars per megawatt-hour
    names_lines: bool = True                # false when the market's fit is too weak to name any line

    def around(self, day: pd.Timestamp, kind: str, zone: int) -> tuple[np.ndarray, np.ndarray]:
        """Actual and predicted congestion on the other days of a day's window."""
        used = weights.days_used(self.panel, day, kind)
        held = [(self.panel.days[i].Y[:, zone], self.predicted[kind][i][:, zone]) for i in used
                if self.predicted[kind][i] is not None]
        if not held:
            return np.empty(0), np.empty(0)
        return np.concatenate([a for a, _ in held]), np.concatenate([p for _, p in held])


def split_name(constraint: str) -> tuple[str, str]:
    """(line with its number, contingency) from a constraint's label."""
    line, _, contingency = constraint.rpartition(" | ")
    return line, contingency


def explain_lines(fits: Fits, zone: str, hours: pd.DatetimeIndex, actual_total: float,
                  kind: str = "main", resamples: int = weights.RESAMPLES, peak: pd.Timestamp | None = None) -> dict:
    """The congestion of one location over an event's spike hours, by line, from one kind of fit.

    `hours` are the event's spike hours at the location. `actual_total` is its congestion summed over
    those hours, whether or not every interval could be paired. Dollars are sums over the hours of
    the average within each hour, so they add up the way the event's size does. `peak` is the hour with the
    highest price, for which each line's dollars are given on their own as well.
    """
    panel, z = fits.panel, fits.panel.zones.index(zone)
    tz = markets.MARKETS[fits.market].tz
    wanted = pd.DatetimeIndex(hours)
    local = wanted.tz_convert(tz).tz_localize(None).normalize()
    # Neighboring days are fit on nearly the same window, so an event's days share one set of draws.
    # A calendar day drawn twice counts twice in every window that holds it.
    windows = {day: weights.days_used(panel, day, kind) for day in local.unique()}
    pool = sorted(set().union(*windows.values()))
    drawn, column = weights.draws(len(pool), resamples), {i: n for n, i in enumerate(pool)}
    seen_on = {i: panel.days[i].cols for i in pool}
    dollars: dict[int, float] = {}
    draws: dict[int, np.ndarray] = {}
    highest: dict[int, tuple[float, np.ndarray]] = {}       # the same two in the hour of the highest price
    peak_actual = np.nan
    rare: dict[int, float] = {}
    links: list[tuple[int, int]] = []
    paired = predicted = n_paired = 0.0
    quality_a, quality_p = [], []
    for day in local.unique():
        a, p = fits.around(day, kind, z)
        quality_a.append(a)
        quality_p.append(p)
        if day not in panel.where:
            continue
        d = panel.days[panel.where[day]]
        mine = wanted[local == day]
        held = weights.counted(d, mine, fits.per_hour)
        inside = held > 0
        if not inside.any():
            continue
        n_paired += held.sum()
        paired += float((d.Y[inside, z] * held[inside]).sum())
        at_top = weights.counted(d, mine[mine == peak], fits.per_hour)
        top_hour = at_top > 0
        if top_hour.any():
            peak_actual = float((d.Y[top_hour, z] * at_top[top_hour]).sum()) / fits.per_hour
        peak_cost = (d.X[top_hour] * at_top[top_hour, None]).sum(axis=0)
        fitted = weights.fit(panel, windows[day], fits.penalty)
        cost = (d.X[inside] * held[inside, None]).sum(axis=0)       # a line's dollars are its weight times its summed cost
        known = fitted.knows(d)
        w = fitted.on(d)[:, z]
        predicted += float(cost @ w)
        active = np.abs(d.X[inside]).sum(axis=0) > 0
        at = np.searchsorted(fitted.cols, d.cols[known & active])
        sample = (weights.resampled(panel, fitted, z, fits.penalty, only=at, times=drawn[:, [column[i] for i in windows[day]]])
                  if len(at) else np.zeros((resamples, 0)))
        for j, col in enumerate(d.cols[known & active]):
            k = np.flatnonzero(d.cols == col)[0]
            dollars[col] = dollars.get(col, 0.0) + float(cost[k] * w[k])
            draws[col] = draws.get(col, 0.0) + cost[k] * sample[:, j]
            if top_hour.any():
                highest[col] = float(peak_cost[k] * w[k]), peak_cost[k] * sample[:, j]
        for col in d.cols[~known & active]:
            k = np.flatnonzero(d.cols == col)[0]
            rare[col] = rare.get(col, 0.0) + float(np.abs(d.X[inside][:, k]).max())
        present = set(d.cols[known & active])
        for group in weights.together(panel, fitted):
            members = [c for c in fitted.cols[group] if c in present]
            links += list(zip(members, members[1:]))
    entries = _entries(panel, dollars, draws, links, fits.per_hour, seen_on, None if np.isnan(peak_actual) else highest)
    a, p = (np.concatenate(q) if q else np.empty(0) for q in (quality_a, quality_p))
    r2 = weights.score(a[:, None], p[:, None])["r2"] if len(a) else float("nan")
    paired, predicted = paired / fits.per_hour, predicted / fits.per_hour
    named = [e for e in entries if e["clear"]]
    top = named[0] if named else None
    checks = {
        "fit": bool(r2 >= MIN_R2),
        "close": bool(paired != 0 and abs(predicted - paired) <= WITHIN * abs(paired)),
        "top": bool(entries and entries[0]["clear"] and entries[0]["dollars"] >= TOP_SHARE * paired),
        "paired": bool(n_paired >= MIN_PAIRED * len(wanted) * fits.per_hour),
        "market": fits.names_lines,
    }
    return {"kind": kind, "entries": entries, "top": top, "r2": r2, "actual": float(actual_total),
            "actual_paired": paired, "predicted": predicted, "unexplained": float(actual_total) - predicted,
            "days": len(pool), "peak_actual": peak_actual,
            "share_paired": n_paired / (len(wanted) * fits.per_hour), "checks": checks, "passes": all(checks.values()),
            "rare": sorted((split_name(panel.names[c]) + (v,) for c, v in rare.items()), key=lambda r: -r[2])}


def without(fits: Fits, zone: str, hours: pd.DatetimeIndex, lines: list[str], kind: str = "main") -> float:
    """What the other lines add up to over an event's spike hours at one location when these are left out, both of the days
    the fit reads and of the event. In dollars, over the same intervals as `predicted` of `explain_lines`."""
    panel, z = fits.panel, fits.panel.zones.index(zone)
    gone = np.flatnonzero([split_name(name)[0] in lines for name in panel.names])

    def rest(day: weights.Day) -> weights.Day:
        keep = ~np.isin(day.cols, gone)
        return day if keep.all() else replace(day, cols=day.cols[keep], X=day.X[:, keep])

    wanted, total = pd.DatetimeIndex(hours), 0.0
    local = wanted.tz_convert(markets.MARKETS[fits.market].tz).tz_localize(None).normalize()
    for day in local.unique():
        if day not in panel.where:
            continue
        event = panel.days[panel.where[day]]
        nearby = weights.Panel(panel.zones, panel.names, [rest(panel.days[i]) for i in weights.days_used(panel, day, kind)])
        fitted = weights.fit(nearby, list(range(len(nearby.days))), fits.penalty)
        total += float(fitted.predict(rest(event))[:, z] @ weights.counted(event, wanted[local == day], fits.per_hour))
    return total / fits.per_hour


def _entries(panel: weights.Panel, dollars: dict, draws: dict, links: list, per_hour: float, seen_on: dict, highest: dict | None) -> list[dict]:
    """Constraints added up into what the page shows: a line over all its contingencies, joined with
    any line a fit cannot tell it from. Largest first by how far each moved the price. `lead` is how often an entry
    has the most dollars when the days are drawn again, and `days` how many days of the window it had a cost on."""
    if not dollars:
        return []
    cols = sorted(dollars)
    line_of = {c: split_name(panel.names[c])[0] for c in cols}
    groups, keys = [], []
    for c in cols:
        groups.append(c)
        keys.append(line_of[c])
    for n, (a, b) in enumerate(links):
        groups += [a, b]
        keys += [f"\0{n}"] * 2
    home = _join(pd.Series(groups), pd.Series(keys, dtype=object))
    out, again = [], []
    for g in sorted(set(home.values())):
        members = [c for c in cols if home[c] == g]
        total = sum(dollars[c] for c in members) / per_hour
        again.append(sum(draws[c] for c in members) / per_hour)
        lo, hi = np.quantile(again[-1], RANGE)
        entry = {"lines": sorted({line_of[c] for c in members}, key=lambda n: -abs(sum(dollars[c] for c in members if line_of[c] == n))),
                 "contingencies": [split_name(panel.names[c])[1] for c in members],
                 "dollars": float(total), "low": float(lo), "high": float(hi), "clear": bool(lo > 0 or hi < 0),
                 "days": sum(bool(np.isin(members, on).any()) for on in seen_on.values()), "peak": np.nan, "peak_low": np.nan, "peak_high": np.nan}
        if highest is not None:
            there = [highest[c] for c in members if c in highest]
            low, high = np.quantile(sum(d for _, d in there) / per_hour, RANGE) if there else (0.0, 0.0)
            entry |= {"peak": sum(v for v, _ in there) / per_hour, "peak_low": float(low), "peak_high": float(high)}
        out.append(entry)
    first = np.argmax(np.vstack(again), axis=0)
    for n, entry in enumerate(out):
        entry["lead"] = float((first == n).mean())
    return sorted(out, key=lambda e: -e["dollars"] if e["dollars"] > 0 else 1e9 + e["dollars"])


def verdict(main: dict, week: dict | None) -> str:
    """How sure the page is: firm, leaning on nearby days, or not explained."""
    if not main["passes"]:
        return "not explained"
    same_top = week is not None and week["top"] is not None and week["top"]["lines"][0] in main["top"]["lines"]
    return "firm" if week is not None and week["passes"] and same_top else "leans on nearby days"


def location_scores(fits: Fits, kind: str, predicted: list | None = None) -> pd.DataFrame:
    """R-squared, error and share accounted for by location and year, for one kind of fit."""
    predicted = fits.predicted[kind] if predicted is None else predicted
    rows = [(d, p) for d, p in zip(fits.panel.days, predicted) if p is not None and FIRST_DAY <= d.day <= LAST_DAY]
    actual, guess = np.vstack([d.Y for d, _ in rows]), np.vstack([p for _, p in rows])
    year = np.concatenate([np.full(len(d.stamps), d.day.year) for d, _ in rows])
    out = []
    spans = [(str(y), year == y) for y in np.unique(year)] + [("2022 on", year > PENALTY_YEAR)]
    for span, at in spans:
        for z, zone in enumerate(fits.panel.zones):
            out.append({"fit": kind, "span": span, "zone": zone, **weights.score(actual[at][:, [z]], guess[at][:, [z]])})
        out.append({"fit": kind, "span": span, "zone": "all", **weights.score(actual[at], guess[at])})
    return pd.DataFrame(out)


def worst_day(fits: Fits, kind: str = "main") -> dict:
    """The day from 2022 on that holds the most of a fit's squared error, how much of it, and the R-squared without it."""
    rows = [(d, p) for d, p in zip(fits.panel.days, fits.predicted[kind])
            if p is not None and d.day.year > PENALTY_YEAR and d.day <= LAST_DAY]
    missed = np.array([((d.Y - p) ** 2).sum() for d, p in rows])
    day, _ = rows.pop(int(missed.argmax()))
    rest = weights.score(np.vstack([d.Y for d, _ in rows]), np.vstack([p for _, p in rows]))
    return {"day": day.day, "share": float(missed.max() / missed.sum()), "r2": rest["r2"]}


def shortcut(fits: Fits, kind: str = "main") -> pd.DataFrame:
    """How often the line with the highest cost is also the one that moved the price most, over every
    interval whose fitted congestion is at least `SHORTCUT_FROM` dollars. A line is one line whatever failure it is
    guarded against. Where several tie for the highest cost, as they do at a cap, any of them counts."""
    out = np.zeros((len(fits.panel.zones), 2), dtype=int)
    line_of = np.array([split_name(name)[0] for name in fits.panel.names])
    for d in fits.panel.days:
        if not (FIRST_DAY <= d.day <= LAST_DAY) or not len(d.cols):
            continue
        fitted = weights.fit(fits.panel, weights.days_used(fits.panel, d.day, kind), fits.penalty)
        on, total = fitted.on(d), d.X @ fitted.on(d)
        names, line = np.unique(line_of[d.cols], return_inverse=True)
        member, size = np.eye(len(names))[line], np.abs(d.X)                # constraints x lines, intervals x constraints
        costliest = (size >= size.max(axis=1, keepdims=True) - SAME_COST) @ member > 0
        for z in range(len(fits.panel.zones)):
            big = np.flatnonzero(total[:, z] >= SHORTCUT_FROM)
            if len(big):
                driver = np.abs((d.X[big] * on[:, z]) @ member).argmax(axis=1)
                out[z] += [int(costliest[big, driver].sum()), len(big)]
    table = pd.DataFrame({"zone": fits.panel.zones, "same": out[:, 0], "n": out[:, 1]})
    return pd.concat([table, pd.DataFrame([{"zone": "all", "same": out[:, 0].sum(), "n": out[:, 1].sum()}])], ignore_index=True)
