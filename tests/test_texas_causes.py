"""An answer for Texas: its kinds, its lines by dispatch run, its checks and its monitor."""
import numpy as np
import pandas as pd
import pytest

from ppf import causes, causes_report as cr, causes_study as cs, checks, clean, compare, monitors, weights

utc = lambda s: pd.Timestamp(s, tz="UTC")


def study(rows):
    """(local hour, zone, price, local part) rows as a Texas study. The usual price is $30, all of it shared."""
    hours = pd.DataFrame([{"zone": z, "ts_utc": pd.Timestamp(t, tz="America/Chicago").tz_convert("UTC"), "rt": float(p), "baseline": 30.0,
                           "rt_spike": True} for t, z, p, _ in rows])
    found = causes.find("ercot", hours)
    local = np.array([float(x) for *_, x in rows])
    parts = pd.DataFrame({"zone": hours["zone"], "ts_utc": hours["ts_utc"], "price": hours["rt"], "losses": 0.0, "congestion": local,
                          "shared": hours["rt"] - local, "energy": hours["rt"] - local, "usual_shared": 30.0, "usual_congestion": 0.0})
    stamps = pd.date_range("2024-05-01", "2024-08-01", freq="h", tz="UTC").as_unit("ns")
    table = pd.DataFrame({"ts_utc": stamps, "reserve": 5.0, "demand_miss": 0.0, "renewable_miss": 0.0, "plants_out": 9000.0, "imports": 100.0})
    steps = pd.DataFrame({"ts_utc": [utc("2024-07-15 20:00")], "kind": ["demand response"], "message": ["900 MW"]})
    return cs.Study("ercot", found, parts, causes.split(found.hours, parts, "run").set_index("run"), set(), checks.Conditions("ercot", table, steps), None)


ROWS = [("2024-07-15 17:00", "LZ_WEST", 900, 850), ("2024-07-16 17:00", "LZ_WEST", 800, 10)]
LINE = "PAWNEE_SPRUCE_1 PAWNEE 345 CALAVERS 345"


def fits(rows, holds: float = 1.0) -> causes.Fits:
    """Dispatch runs a quarter of an hour apart in which one limit sets what each place pays above the system price: half its
    cost in the west and a hundredth of it in Houston. In the hours of `rows` it sets `holds` of what the west pays."""
    at = pd.date_range("2024-05-20", "2024-08-31", freq="15min", tz="America/Chicago", inclusive="left").tz_convert("UTC").as_unit("ns")
    cost = pd.Series(np.random.default_rng(3).uniform(5, 60, len(at)), at)
    paid = pd.DataFrame({"LZ_WEST": 0.5 * cost, "LZ_HOUSTON": 0.01 * cost})
    for t, zone, _, local in rows:
        if zone == "LZ_WEST":
            hour = at.floor("h") == pd.Timestamp(t, tz="America/Chicago").tz_convert("UTC")
            paid.loc[hour, "LZ_WEST"] = local * np.array([0.8, 1.2, 0.9, 1.1])
            cost[hour] = holds * paid.loc[hour, "LZ_WEST"] / 0.5
    panel = weights.build_panel(paid.assign(until_utc=at + pd.Timedelta(minutes=15)), pd.DataFrame({"stamp": at, "constraint": f"{LINE} | DELMSAN5", "cost": cost.to_numpy()}),
                                clean.local_parts(at.to_series(), "America/Chicago")["local_date"])
    return causes.Fits("ercot", panel, 1.0, {k: weights.predictions(panel, 1.0, k) for k in ("main", "week")}, cs.PER_HOUR["ercot"])


def test_a_local_event_in_texas_gets_its_line_and_a_market_wide_one_needs_none():
    events, lines, seen, second = cs.listed(study(ROWS), fits(ROWS), resamples=100, log=lambda *_: None)
    assert events["kind"].tolist() == ["local", "market-wide"] and events["verdict"].tolist() == ["firm", "no line needed"]
    line, = lines.itertuples()
    assert line.lines == [LINE] and line.dollars == pytest.approx(850, rel=0.01) and line.contingencies == ["DELMSAN5"]
    assert second["settled"].tolist() == [True] and second["lines"].tolist() == [[LINE]]          # with one limit at a time its weight can be read off the prices
    assert seen.loc[seen["check"] == "log", "seen"].tolist() == [True, False]


def test_an_event_in_texas_whose_lines_miss_the_charge_is_not_explained():
    events, _, _, second = cs.listed(study(ROWS), fits(ROWS, holds=0.6), resamples=100, log=lambda *_: None)
    assert events["verdict"].iloc[0] == "not explained" and events["fails"].iloc[0] == "close"
    assert events["unexplained"].iloc[0] == pytest.approx(0.4 * 850, rel=0.02) and not second["settled"].iloc[0]


def test_an_event_is_explained_over_every_spike_hour_of_its_main_location():
    """The west spikes twice, and Houston keeps the event going in between."""
    rows = [("2024-07-15 12:00", "LZ_WEST", 900, 850)] + [(f"2024-07-15 {h}:00", "LZ_HOUSTON", 210, 5) for h in range(12, 18)] + [("2024-07-15 17:00", "LZ_WEST", 700, 400)]
    events, _, _, _ = cs.listed(study(rows), fits(rows), resamples=100, log=lambda *_: None)
    assert events[["zone", "hours", "size", "peak"]].iloc[0].tolist() == ["LZ_WEST", 2, 1540.0, 900.0]
    assert events["congestion"].item() == 1250.0 and events["local_share"].item() == pytest.approx(1250 / 1540)


@pytest.mark.parametrize("paths,on", [({"Pawnee to Calaveras 345 kV Line": {"PAWNEE_SPRUCE_1"}}, True), ({"Pawnee to Calaveras 345 kV Line": {"CKT_3132_1"}}, False), ({}, None)])
def test_the_monitors_line_is_matched_by_ercots_name_for_it(monkeypatch, paths, on):
    key = pd.DataFrame([{"entry": "ercot-20240715-LZ_WEST", "first_day": pd.Timestamp("2024-07-15"), "last_day": pd.Timestamp("2024-07-15"),
                         "zones": ("LZ_WEST",), "reasons": ("line_limits", "operator_action", "ramp_short"), "kind": "both",
                         "at_limit": ("Pawnee to Calaveras 345 kV Line",), "pages": ("TX-2024-annual p9",), "use": "scored"}])
    monkeypatch.setattr(cs.monitors, "key", lambda market: key)
    monkeypatch.setattr(cs.monitors, "paths", lambda market: paths)
    got = cs.against_monitor(study(ROWS), fits(ROWS), resamples=100).iloc[0]
    assert got["our_kind"] == "local" and got["verdict"] == "firm" and got["named"] == got["largest"] == ["PAWNEE_SPRUCE_1"]
    assert got["path"] == ["Pawnee to Calaveras 345 kV Line"] and all((None if got[k] is None else bool(got[k])) is on for k in ("on_path", "largest_on_path"))
    assert got["drivers"] == ["operator_action"] and got["seen"] == ["operator_action"]         # nothing in Texas's files shows short ramping


def test_explaining_texas_also_checks_the_runs_the_daily_job_saves(monkeypatch):
    wrote, replayed = {}, []
    monkeypatch.setattr(cs.store, "write_table", lambda name, table: wrote.setdefault(name, len(table)))
    monkeypatch.setattr(cs, "daily", lambda got, *a: replayed.append(got.market))
    monkeypatch.setattr(cs, "saved_inputs", lambda: ("the saved days",))
    monkeypatch.setattr(cs, "saved_runs", lambda *a: a)
    monkeypatch.setattr(cs, "load", lambda market: study(ROWS))
    monkeypatch.setattr(cs, "fitted", lambda market, log: fits(ROWS))
    monkeypatch.setattr(cs, "against_monitor", lambda *a, **k: pd.DataFrame({"entry": []}))
    cs.explain("ercot", resamples=100, log=lambda *_: None)
    assert set(wrote) == {f"causes_ercot_{n}" for n in ("events", "lines", "second", "checks", "all", "rates", "monitor", "saved")} and wrote["causes_ercot_events"] == 2
    assert replayed == ["ercot"]


# --- what the pages are given -----------------------------------------------------------------

def event(**change):
    at = pd.Timestamp("2024-07-15T22:00Z")
    base = dict(event="ercot-20240715-17", rank=4, zone="LZ_WEST", start_utc=at, end_utc=at + pd.Timedelta(hours=2), size=1700.0, hours=2, peak=900.0,
                peak_utc=at, usual=30.0, locations=2, local_share=0.95, shared_above=80.0, congestion_above=1620.0, peak5=None, peak5_utc=None,
                kind="local", kind_thirds="local", q2_class="congestion-led", verdict="not explained", worked=False, fails="fit", week_fails="fit", congestion=1625.0,
                predicted=1500.0, unexplained=125.0, r2=0.31, share_paired=1.0, actual_paired=1625.0, week_predicted=1400.0, week_r2=0.2,
                peak_share=0.96, peak_kind="local")
    return {**base, **change}


SEEN = pd.DataFrame([("reserves", True, 210.0, 12.0, []), ("log", True, np.nan, np.nan, ["2024-07-15T21:00:00Z demand response"] * 3)],
                    columns=["check", "seen", "value", "line", "detail"])


LISTED = pd.DataFrame([{"event": "ercot-20240715-17", "order": 1, "lines": [LINE], "contingencies": ["DELMSAN5"], "dollars": 1500.0, "low": 1400.0, "high": 1600.0,
                        "clear": True, "days": 20, "lead": 1.0, "peak": 850.0, "peak_low": 800.0, "peak_high": 900.0, "rare": False}])


def test_a_card_in_texas_gives_the_line_by_its_two_ends():
    e = next(pd.DataFrame([event()]).itertuples())
    numbers, words = cr.card("ercot", e, LISTED, SEEN, (0.9, "local"))
    text = {name: said for name, _, said, _ in numbers}
    assert text["congestion"] == "$1,625" and text["typical_share"] == "90%" and text["l1.dollars"] == "$1,500" and text["r2"] == "0.31"
    assert words["lines"] == [{"id": "l1", "name": cr.slug(LINE), "plain": "a line into San Antonio from the southeast", "label": "Pawnee to Calaveras, 345 kV"}]
    assert words["verdict"] == "not explained" and words["fails"] == ["fit"] and words["log"] == ["demand response"]
    notes = {name: note for name, _, _, note in numbers}
    assert "ERCOT adds" in notes["shared_above"] and "losses" not in notes["shared_above"]
    assert notes["reserves.value"].startswith("price of reserves")


def test_two_limits_that_cannot_be_told_apart_are_both_named():
    e = next(pd.DataFrame([event()]).itertuples())
    both = LISTED.assign(lines=[["N_TO_H", "STPWAP39_1 STP 345 WAP 345"]])
    line = cr.card("ercot", e, both, SEEN, (0.9, "local"))[1]["lines"][0]
    assert line["pair"] and line["label"] == "North to Houston, a limit on a group of lines and South Texas Project to W.A. Parish, 345 kV"
    assert line["plain"] == "the limit on power flowing into Houston from the north and a line from the South Texas nuclear plant toward Houston"
    assert "pair" not in cr.card("ercot", e, LISTED, SEEN, (0.9, "local"))[1]["lines"][0]
    half = cr.card("ercot", e, LISTED.assign(lines=[["N_TO_H", "X_1 NOWHERE 138 NOPLACE 138"]]), SEEN, (0.9, "local"))[1]["lines"][0]
    assert half["plain"] == ""                                 # one half in plain words would read as if it were the whole answer


@pytest.mark.parametrize("zone,where,city", [("HB_WEST", "at the West Hub", None), ("HB_PAN", "at the Panhandle Hub", None), ("LZ_WEST", "in the West zone", None),
                                             ("LZ_HOUSTON", "in the Houston zone", None), ("LZ_AEN", "in Austin Energy's zone", None),
                                             ("LZ_CPS", "in CPS Energy's zone", "San Antonio"), ("LZ_LCRA", "in LCRA's zone", "central Texas"),
                                             ("LZ_RAYBN", "in Rayburn's zone", "northeast Texas")])
def test_a_texas_location_reads_as_a_place(zone, where, city):
    words = cr.whereabouts("ercot", zone)
    assert words["where"] == where and words["city"] == city
    assert not city or city not in words["place"]                      # the page prints the city after the name, once


def test_a_card_gives_what_ercot_added_and_leaves_out_a_charge_that_had_ended():
    e = next(pd.DataFrame([event()]).itertuples())
    said = lambda added: {name: text for name, _, text, _ in cr.card("ercot", e, LISTED, SEEN, (0.9, "local"), added=added)[0]}      # noqa: E731
    before, after = said((4.36, 92.99)), said((np.nan, 261.0))
    assert before["reserve_charge"] == "$4" and before["reliability_charge"] == "$93"
    assert "reserve_charge" not in after and after["reliability_charge"] == "$261"
    assert not {"reserve_charge", "reliability_charge"} & set(said(None))


def test_what_ercot_added_is_summed_over_the_main_locations_spike_hours():
    s = study(ROWS)
    added = pd.DataFrame({"ts_utc": [utc("2024-07-15 21:00"), utc("2024-07-15 22:00"), utc("2024-07-16 22:00")], "reserve": [50.0, 7.0, np.nan], "reliability": [1.0, 2.0, 3.0]})
    got = causes.charges(s.events, added).set_index("event")
    assert got.loc["ercot-20240715-17"].tolist() == [7.0, 2.0]           # 5 p.m. in Texas is 22:00 UTC, and the hour before had no spike
    assert np.isnan(got.loc["ercot-20240716-17", "reserve"]) and got.loc["ercot-20240716-17", "reliability"] == 3.0


def test_the_reserve_charge_is_counted_by_period_and_the_storm_and_the_new_market_are_in_none():
    made = [("ercot-20210212-09", 1000.0, 900.0), ("ercot-20210413-14", 1000.0, 80.0), ("ercot-20220101-11", 1000.0, 300.0), ("ercot-20221231-11", 3000.0, 100.0),
            ("ercot-20230101-14", 1000.0, 20.0), ("ercot-20230609-14", 1000.0, 0.0), ("ercot-20230610-14", 2000.0, 10.0), ("ercot-20231130-14", 1000.0, 50.0),
            ("ercot-20231201-14", 1000.0, 40.0), ("ercot-20251204-14", 1000.0, 0.0), ("ercot-20251205-14", 1000.0, np.nan)]
    events = pd.DataFrame(made, columns=["event", "shared_above", "reserve"])
    got = {}
    cr.charge_numbers(lambda name, value, note, text=None: got.setdefault(name, value), events.drop(columns="reserve"), events[["event", "reserve"]])
    share = {name: (got[f"charge.{name}.n"], got[f"charge.{name}.share"]) for name in cr.CHARGE_PERIODS}
    assert share == {"2021": (1, 0.08), "2022": (2, 0.1), "early_2023": (2, 0.01), "new": (2, 0.02), "later": (2, 0.02)}
    assert got["charge.new.most"] == 0.05 and got["charge.2022.most"] == 0.3


def test_the_part_of_2022s_charge_in_the_months_the_monitor_calls_short():
    """Its report puts the charges of February and July 2022 mainly down to shortages, and the other months' to a change in the charge."""
    made = [("ercot-20210413-14", 500.0), ("ercot-20220223-21", 300.0), ("ercot-20220509-11", 100.0), ("ercot-20220713-11", 450.0), ("ercot-20221222-17", 150.0),
            ("ercot-20230205-11", 700.0), ("ercot-20230715-11", 900.0), ("ercot-20240715-11", 80.0)]
    events = pd.DataFrame({"event": [e for e, _ in made], "shared_above": 1000.0})
    got = {}
    cr.charge_numbers(lambda name, value, note, text=None: got.setdefault(name, value), events, pd.DataFrame(made, columns=["event", "reserve"]))
    assert got["charge.2022.short"] == 0.75


def test_the_share_of_line_costs_that_are_at_ercots_cap():
    at = [utc("2024-07-15 22:00"), utc("2024-07-15 22:05"), utc("2024-07-15 22:10"), utc("2026-12-02 22:00")]
    lines, got = pd.DataFrame({"run_utc": at, "cost": [3499.9999, 100.0, 400.0, 5251.0], "cap": [3500.0, 3500.0, 4500.0, 5251.0]}), {}
    cr.limit_cap_numbers(lambda name, value, note, text=None: got.setdefault(name, value), lines)            # the last one is after the window
    assert got == {"capped.rows": pytest.approx(1 / 3), "capped.dollars": pytest.approx(0.875), "capped.most": pytest.approx(3500.0)}


def test_the_share_of_californias_line_costs_that_a_rule_sets():
    """A line over its limit costs what the cap on offers is: $1,000, or $2,000 on days when the higher cap applies."""
    at = [utc("2022-09-06 22:00"), utc("2022-09-06 22:05"), utc("2022-09-06 22:10"), utc("2022-09-06 22:15"), utc("2026-12-02 22:00")]
    lines, got = pd.DataFrame({"ts_utc": at, "constraint": "A | B", "cost": [1000.0, -2000.0, 999.98, 1000.02, 1000.0]}), {}
    cr.relaxed_numbers(lambda name, value, note, text=None: got.setdefault(name, value), lines)              # the last one is after the window
    assert got == {"capped.usual": 1000.0, "capped.higher": 2000.0, "capped.rows": 0.5, "capped.dollars": pytest.approx(0.6)}


def test_the_charge_from_the_runs_is_set_against_the_settled_one_hour_by_hour():
    """A run counts for as long as it was in force. The archive holds a run every five minutes or less, and the settled price is by the quarter hour."""
    at = pd.DatetimeIndex([utc("2024-07-15 22:00"), utc("2024-07-15 22:30"), utc("2024-07-15 23:00"), utc("2024-07-15 23:15")])
    runs = pd.DataFrame({"ts_utc": at, "LZ_WEST": [10.0, 30.0, 5.0, 5.0], "LZ_HOUSTON": 0.0, "until_utc": at + pd.Timedelta(minutes=5)})
    parts = pd.DataFrame({"zone": ["LZ_WEST", "LZ_HOUSTON", "LZ_WEST", "LZ_WEST"], "ts_utc": [at[0], at[0], at[2], utc("2024-07-16 05:00")], "congestion": [20.01, 0.0, 5.0, 1.0]})
    got = cs.runs_and_settled(runs, parts).sort_values("zone")
    assert got["zone"].tolist() == ["LZ_HOUSTON", "LZ_WEST"] and (got["ts_utc"] == at[0]).all()          # the next hour is short of quarters, and the last has no run
    assert got["runs"].tolist() == [0.0, 20.0] and got["congestion"].tolist() == [0.0, 20.01]


def test_the_saved_runs_are_set_against_the_settled_price_and_the_yearly_files():
    ts = [utc("2026-12-23 06:00"), utc("2026-12-23 07:00")]
    runs = pd.DataFrame({"zone": "LZ_WEST", "ts_utc": ts, "energy": 20.0, "congestion": [5.0, 7.0]})
    settled = pd.DataFrame({"zone": "LZ_WEST", "ts_utc": ts, "rt": [25.01, 40.0], "da": 1.0})
    shared = pd.DataFrame({"ts_utc": pd.date_range(ts[0], periods=7, freq="15min"), "shared": [20.0, 20.0, 20.0, 20.0, 33.0, 33.0, 33.0]})
    got = cs.saved_runs(runs, settled, shared)
    assert got["ts_utc"].tolist() == ts[:1]                              # the second hour is short a quarter
    assert got["congestion"].tolist() == [5.0] and got["settled"].round(6).tolist() == [5.01]


def stored(monkeypatch):
    """The tables on Texas's prices that the other markets don't have, made up. What is registered for its lines is as for them."""
    monkeypatch.setattr(cr, "lines_named", lambda add, market, needs: [LINE])
    monkeypatch.setattr(cr, "fit_numbers", lambda add, market: add("fit.penalty", 5, "asked for"))
    events = pd.DataFrame([event(), event(event="ercot-20240716-17", rank=5, kind="market-wide", kind_thirds="market-wide", verdict="no line needed", size=900.0)])
    everything = pd.DataFrame({"event": ["a", "b", "c"], "kind": ["local", "market-wide", "market-wide"]})
    rates = pd.DataFrame([{"key": "log", "event_seen": 1, "event_n": 2, "ordinary_seen": 3, "ordinary_n": 100}])
    level = pd.DataFrame({"ts_utc": pd.to_datetime(["2021-06-01", "2021-06-02", "2021-06-03", "2026-12-20"], utc=True), "left": [0.0, 0.01, 3.0, 9.0]})
    parts = pd.DataFrame({"ts_utc": pd.to_datetime(["2021-06-01", "2020-11-01"], utc=True)})
    monkeypatch.setattr(cs, "runs_and_settled", lambda runs, settled: pd.DataFrame({"ts_utc": pd.to_datetime(["2021-06-01"] * 4 + ["2020-11-01"], utc=True),
                                                                                    "runs": [1.0, 2.0, 3.0, 4.0, 5.0], "congestion": [1.0, 2.01, 3.0, 9.0, 9.0]}))
    saved = pd.DataFrame({"congestion": [5.0, 6.0, 7.0, 8.0], "settled": [5.01, 6.0, 7.5, 8.0]})
    added = pd.DataFrame({"ts_utc": pd.to_datetime(["2020-12-31 00:00", "2021-06-01 00:00", "2022-06-01 00:00", "2022-06-02 00:00", "2025-12-05 06:00"], utc=True), "reserve": [5.0, 0.0, 0.009, 0.01, np.nan]})
    tables = {"events": events, "all": everything, "rates": rates, "level": level, "parts": parts, "saved": saved, "added": added, "congestion": None,
              "conditions": pd.DataFrame({"ts_utc": pd.to_datetime(["2024-09-25 04:00", "2024-09-25 05:00", "2024-09-25 06:00"], utc=True), "renewable_miss": [np.nan, -50.0, 20.0]})}
    monkeypatch.setattr(cr.store, "read_table", lambda name: tables[name.removeprefix("causes_ercot_")])


def test_texas_also_registers_how_good_the_split_of_its_prices_is(monkeypatch):
    stored(monkeypatch)
    got = {}
    least = pd.DataFrame({"event": ["ercot-20240715-17", "ercot-20240716-17"], "gap_kind": ["local", "market-wide"]})
    one = pd.DataFrame({"event": ["ercot-20240715-17", "ercot-20240716-17"], "local": [0.75, 0.0], "both": [0.25, 0.0], "market-wide": [0.0, 1.0]})
    words = cr.overall(lambda name, value, note, text=None: got.setdefault(name, value), "ercot", None, least, one)
    assert got["list.gap.local"] == 1 and got["list.gap.both"] == 0
    assert (got["list.one.local"], got["list.one.both"], got["list.one.market-wide"]) == (0.75, 0.25, 1.0)
    assert got["list.needs"] == 1 and got["list.local"] == 1 and got["events.market-wide"] == 2 and got["checks.log.event_share"] == 0.5
    assert (got["saved.compared"], got["saved.close"], got["saved.most"]) == (4, 0.75, 0.5) and got["fit.penalty"] == 5
    assert got["split.hours"] == 1 and got["split.level"] == 3 and got["split.level_close"] == 2 / 3 and got["split.level_over"] == 1 and got["split.level_most"] == 3.0
    assert got["split.runs"] == 4 and got["split.runs_close"] == 0.75 and got["split.runs_missed"] == pytest.approx(5.01 / 15.01)
    assert got["split.runs_worst"] == "2021-06-01T00:00Z" and got["split.runs_worst_share"] == 1 and got["data.renewables_from"] == "2024-09-25"          # midnight in Texas
    assert got["charge.hours"] == 3 and got["charge.none"] == 2 / 3       # the hours of the window in which the charge existed, and those with less than a cent of it
    assert [x["label"] for x in words["lines"]] == ["Pawnee to Calaveras, 345 kV"] and words["checks"] == ["reserves", "demand", "renewables", "plants", "imports", "log"]


# --- the monitor on a whole month, and the February 2021 storm ----------------------------------

def passage(about="area", lines=(), zones=("HB_WEST", "LZ_WEST"), note="Outages in the west."):
    return {"report": "TX-2022-annual", "page": "85", "first_day": pd.Timestamp("2024-07-01"), "last_day": pd.Timestamp("2024-07-31"),
            "zones": zones, "about": about, "lines": lines, "note": note}


CITED = pd.DataFrame({"report": ["TX-2022-annual"], "monitor": ["Potomac Economics"], "title": ["2022 State of the Market Report"], "link": ["https://x/y.pdf"]}).set_index("report")


def spike(day, zone="LZ_WEST"):
    return pd.DataFrame({"zone": [zone], "ts_utc": [utc(day)]})


def test_a_passage_about_a_month_goes_to_the_events_in_its_area_and_month():
    table = pd.DataFrame([passage()])
    got = cr.passages("ercot", spike("2024-07-15 22:00"), table, CITED, "both")
    assert got == [{"note": "Outages in the west.", "source": "Potomac Economics, 2022 State of the Market Report", "page": 85, "link": "https://x/y.pdf#page=85", "about": "area", "same": False}]
    assert not cr.passages("ercot", spike("2024-07-15 22:00", "LZ_HOUSTON"), table, CITED, "both")
    assert cr.passages("ercot", spike("2024-08-01 04:00"), table, CITED, "local") == got                 # still July in Texas
    assert not cr.passages("ercot", spike("2024-08-01 05:00"), table, CITED, "both")


def test_a_market_wide_event_gets_passages_about_its_area_only_when_none_is_about_the_whole_market():
    area, wide = passage(), passage("market", zones=tuple(monitors.LOCATIONS["ercot"]), note="A hot month.")
    notes = lambda rows, kind: [x["note"] for x in cr.passages("ercot", spike("2024-07-15 22:00"), pd.DataFrame(rows), CITED, kind)]        # noqa: E731
    assert notes([area], "market-wide") == ["Outages in the west."]
    assert notes([area, wide], "market-wide") == ["A hot month."]
    assert notes([area, wide], "both") == ["Outages in the west.", "A hot month."]


def test_a_passage_that_names_the_line_with_the_most_dollars_is_marked():
    lines = pd.DataFrame({"event": ["a", "a", "a", "b"], "order": [0, 2, 1, 1], "rare": [True, False, False, False],
                          "lines": [["RARE_1 X 138 Y 138"], ["OTHER_1 X 138 Y 138"], ["N_TO_H", "STPWAP39_1 STP 345 WAP 345"], ["CKT_1 X 138 Y 138"]]})
    assert cr.top_names(lines, "a") == {"N_TO_H", "STPWAP39_1"} and cr.top_names(lines, "b") == {"CKT_1"} and cr.top_names(lines, "c") == set()
    table = pd.DataFrame([passage(lines=("STPWAP39_1", "DOWOAS18_A")), passage(lines=("OTHER_1",), note="Another line."), passage(note="No line.")])
    got = cr.passages("ercot", spike("2024-07-15 22:00"), table, CITED, "both", cr.top_names(lines, "a"))
    assert [x["same"] for x in got] == [True, False, False]
    assert not any(x["same"] for x in cr.passages("ercot", spike("2024-07-15 22:00"), table, CITED, "both"))


def test_the_reserve_charge_is_read_where_the_price_of_power_is_at_its_cap():
    """$9,000 through the storm of February 2021, $2,000 from March 3 to the end of that year, and $5,000 since. The charge itself
    ended on December 5, 2025."""
    quarters = pd.DataFrame([("2021-02-16 12:00", 8999.5, 0.4), ("2021-02-15 08:00", 5000.0, 300.0), ("2021-04-13 22:30", 2001.0, 0.0),
                             ("2021-04-13 22:15", 1990.98, 3.96), ("2022-07-13 20:00", 4999.2, 0.97),
                             ("2022-07-13 20:15", 4990.0, 12.0), ("2026-01-05 12:00", 5000.0, 0.0)], columns=["ts_utc", "energy", "reserve"])
    quarters["ts_utc"] = [utc(t) for t in quarters["ts_utc"]]
    got = {}
    cr.cap_numbers(lambda name, value, note, text=None: got.setdefault(name, value), quarters)
    assert got == {"charge.cap.n": 3, "charge.cap.most": 0.97}


def test_the_storm_is_split_where_the_last_cuts_to_customers_were_called_off():
    """The cuts ended just before midnight on February 17. The price stayed at the cap for a day and a half after that."""
    ts = pd.date_range("2021-02-17 22:00", "2021-02-18 03:00", freq="h", tz="America/Chicago").tz_convert("UTC")
    head = pd.DataFrame({"ts_utc": ts, "above": [100.0, 200.0, 300.0, 400.0, 500.0, 600.0]})
    added = pd.DataFrame({"ts_utc": ts, "reserve": 0.0, "reliability": [10.0, 20.0, 30.0, 40.0, 50.0, 60.0]})
    got = {}
    cr.storm_numbers(lambda name, value, note, text=None: got.setdefault(name, value), head, added, "2021-02-15T22:15:00-06:00", "2021-02-19T09:00:00-06:00")
    assert (got["storm.after.hours"], got["storm.after.size"], got["storm.after.reliability"]) == (4, 1800.0, 180.0)
    assert got["storm.after.share"] == pytest.approx(180 / 210)
    assert (got["storm.cap.during"], got["storm.cap.after"]) == (49.75, 33.0)


# --- what ERCOT's own report on a month names ----------------------------------------------------

def in_month(line, at="2023-08-11T20:00Z", kind="both", name="a", verdict="firm"):
    at = pd.Timestamp(at)
    return ({"event": name, "kind": kind, "verdict": verdict, "start_utc": at, "end_utc": at + pd.Timedelta(hours=1)},
            {"event": name, "order": 1, "lines": line if isinstance(line, list) else [line], "rare": False})


def test_a_line_is_compared_with_the_ones_ercots_report_for_its_month_names():
    events, lines = (pd.DataFrame(x) for x in zip(in_month("PAWNEE_SPRUCE_1 PAWNEE 345 CALAVERS 345", name="a"), in_month(["CKT_1 A 138 B 138", "235__A SJNSW 345 JEWET 345"], name="b"),
                                                  in_month("STPWAP39_1 STP 345 WAP 345", name="c"), in_month("PAWNEE_SPRUCE_1 PAWNEE 345 CALAVERS 345", name="d", kind="market-wide")))
    got = cr.ercot_months(events, lines)
    assert {k: v["same"] for k, v in got.items()} == {"a": True, "b": True, "c": False}          # any line of a pair counts, and a market-wide event has no line to compare
    assert [x["label"] for x in got["c"]["limits"]] == ["Pawnee to Calaveras, 345 kV", "St. Johns Switch to Jewett, 345 kV"]
    assert got["c"]["page"] == 9 and got["c"]["link"].endswith("August-2023.pdf")


def test_an_event_belongs_to_the_month_it_began_in_by_the_clock_in_texas():
    events, lines = (pd.DataFrame(x) for x in zip(in_month("6437__F SCRCV 138 KNAPP 138", at="2023-07-01T03:00Z"),))       # 10 p.m. on June 30
    assert cr.ercot_months(events, lines)["a"]["same"] is True


def test_a_month_that_was_not_read_is_an_error():
    events, lines = (pd.DataFrame(x) for x in zip(in_month("N_TO_H", at="2021-07-15T20:00Z"),))
    with pytest.raises(ValueError, match="2021-07"):
        cr.ercot_months(events, lines)


def test_the_costliest_limit_of_an_event_adds_up_its_cost_over_the_spike_hours():
    hours = pd.DataFrame({"event": "a", "ts_utc": pd.to_datetime(["2023-08-11T20:00Z", "2023-08-11T22:00Z"])})
    costs = pd.DataFrame([("2023-08-11T20:05Z", "X 1 | C1", 50.0), ("2023-08-11T20:10Z", "Y 2 | C1", -40.0), ("2023-08-11T22:55Z", "Y 2 | C2", -30.0),
                          ("2023-08-11T21:00Z", "X 1 | C1", 900.0)], columns=["ts_utc", "constraint", "cost"]).assign(ts_utc=lambda t: pd.to_datetime(t["ts_utc"]))
    assert cr.costliest(hours, costs) == {"a": "Y 2"}                    # 21:00 isn't a spike hour, and a limit counts under every outage it is set for


# --- hours the study holds at the wrong time ----------------------------------------------------

def test_putting_hours_right_is_the_same_as_having_read_them_right():
    """Rule H1's median looks back 30 days, so a price that moves can change what counts as a spike for a month."""
    ts = pd.date_range("2026-04-01", "2026-07-31 23:00", freq="h", tz="America/Chicago").tz_convert("UTC").as_unit("ns")
    rng = np.random.default_rng(1)
    rows = pd.concat([pd.DataFrame({"zone": z, "ts_utc": ts, "da": 40.0, "rt": 60 + 25 * rng.normal(size=len(ts))}) for z in ("HB_WEST", "LZ_WEST")], ignore_index=True)
    rows = pd.concat([rows, clean.local_parts(rows["ts_utc"], "America/Chicago")], axis=1)
    day = (rows["zone"] == "HB_WEST") & (rows["local_date"] == pd.Timestamp("2026-06-04"))
    right = rows.copy()
    right.loc[day, "rt"] = np.linspace(100, 900, day.sum())
    held, wanted = (compare.flag(t).assign(market="ercot") for t in (rows, right))
    moved = right.loc[day, ["zone", "ts_utc", "rt"]].rename(columns={"rt": "price"})
    got = cs.put_right(held, moved)
    order = ["zone", "ts_utc"]
    pd.testing.assert_frame_equal(got.sort_values(order).reset_index(drop=True), wanted[got.columns].sort_values(order).reset_index(drop=True))
    assert got["rt_spike"].sum() > held["rt_spike"].sum() and list(got.columns) == list(held.columns)


def test_what_the_misdated_hours_do_to_the_published_numbers_is_registered():
    ts = pd.date_range("2025-11-20", "2026-03-31 23:00", freq="h", tz="America/Chicago").tz_convert("UTC").as_unit("ns")
    rows = pd.DataFrame({"zone": "HB_WEST", "ts_utc": ts, "da": 40.0, "rt": 30.0})
    held = compare.flag(pd.concat([rows, clean.local_parts(rows["ts_utc"], "America/Chicago")], axis=1)).assign(market="ercot")
    at = [pd.Timestamp(f"2026-02-0{d} 18:00", tz="America/Chicago").tz_convert("UTC") for d in (3, 4)]
    moved = pd.DataFrame({"zone": "HB_WEST", "ts_utc": at, "stored": [30.0, 30.0], "price": [230.5, 29.0]})
    got = {}
    cr.misdated_numbers(lambda name, value, note, text=None: got.setdefault(name, value), moved, held)
    assert (got["misdated.hours"], got["misdated.days"], got["misdated.most"], got["misdated.spike_hours"]) == (2, 2, 200.5, 1)
    assert got["misdated.rate_2026"] == pytest.approx(1000 / (90 * 24 - 1))          # one spike in the hours of January to March, less one for the clocks
    assert got["misdated.rate"] < got["misdated.rate_2026"] and got["misdated.gap"] == pytest.approx(10 - 199.5 / len(held))
