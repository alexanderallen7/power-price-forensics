"""What else was going on when a price spiked (docs/plan.md, Q15).

Each check asks whether something the operator publishes was out of the ordinary in the event's peak
hour. The same check is then run on the same clock hour of ordinary days just before the event, so a
reader can tell a clue from something that is always there.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import clean, markets

DAYS = 30
MIN_DAYS = 15                       # fewer days of data than this and a check cannot be made
HIGH, LOW = 0.95, 0.05
MIN_KV = 138
BEFORE = pd.Timedelta(minutes=60)
RARE = 0.20                         # an outage is a likely trigger only when new ones are this uncommon
HOUR = pd.Timedelta(hours=1)


@dataclass(frozen=True)
class Check:
    key: str
    label: str
    column: str | None = None       # in the hourly table, when the check is a percentile
    side: str = "high"


CHECKS = {c.key: c for c in (
    Check("reserves", "Reserve prices were high", "reserve"),
    Check("demand", "Demand ran above the forecast", "demand_miss"),
    Check("renewables", "Wind and solar fell short of the forecast", "renewable_miss", "low"),
    Check("plants", "More plant capacity than usual was out", "plants_out"),
    Check("imports", "Imports were low", "imports", "low"),
    Check("held", "Operating reserves were low", "held", "low"),
    Check("log", "The operator logged an alert or a step", None),
    Check("lines_out", "A line went out in the hour before", None),
)}
PUBLISHED = {"nyiso": ("reserves", "demand", "imports", "log", "lines_out"),
             "spp": ("reserves", "demand", "renewables", "plants", "imports"),
             "caiso": ("held", "demand", "renewables", "plants", "imports", "log"),
             "ercot": ("reserves", "demand", "renewables", "plants", "imports", "log")}

# Forecasts that miss the same way at the same hours of every day. These are set against the same clock hour only.
SAME_HOUR = {"caiso": ("demand", "renewables"), "ercot": ("renewables",)}

# New York's log. What each kind of entry looks like in the two files.
LOG = {
    "reserve pickup": r"initiated reserve pick-?up|reserve pick-?up executed",
    "alert or emergency state": r"now operating in (?:alert|warning|major emergency|restoration) state|state is (?:ALERT|WARNING|MAJOR EMERGENCY)",
    "thunderstorm alert": r"now operating in thunderstorm alert|thunderstorm alert (?:state )?is ACTIVE",
    "demand response": r"(?:SCR|EDRP) resources have been activated",
    "emergency purchase": r"^NYISO Emergency transaction added",
}


def log_entries(*logs: pd.DataFrame) -> pd.DataFrame:
    """Rows of (ts_utc, kind, message) for the entries that count, from the operator's log files."""
    rows = pd.concat(logs, ignore_index=True)
    out = []
    for kind, pattern in LOG.items():
        hit = rows[rows["message"].str.contains(pattern, regex=True)]
        out.append(hit.assign(kind=kind))
    return (pd.concat(out, ignore_index=True).drop_duplicates(["ts_utc", "kind", "message"])
            .sort_values("ts_utc", kind="stable").reset_index(drop=True)[["ts_utc", "kind", "message"]])


class Conditions:
    """One market's hourly table, log and outages, with the days they fall on worked out once. A log whose
    entries have an end and hold for part of the market carries `end_utc` and `zones`. `changed` gives the day a
    column began to mean something else, and no hour is set against days on the other side of it. `by_hour` names
    columns that run high or low at the same time every day. Those are set against the same clock hour only. Without
    `carried`, an entry from the day before counts only in the hours it was still in effect."""

    def __init__(self, market: str, hourly: pd.DataFrame, log: pd.DataFrame | None = None, outages: pd.DataFrame | None = None,
                 changed: dict[str, pd.Timestamp] | None = None, by_hour: frozenset[str] | set[str] = frozenset(), carried: bool = True):
        self.changed, self.by_hour, self.carried = changed or {}, by_hour, carried
        self.market, self.tz = market, markets.MARKETS[market].tz
        self.hourly = hourly.set_index("ts_utc").sort_index()
        self.dates = pd.DatetimeIndex(clean.local_parts(self.hourly.index.to_series(), self.tz)["local_date"])
        self.clock = self.hourly.index.tz_convert(self.tz).hour
        self.log = log
        self.outages = None
        if outages is not None:
            big = outages[outages["kv"] >= MIN_KV].sort_values("out_utc", kind="stable")
            self.outages = big.reset_index(drop=True)
            self.outage_times = pd.DatetimeIndex(big["out_utc"])

    def day_of(self, ts: pd.Timestamp) -> pd.Timestamp:
        return ts.tz_convert(self.tz).tz_localize(None).normalize()

    def level(self, check: Check, ts: pd.Timestamp) -> tuple[float, float]:
        """(value in the hour, the percentile it has to pass), from the 30 days before the hour's day."""
        value = self.hourly[check.column].get(ts.floor("h"), np.nan)
        day = self.day_of(ts)
        inside = (self.dates >= day - pd.Timedelta(days=DAYS)) & (self.dates < day)
        since = self.changed.get(check.column)
        if since is not None and day >= since:
            inside &= self.dates >= since
        alone = check.column in self.by_hour
        if alone:
            inside &= self.clock == ts.tz_convert(self.tz).hour
        past = self.hourly.loc[inside, check.column].dropna()
        if len(past) < MIN_DAYS * (1 if alone else 24):
            return float(value), np.nan
        return float(value), float(past.quantile(HIGH if check.side == "high" else LOW))

    def logged(self, ts: pd.Timestamp, zone: str | None = None) -> pd.DataFrame:
        """Log entries of the hour's day, up to the end of the hour. A notice with an end counts when it was in
        effect at any moment of that stretch, and one for part of the market counts only there."""
        start, stop = self.day_of(ts).tz_localize(self.tz).tz_convert("UTC"), ts.floor("h") + HOUR
        since = self.log["ts_utc"] >= start
        if "end_utc" in self.log:
            since |= self.log["end_utc"] > (start if self.carried else ts.floor("h"))
        on = self.log[since & (self.log["ts_utc"] < stop)]
        return on if zone is None or "zones" not in on else on[on["zones"].map(lambda zones: zone in zones).astype(bool)]

    def went_out(self, peak: pd.Timestamp) -> pd.DataFrame:
        """Circuits of 138 kV or more that went out in the hour before a moment."""
        return self.outages[(self.outage_times > peak - BEFORE) & (self.outage_times <= peak)]

    def outage_hours(self, ts: pd.Timestamp, kv: int | None = None) -> float:
        """The share of the previous 30 days' hours in which a circuit of 138 kV or more went out, or one of just the voltage given."""
        day = self.day_of(ts)
        start, end = ((day - pd.Timedelta(days=n)).tz_localize(self.tz).tz_convert("UTC") for n in (DAYS, 0))
        times = self.outage_times if kv is None else self.outage_times[(self.outages["kv"] == kv).to_numpy()]
        inside = times[(times >= start) & (times < end)]
        return inside.floor("h").nunique() / ((end - start) / HOUR)

    def seen(self, key: str, ts: pd.Timestamp, peak: pd.Timestamp | None = None, zone: str | None = None) -> bool | None:
        """Whether a check is seen in an hour. None when the files cannot say."""
        check = CHECKS[key]
        if check.column is not None:
            value, line = self.level(check, ts)
            if np.isnan(value) or np.isnan(line):
                return None
            return bool(value > line) if check.side == "high" else bool(value < line)
        if key == "log":
            return bool(len(self.logged(ts, zone)))
        return bool(len(self.went_out(peak if peak is not None else ts)))

    def all_seen(self, ts: pd.Timestamp, peak: pd.Timestamp | None = None, zone: str | None = None) -> dict[str, bool | None]:
        return {key: self.seen(key, ts, peak, zone) for key in PUBLISHED[self.market]}


def ordinary_days(ts: pd.Timestamp, spike_days: set, tz: str) -> list[pd.Timestamp]:
    """The same clock time on each of the 30 days before that had no spike anywhere in the market."""
    local = ts.tz_convert(tz).tz_localize(None)
    out = []
    for back in range(1, DAYS + 1):
        then = local - pd.Timedelta(days=back)
        if then.normalize() in spike_days:
            continue
        try:
            out.append(then.tz_localize(tz, ambiguous=True).tz_convert("UTC"))
        except Exception:           # a clock time that did not happen that day
            continue
    return out


def base_rate(conditions: Conditions, events: pd.DataFrame, spike_days: set) -> pd.DataFrame:
    """How often each check is seen in events and on the ordinary days before them. `events` holds
    `peak_utc`, the peak hour, `peak5_utc`, the moment of the highest 5-minute price, and may hold `zone`."""
    rows = []
    for e in events.itertuples():
        peak = getattr(e, "peak5_utc", None)
        peak, zone = None if peak is None or pd.isna(peak) else peak, getattr(e, "zone", None)
        rows += [{"key": k, "when": "event", "seen": v} for k, v in conditions.all_seen(e.peak_utc, peak, zone).items()]
        lag = None if peak is None else peak - e.peak_utc
        for day in ordinary_days(e.peak_utc, spike_days, conditions.tz):
            rows += [{"key": k, "when": "ordinary", "seen": v}
                     for k, v in conditions.all_seen(day, None if lag is None else day + lag, zone).items()]
    table = pd.DataFrame(rows).dropna(subset=["seen"])
    g = table.assign(seen=table["seen"].astype(bool)).groupby(["key", "when"])["seen"].agg(["sum", "size"])
    out = g.unstack("when")
    out.columns = [f"{when}_{'seen' if stat == 'sum' else 'n'}" for stat, when in out.columns]
    return out.reindex(PUBLISHED[conditions.market]).fillna(0).astype(int).reset_index()
