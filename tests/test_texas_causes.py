"""An answer for Texas, whose line costs this study has not read: its kinds, its checks and its monitor, and no line."""
import numpy as np
import pandas as pd
import pytest

from ppf import causes, causes_report as cr, causes_study as cs, checks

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
    table = pd.DataFrame({"ts_utc": stamps, "reserve": 5.0, "demand_miss": 0.0, "imports": 100.0})
    steps = pd.DataFrame({"ts_utc": [utc("2024-07-15 20:00")], "kind": ["demand response"], "message": ["900 MW"]})
    return cs.Study("ercot", found, parts, causes.split(found.hours, parts, "run").set_index("run"), set(), checks.Conditions("ercot", table, steps), None)


ROWS = [("2024-07-15 17:00", "LZ_WEST", 900, 850), ("2024-07-16 17:00", "LZ_WEST", 800, 10)]


def test_texas_is_explained_without_a_fit_and_the_other_three_keep_theirs():
    assert cs.MARKETS == ("nyiso", "spp", "caiso", "ercot") and cs.LINED == ("nyiso", "spp", "caiso")


def test_a_local_event_says_its_lines_were_not_checked():
    """That is not the verdict of a test that was run and failed."""
    events, lines, seen = cs.listed(study(ROWS), None, log=lambda *_: None)
    assert events["kind"].tolist() == ["local", "market-wide"]
    assert events["verdict"].tolist() == ["lines not checked", "no line needed"]
    assert (events["fails"] == "").all() and events["r2"].isna().all() and lines.empty
    assert seen.loc[seen["check"] == "log", "seen"].tolist() == [True, False]


def test_the_monitors_line_is_listed_and_not_scored(monkeypatch):
    key = pd.DataFrame([{"entry": "ercot-20240715-LZ_WEST", "first_day": pd.Timestamp("2024-07-15"), "last_day": pd.Timestamp("2024-07-15"),
                         "zones": ("LZ_WEST",), "reasons": ("line_limits", "operator_action", "ramp_short"), "kind": "both",
                         "at_limit": ("West Texas Export",), "pages": ("TX-2024-annual p9",), "use": "scored"}])
    monkeypatch.setattr(cs.monitors, "key", lambda market: key)
    monkeypatch.setattr(cs.monitors, "paths", lambda market: {})
    got = cs.against_monitor(study(ROWS), None).iloc[0]
    assert got["our_kind"] == "local" and got["verdict"] == "lines not checked"
    assert got["path"] == ["West Texas Export"] and got["on_path"] is None and got["largest_on_path"] is None and got["named"] == []
    assert got["drivers"] == ["operator_action"] and got["seen"] == ["operator_action"]         # nothing in Texas's files shows short ramping


def test_explaining_texas_writes_no_fit(monkeypatch):
    wrote = {}
    monkeypatch.setattr(cs.store, "write_table", lambda name, table: wrote.setdefault(name, len(table)))
    monkeypatch.setattr(cs, "load", lambda market: study(ROWS))
    monkeypatch.setattr(cs, "load_fits", lambda *a: pytest.fail("there are no line costs to fit"))
    monkeypatch.setattr(cs, "against_monitor", lambda *a, **k: pd.DataFrame({"entry": []}))
    cs.explain("ercot", log=lambda *_: None)
    assert set(wrote) == {f"causes_ercot_{n}" for n in ("events", "checks", "all", "rates", "monitor")} and wrote["causes_ercot_events"] == 2


# --- what the pages are given -----------------------------------------------------------------

def event(**change):
    at = pd.Timestamp("2024-07-15T22:00Z")
    base = dict(event="ercot-20240715-17", rank=4, zone="LZ_WEST", start_utc=at, end_utc=at + pd.Timedelta(hours=2), size=1700.0, hours=2, peak=900.0,
                peak_utc=at, usual=30.0, locations=2, local_share=0.95, shared_above=80.0, congestion_above=1620.0, peak5=None, peak5_utc=None,
                kind="local", kind_thirds="local", q2_class="congestion-led", verdict="lines not checked", worked=False, fails="", week_fails="", congestion=1625.0,
                predicted=np.nan, unexplained=np.nan, r2=np.nan, share_paired=np.nan, actual_paired=np.nan, week_predicted=np.nan, week_r2=np.nan)
    return {**base, **change}


SEEN = pd.DataFrame([("reserves", True, 210.0, 12.0, []), ("log", True, np.nan, np.nan, ["2024-07-15T21:00:00Z demand response"] * 3)],
                    columns=["check", "seen", "value", "line", "detail"])


def test_a_card_without_line_costs_gives_the_local_dollars_and_no_verdict_on_lines():
    e = next(pd.DataFrame([event()]).itertuples())
    numbers, words = cr.card("ercot", e, pd.DataFrame(), SEEN, (0.9, "local"))
    text = {name: said for name, _, said, _ in numbers}
    assert text["congestion"] == "$1,625" and text["typical_share"] == "90%"
    assert not {"predicted", "unexplained", "r2", "matched", "others", "rare"} & set(text)
    assert words["verdict"] == "lines not checked" and words["lines"] == [] and words["fails"] == [] and words["log"] == ["demand response"]
    notes = {name: note for name, _, _, note in numbers}
    assert "ERCOT adds" in notes["shared_above"] and "losses" not in notes["shared_above"]
    assert notes["reserves.value"].startswith("price of reserves")


@pytest.mark.parametrize("zone,where,city", [("HB_WEST", "at the West Hub", None), ("HB_PAN", "at the Panhandle Hub", None), ("LZ_WEST", "in the West zone", None),
                                             ("LZ_HOUSTON", "in the Houston zone", None), ("LZ_AEN", "in Austin Energy's zone", None),
                                             ("LZ_CPS", "in CPS Energy's zone", "San Antonio"), ("LZ_LCRA", "in LCRA's zone", "central Texas"),
                                             ("LZ_RAYBN", "in Rayburn's zone", "northeast Texas")])
def test_a_texas_location_reads_as_a_place(zone, where, city):
    words = cr.whereabouts("ercot", zone)
    assert words["where"] == where and words["city"] == city


def stored(monkeypatch):
    """The tables that explaining Texas writes, made up, and nothing else: asking for a fit or a table of lines fails."""
    events = pd.DataFrame([event(), event(event="ercot-20240716-17", rank=5, kind="market-wide", kind_thirds="market-wide", verdict="no line needed", size=900.0)])
    everything = pd.DataFrame({"event": ["a", "b", "c"], "kind": ["local", "market-wide", "market-wide"]})
    rates = pd.DataFrame([{"key": "log", "event_seen": 1, "event_n": 2, "ordinary_seen": 3, "ordinary_n": 100}])
    level = pd.DataFrame({"ts_utc": pd.to_datetime(["2021-06-01", "2021-06-02", "2021-06-03", "2026-12-20"], utc=True), "left": [0.0, 0.01, 3.0, 9.0]})
    parts = pd.DataFrame({"ts_utc": pd.to_datetime(["2021-06-01", "2020-11-01"], utc=True)})
    tables = {"events": events, "all": everything, "rates": rates, "level": level, "parts": parts}
    monkeypatch.setattr(cr.store, "read_table", lambda name: tables[name.removeprefix("causes_ercot_")])


def test_the_market_registers_no_line_and_no_fit(monkeypatch):
    stored(monkeypatch)
    got = {}
    words = cr.overall(lambda name, value, note, text=None: got.setdefault(name, value), "ercot", None)
    assert got["list.needs"] == 1 and got["list.local"] == 1 and got["events.market-wide"] == 2 and got["checks.log.event_share"] == 0.5
    assert not [k for k in got if k.startswith(("fit.", "line.", "daily.", "shortcut.", "list.why.", "list.named", "list.firm", "list.unexplained"))]
    assert got["split.hours"] == 1 and got["split.level"] == 3 and got["split.level_close"] == 2 / 3 and got["split.level_over"] == 1 and got["split.level_most"] == 3.0
    assert words["lines"] == [] and words["checks"] == ["reserves", "demand", "imports", "log"]


def test_only_markets_with_a_fit_get_a_table_of_scores(monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr(cr, "score_table", lambda market: asked.append(market) or {})
    cr.write({"nyiso": {}, "ercot": {}}, {}, tmp_path)
    assert asked == ["nyiso"] and (tmp_path / "causes" / "ercot.json").exists()
