"""The runner of section 10: stored fits, events against the monitors' key, and drivers."""
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from ppf import causes, causes_study as cs, checks, weights
from ppf.ingest import caiso_causes


def utc(text, tz="America/New_York"):
    return pd.Timestamp(text, tz=tz).tz_convert("UTC")


def spikes(rows):
    """(local hour, zone, price) rows as hourly prices that all count as spikes. The usual price is $50."""
    return pd.DataFrame([{"zone": z, "ts_utc": utc(t), "rt": float(p), "baseline": 50.0, "rt_spike": True} for t, z, p in rows])


def study(rows, log=(), hourly=None):
    hours = spikes(rows)
    ev = causes.find("nyiso", hours)
    parts = pd.DataFrame({"zone": hours["zone"], "ts_utc": hours["ts_utc"], "energy": hours["rt"], "losses": 0.0,
                          "shared": hours["rt"], "congestion": 0.0, "usual_shared": 50.0, "usual_congestion": 0.0})
    stamps = pd.date_range("2024-05-01", "2024-08-01", freq="h", tz="UTC")
    table = pd.DataFrame({"ts_utc": stamps, "reserve": 5.0, "demand_miss": 0.0, "imports": 2000.0}) if hourly is None else hourly
    entries = pd.DataFrame([{"ts_utc": utc(t), "kind": k, "message": k} for t, k in log], columns=["ts_utc", "kind", "message"])
    outages = pd.DataFrame({"out_utc": pd.Series(dtype="datetime64[ns, UTC]"), "equipment": [], "kv": []})
    return cs.Study("nyiso", ev, parts, causes.split(ev.hours, parts, "run").set_index("run"), set(),
                    checks.Conditions("nyiso", table, entries, outages), None)


def entry(first, last, zones, reasons=(), at_limit=()):
    return SimpleNamespace(first_day=pd.Timestamp(first), last_day=pd.Timestamp(last), zones=zones, reasons=reasons, at_limit=at_limit)


# --- stored fits ----------------------------------------------------------------------------

def panel(n_days=3):
    ts = pd.date_range("2022-01-01", periods=n_days * 24, freq="h", tz="UTC")
    y = pd.DataFrame({"A": np.arange(len(ts), dtype=float), "B": 1.0}, index=ts)
    costs = pd.DataFrame({"stamp": ts[::2], "constraint": "x", "cost": 5.0})
    return weights.build_panel(y, costs, pd.Series(ts.tz_localize(None).normalize(), index=ts))


def test_stored_predictions_come_back_day_by_day():
    p = panel()
    made = [np.full_like(d.Y, i) for i, d in enumerate(p.days)]
    back = cs.unstack(p, cs.stack(p, made))
    assert len(back) == 3 and all(np.array_equal(a, b) for a, b in zip(made, back))


def test_predictions_made_from_other_data_are_refused():
    p = panel()
    table = cs.stack(p, [np.zeros_like(d.Y) for d in p.days])
    with pytest.raises(ValueError):
        cs.unstack(panel(4), table)
    with pytest.raises(ValueError):
        cs.unstack(p, table.assign(ts_utc=table["ts_utc"] + pd.Timedelta(minutes=5)))


def forward_only(market, ts, zone, dollars, until=None):
    """A market whose forward fit predicted these dollars, interval by interval, at its one location."""
    y = pd.DataFrame({zone: 0.0}, index=ts)
    p = weights.build_panel(y if until is None else y.assign(until_utc=until), pd.DataFrame({"stamp": ts[:1], "constraint": "x", "cost": 5.0}),
                            pd.Series(pd.Timestamp("2026-07-01"), index=ts))
    return causes.Fits(market, p, 1.0, {"forward": [np.array(dollars)[:, None]]}, cs.PER_HOUR[market])


def test_a_replayed_day_is_set_against_the_studys_stored_prediction_for_its_hour():
    ts = pd.date_range("2026-07-01 18:00", periods=24, freq="5min", tz="UTC")
    fits = forward_only("nyiso", ts[3:], "LONGIL", [12.0] * 9 + [24.0] * 12)                    # three intervals were not paired
    days = pd.DataFrame({"ts_utc": [ts[0], ts[12], ts[12] + pd.Timedelta(hours=1), ts[0] + pd.Timedelta(days=1)], "zone": "LONGIL"})
    got = cs.stored_prediction(fits, days)
    assert got.tolist()[:2] == [9.0, 24.0]
    assert got.iloc[2:].isna().all()                        # an hour without a paired interval, and a day that is not held


def test_a_dispatch_run_of_texas_counts_in_that_figure_by_how_long_it_was_in_force():
    ts = pd.DatetimeIndex(["2026-07-01 18:00:15", "2026-07-01 18:45:15", "2026-07-01 18:55:15"], tz="UTC")
    until = pd.DatetimeIndex(["2026-07-01 18:45:15", "2026-07-01 18:55:15", "2026-07-01 19:00:15"], tz="UTC")
    fits = forward_only("ercot", ts, "LZ_WEST", [10.0, 100.0, 40.0], until)
    got = cs.stored_prediction(fits, pd.DataFrame({"ts_utc": [pd.Timestamp("2026-07-01 18:00", tz="UTC")], "zone": "LZ_WEST"}))
    assert got.item() == pytest.approx((10 * 45 * 60 + 100 * 10 * 60 + 40 * 285) / 3600)


def test_the_audit_counts_location_years_where_the_forward_fit_wins():
    rows = [("main", "2021", "A", .9), ("forward", "2021", "A", .95), ("main", "2022", "A", .9), ("forward", "2022", "A", .5),
            ("main", "2022 on", "A", .1), ("forward", "2022 on", "A", .9), ("main", "2022", "all", .1), ("forward", "2022", "all", .9)]
    assert cs.audit(pd.DataFrame(rows, columns=["fit", "span", "zone", "r2"])) == (1, 2)


# --- the key --------------------------------------------------------------------------------

def test_an_entry_is_matched_to_the_largest_event_in_its_area_and_dates():
    s = study([("2024-07-15 17:00", "N.Y.C.", 300), ("2024-07-16 17:00", "N.Y.C.", 900), ("2024-07-16 18:00", "WEST", 5000),
               ("2024-07-18 17:00", "N.Y.C.", 4000)])
    got = cs.match(s, entry("2024-07-15", "2024-07-16", ("J",)))
    assert (got["event"], got["zone"]) == ("nyiso-20240716-17", "N.Y.C.")


def test_the_place_compared_is_the_one_in_the_area_and_not_the_headline():
    """Long Island is the event's headline. The monitor wrote about the city, so the city is compared."""
    s = study([("2024-07-15 17:00", "LONGIL", 2000), ("2024-07-15 17:00", "N.Y.C.", 400), ("2024-07-15 17:00", "WEST", 900)])
    assert cs.match(s, entry("2024-07-15", "2024-07-15", ("J",)))["zone"] == "N.Y.C."
    assert cs.match(s, entry("2024-07-15", "2024-07-15", ("A", "J")))["zone"] == "WEST"


def test_an_entry_with_no_spike_has_no_match():
    s = study([("2024-07-15 17:00", "N.Y.C.", 300)])
    assert cs.match(s, entry("2024-07-16", "2024-07-17", ("J",))) is None
    assert cs.match(s, entry("2024-07-15", "2024-07-15", ("K",))) is None


def test_dates_are_the_markets_own_days():
    s = study([("2024-07-15 23:00", "N.Y.C.", 300)])          # July 16 in UTC
    assert cs.match(s, entry("2024-07-15", "2024-07-15", ("J",))) is not None
    assert cs.match(s, entry("2024-07-16", "2024-07-16", ("J",))) is None


def test_lines_are_compared_by_the_names_the_path_list_uses():
    answer = {"passes": True, "entries": [
        {"lines": ["LEEDS 345 N.SCTLND 345 1 | 25098"], "contingencies": ["BASE CASE"], "clear": True},
        {"lines": ["STUB 69 END 69 1 | 7"], "contingencies": ["BASE CASE"], "clear": False}]}
    assert cs.named_lines("nyiso", answer) == [["LEEDS 345 N.SCTLND 345 1"]]
    spp = {"passes": True, "entries": [{"lines": ["A - B 161"], "contingencies": ["RUSERUANOFTS: LOSS OF X"], "clear": True}]}
    assert cs.named_lines("spp", spp) == [["RUSERUANOFTS"]]
    west = {"passes": True, "entries": [{"lines": ["24016_BARRE _230_24154_VILLA PK_230_BR_1 _1"], "contingencies": ["Base Case"], "clear": True}]}
    assert cs.named_lines("caiso", west) == [["24016_BARRE _230_24154_VILLA PK_230_BR_1 _1"]]
    assert cs.named_lines("nyiso", {**answer, "passes": False}) == [] and cs.named_lines("nyiso", None) == []


def test_the_largest_line_is_read_even_when_the_bar_forbids_naming_it():
    answer = {"passes": False, "entries": [{"lines": ["BUCHAN_S 345 LOVETT 345 1 | 25185"], "contingencies": ["TSA"], "clear": False}]}
    assert cs.named_lines("nyiso", answer) == [] and cs.largest_line("nyiso", answer) == ["BUCHAN_S 345 LOVETT 345 1"]
    assert cs.largest_line("nyiso", None) == [] and cs.largest_line("nyiso", {"passes": False, "entries": []}) == []


def test_the_scores_count_only_scored_entries_with_a_spike():
    row = lambda use, event, theirs, ours, path=(), on=None, largest=None, drivers=(), seen=(): {
        "use": use, "event": event, "their_kind": theirs, "our_kind": ours, "path": list(path), "on_path": on, "top_on_path": on,
        "largest_on_path": largest, "drivers": list(drivers), "seen": list(seen)}
    t = cs.tally(pd.DataFrame([
        row("scored", "a", "local", "local", ["P"], True, True, ["low_imports"], ["low_imports"]),
        row("scored", "b", "market-wide", "local", ["P"], None, True, ["low_imports", "reserves_short"], ["reserves_short"]),
        row("scored", "c", "market-wide", "both"), row("scored", None, "market-wide", None),
        row("worked example", "d", "both", "both"), row("day-ahead only", "e", "local", "local")]))
    assert (t["entries"], t["scored"], t["with_spike"], t["agree"], t["opposite"]) == (6, 4, 3, 1, 1)
    assert (t["common"], t["common_kind"]) == (2, "market-wide")
    assert (t["paths"], t["answered"], t["on_path"], t["largest_on_path"]) == (2, 1, 1, 2)
    assert (t["drivers"], t["drivers_seen"], t["by_driver"]) == (3, 2, {"low_imports": (1, 2), "reserves_short": (1, 1)})


def test_only_an_entry_about_the_whole_market_is_compared_at_the_typical_location():
    row = lambda entry, use, event, theirs, ours: {"entry": entry, "use": use, "event": event, "their_kind": theirs, "our_kind": ours}      # noqa: E731
    table = pd.DataFrame([
        row("w1", "scored", "a", "market-wide", "both"),           # agrees the second time only
        row("w2", "scored", "b", "market-wide", "market-wide"),    # agrees both times
        row("w3", "scored", "c", "both", "both"),                  # agrees the first time only
        row("k1", "scored", "a", "market-wide", "both"),           # the same event, and a report about one zone: stays as it was
        row("k2", "scored", "b", "local", "local"),
        row("w4", "scored", None, "market-wide", None),            # no spike
        row("w5", "worked example", "a", "market-wide", "both")])
    typical = pd.DataFrame({"event": ["a", "b", "c"], "kind": ["market-wide", "market-wide", "local"]})
    t = cs.tally_typical(table, typical, {"w1", "w2", "w3", "w4", "w5"})
    assert t == {"whole": 3, "whole_agree": 2, "whole_typical": 2, "rest": 2, "rest_agree": 1, "typical_agree": 3}
    assert cs.typical_kind(table, typical, {"w1", "w2", "w3", "w4", "w5"}).tolist()[:5] == ["market-wide", "market-wide", "local", "both", "local"]


def test_a_step_the_operator_took_in_part_of_the_market_can_count_as_that_areas_own():
    """The key's rule counts every such step as a cause for the whole market. Changing that after the results would
    change the score, so the other count is only printed next to it."""
    rows = [("call", "local", "e1", "scored"), ("call_and_line", "local", "e2", "scored"), ("call_everywhere", "local", "e3", "scored"),
            ("heat_and_line", "local", "e4", "scored"), ("not_scored", "local", "e5", "day-ahead only"), ("no_spike", None, None, "scored")]
    table = pd.DataFrame(rows, columns=["entry", "our_kind", "event", "use"])
    reasons = {"call": ("operator_action",), "call_and_line": ("line_outages", "operator_action"), "call_everywhere": ("operator_action",),
               "heat_and_line": ("high_demand", "line_outages", "operator_action"), "not_scored": ("operator_action",), "no_spike": ("operator_action",)}
    assert cs.by_area(table, reasons, {"call_everywhere"}) == 2


@pytest.mark.parametrize("reason,seen", [("thunderstorm_alert", False), ("operator_action", True), ("reserves_short", False),
                                         ("high_demand", None), ("plant_outages", None)])
def test_a_driver_in_the_log_needs_an_entry_of_its_own_kind(reason, seen):
    """New York publishes nothing on plant outages, and no check can see high demand."""
    s = study([("2024-07-15 17:00", "N.Y.C.", 300)], log=[("2024-07-15 14:00", "demand response")])
    a = {"peak_utc": utc("2024-07-15 17:00"), "peak5_utc": None}
    assert cs.driver_seen(s, reason, a) is seen


def test_every_reason_in_the_key_has_a_check_or_is_known_to_have_none():
    from ppf import monitors
    assert set(cs.DRIVERS) | {"high_demand", "fuel_cost", "line_limits"} == monitors.ON_THE_MARKET | monitors.ON_AN_AREA
    assert set().union(*cs.LOGGED["nyiso"].values()) <= set(checks.LOG)
    assert set().union(*cs.LOGGED["caiso"].values()) <= set(caiso_causes.notices()["kind"])


@pytest.mark.parametrize("zone,hour,seen", [("SP-15", 17, True), ("NP-15", 17, False), ("SP-15", 12, False)])
def test_a_step_by_californias_operator_needs_a_notice_that_brings_one_in(zone, hour, seen):
    """The Flex Alert covers the whole ISO and asks the public to save power, which is not a step by the operator."""
    at = lambda h: utc(f"2022-09-06 {h}:00", "America/Los_Angeles")                  # noqa: E731
    notices = pd.DataFrame({"ts_utc": [at(16), at(16)], "end_utc": [at(21), at(21)], "kind": ["EEA 2", "Flex Alert"],
                            "zones": [("SP-15",), ("NP-15", "ZP-26", "SP-15")]})
    stamps = pd.date_range("2022-08-01", "2022-09-10", freq="h", tz="UTC")
    table = pd.DataFrame({"ts_utc": stamps, "held": 5.0, "demand_miss": 0.0, "renewable_miss": 0.0, "plants_out": 1.0, "imports": 2.0})
    s = SimpleNamespace(market="caiso", conditions=checks.Conditions("caiso", table, notices))
    a = {"zone": zone, "peak_utc": at(hour), "peak5_utc": None}
    assert cs.driver_seen(s, "operator_action", a) is seen
    assert cs.driver_seen(s, "reserves_short", a) is False                              # reserves held stand in for their price
    assert [cs.driver_seen(s, r, a) for r in ("ramp_short", "local_shortage", "thunderstorm_alert", "line_outages")] == [None] * 4


# --- days before the window -----------------------------------------------------------------

def test_spikes_before_the_window_are_found_with_the_studys_rule():
    ts = pd.date_range("2020-10-01", "2021-01-02 23:00", freq="h", tz="America/New_York").tz_convert("UTC")
    local = ts.tz_convert("America/New_York").tz_localize(None)
    parts = pd.DataFrame({"zone": "WEST", "ts_utc": ts, "local_date": local.normalize(), "price": 30.0})
    parts.loc[local == "2020-12-15 18:00", "price"] = 250.0
    parts.loc[local == "2020-12-16 18:00", "price"] = 199.0
    parts.loc[local == "2021-01-01 18:00", "price"] = 900.0
    assert cs.early_spike_days(parts, pd.Timestamp("2021-01-01")) == {pd.Timestamp("2020-12-15")}


def test_the_worked_examples_are_marked():
    assert cs.worked("nyiso", utc("2025-06-24 17:00")) and not cs.worked("nyiso", utc("2025-06-26 00:30"))
    assert cs.worked("spp", utc("2026-12-13 20:00", "America/Chicago"))
    assert not cs.worked("caiso", utc("2026-12-13 20:00", "America/Los_Angeles"))       # California has none


# --- limits at California's ties ------------------------------------------------------------

def lined_study(second_zone=None):
    """One event of two hours on Long Island, with fits made from two months of made-up line costs. In the first hour the cable carries
    the charge. The second hour has the highest price and nothing local in it."""
    rng = np.random.default_rng(5)
    ts = pd.date_range("2024-06-10", periods=60 * 288, freq="5min", tz="America/New_York").tz_convert("UTC")
    names = ["CABLE | 1 | BASE CASE", "FEEDER | 2 | BASE CASE"]
    cost = pd.DataFrame(rng.exponential(60, (len(ts), 2)) * (rng.random((len(ts), 2)) < 0.3), index=ts, columns=names)
    first, second = utc("2024-07-15 17:00"), utc("2024-07-15 18:00")
    cost.loc[ts.floor("h") == first] = np.column_stack([1000 + 100 * rng.random(12), np.full(12, 100.0)])
    cost.loc[ts.floor("h") == second] = 0.0
    y = pd.DataFrame({"LONGIL": cost @ [0.9, 0.5]}, index=ts)
    long = cost.rename_axis("stamp").reset_index().melt(id_vars="stamp", var_name="constraint", value_name="cost")
    p = weights.build_panel(y, long[long["cost"] != 0], pd.Series(ts.tz_convert("America/New_York").tz_localize(None).normalize(), index=ts))
    fits = causes.Fits("nyiso", p, 5, {k: weights.predictions(p, 5, k) for k in ("main", "week")}, per_hour=12)
    s = study([("2024-07-15 17:00", "LONGIL", 1100), ("2024-07-15 18:00", "LONGIL", 1500)])
    s.parts["congestion"] = [float(y.loc[ts.floor("h") == first, "LONGIL"].mean()), 0.0]
    s.parts["shared"] = s.parts["energy"] = [1100 - s.parts["congestion"].iloc[0], 1500.0]
    return s, fits


def test_an_event_keeps_what_its_highest_hour_alone_looked_like():
    s, fits = lined_study()
    events, lines, _, _ = cs.listed(s, fits, resamples=100, log=lambda *_: None)
    e, top = events.iloc[0], lines.iloc[0]
    assert e["kind"] == "both" and e["peak_utc"] == utc("2024-07-15 18:00")
    assert e["peak_kind"] == "market-wide" and e["peak_share"] == pytest.approx(0) and e["peak_congestion"] == 0
    assert top["lines"] == ["CABLE | 1"] and top["peak"] == 0 and top["lead"] == 1 and top["days"] == e["window_days"] > 40


def test_the_second_reading_is_kept_for_every_event_with_a_local_part():
    s, fits = lined_study()
    second = cs.listed(s, fits, resamples=100, log=lambda *_: None)[3]
    assert second["event"].tolist() == ["nyiso-20240715-17"] and bool(second["settled"].iloc[0]) and second["lines"].iloc[0] == ["CABLE | 1", "FEEDER | 2"]
    assert sum(second["dollars"].iloc[0]) == pytest.approx(second["charge"].iloc[0]) and list(second["read"].iloc[0]) == [True, True]
    s.market = "spp"                                              # hourly costs are too few to read a weight from
    assert cs.second_reading(s, fits, "LONGIL", pd.DatetimeIndex([utc("2024-07-15 17:00")])) is None


def test_limits_at_the_ties_are_listed_for_the_events_own_hours_the_costliest_first():
    five = lambda h, n: utc(f"2022-09-06 {h}:00", "America/Los_Angeles") + n * pd.Timedelta(minutes=5)       # noqa: E731
    ties = pd.DataFrame([(five(17, 0), "MALIN500_ISL import", -5.0), (five(17, 1), "MALIN500_ISL import", -7.0), (five(17, 0), "PALOVRDE_ITC import", -40.0),
                         (five(19, 0), "PARKER_ITC export", 900.0)], columns=["ts_utc", "line", "cost"])
    got = cs.at_the_ties(ties, pd.DatetimeIndex([five(17, 0), five(18, 0)]))
    assert got == ["PALOVRDE_ITC import", "MALIN500_ISL import"]
    assert cs.at_the_ties(None, pd.DatetimeIndex([five(17, 0)])) == []
