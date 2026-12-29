"""Registered numbers and words for each event (ppf.causes_report), from made-up tables and from the ones committed."""
import json
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from ppf import causes_report as cr, causes_study, config, results


@pytest.mark.parametrize("first,last,said", [
    ("2025-06-24", "2025-06-24", "June 24, 2025"),
    ("2022-12-23", "2022-12-25", "December 23 to 25, 2022"),
    ("2026-01-30", "2026-02-02", "January 30 to February 2, 2026"),
    ("2022-12-31", "2023-01-01", "December 31, 2022 to January 1, 2023"),
])
def test_a_run_of_days_reads_as_dates(first, last, said):
    assert cr.days_text(pd.Timestamp(first), pd.Timestamp(last)) == said


@pytest.mark.parametrize("raw,said", [
    ("SPP MMU QSOM Winter 2024", "Quarterly State of the Market Report Winter 2024"),
    ("SPP MMU QSOM fall 2025", "Quarterly State of the Market Report Fall 2025"),
    ("SPP MMU Quarterly State of the Market Report Winter 2022 v2", "Quarterly State of the Market Report Winter 2022"),
    ("SPP MMU 2026 Winter Weather Event Report final", "2026 Winter Weather Event Report"),
    ("Quarterly Report - 2025 Q2", "Quarterly Report, 2025 Q2"),
    ("2025 State of the Market Report for the New York ISO Markets", "2025 State of the Market Report for the New York ISO Markets"),
])
def test_a_reports_file_name_is_not_its_title(raw, said):
    assert cr.report_title(raw) == said


CABLE, SECOND, SMALL, WIDE, RARE = ("DUNWODIE 345 SHORE_RD 345 1", "VNWAGNER 345 LEEDS 345 1", "ELWOOD 138 GREENLWN 138 1",
                                    "LAKSUCSS 138 SHORE_RD 138 1", "STEWRTAV 138 VALLYSTR 138 2")


def lines():
    rows = [([CABLE], 700.0, 650.0, 760.0, False), ([SECOND], 200.0, 120.0, 260.0, False), ([SMALL], 20.0, 5.0, 30.0, False),
            ([WIDE], 150.0, -10.0, 300.0, False), ([RARE], np.nan, np.nan, np.nan, True)]
    t = pd.DataFrame(rows, columns=["lines", "dollars", "low", "high", "rare"])
    return t.assign(cost=100.0, clear=t["low"] > 0)


def event(**change):
    at = pd.Timestamp("2025-06-24T22:00Z")
    base = dict(event="x", rank=3, zone="LONGIL", start_utc=at - pd.Timedelta(hours=2), end_utc=at + pd.Timedelta(hours=1), size=2000.0, hours=3,
                peak=900.0, peak_utc=at, usual=40.0, locations=11, local_share=0.5, shared_above=1000.0, congestion_above=1100.0,
                peak5=1200.0, peak5_utc=at, kind="both", verdict="firm", worked=False, fails="", congestion=1000.0, predicted=1070.0,
                unexplained=-70.0, r2=0.9, share_paired=1.0, actual_paired=1000.0, week_predicted=1100.0, week_r2=0.81, week_fails="")
    return SimpleNamespace(**{**base, **change})


def seen(rows=()):
    return pd.DataFrame(rows, columns=["check", "seen", "value", "line", "detail"])


def made(e, checks=(), listed=None):
    numbers, words = cr.card("nyiso", e, lines() if listed is None else listed, seen(checks))
    return {name: value for name, value, _, _ in numbers}, {name: text for name, _, text, _ in numbers}, words


def test_only_lines_with_a_clear_range_and_a_real_share_are_listed():
    assert [x[0] for x in cr.shown(lines(), 1000.0)["lines"]] == [CABLE, SECOND]


def test_listed_lines_the_others_and_the_rest_add_up_to_the_charge():
    value, text, words = made(event())
    assert [x["id"] for x in words["lines"]] == ["l1", "l2"] and words["others"]
    assert value["l1.dollars"] + value["l2.dollars"] + value["other_dollars"] + value["unexplained"] == pytest.approx(value["congestion"])
    assert value["others"] == 2                                # the wide one and the small one
    assert text["l1.range"] == "$650 to $760"
    assert value["rare"] == 1 and words["rare"] == ["Stewart Avenue to Valley Stream, 138 kV, circuit 2"]


def test_a_market_wide_event_shows_no_lines_and_never_a_likely_trigger():
    outage = [("outages", True, 0.05, 0.2, ["2025-06-24T21:41:00+00:00 ASTORIAW-ASTORIAG_138_24124L"])]
    value, _, words = made(event(kind="market-wide", verdict="no line needed"), outage)
    assert "congestion" not in value and words["lines"] == [] and words["likely"] is False
    assert made(event(), outage)[2]["likely"] is True          # the same outage before a spike with a local part
    often = [("outages", True, 0.217, 0.2, outage[0][4])]
    assert made(event(), often)[2]["likely"] is False          # new outages in more than a fifth of ordinary hours


def test_the_stricter_answer_is_printed_only_when_the_event_leans_on_nearby_days():
    assert "week_predicted" not in made(event())[0]
    value, text, words = made(event(verdict="leans on nearby days", week_predicted=1300.0, week_fails="close"))
    assert text["week_predicted"] == "$1,300" and value["week_r2"] == 0.81 and words["week_fails"] == ["close"]


def test_a_check_is_registered_with_its_level_and_what_counts_as_unusual():
    value, text, words = made(event(), [("reserves", False, 5.0, 20.0, None), ("imports", True, -40.0, 10.0, None)])
    assert words["checks"] == [{"check": "reserves", "seen": False, "level": True}, {"check": "imports", "seen": True, "level": True}]
    assert text["reserves.value"] == "$5.00" and text["reserves.line"] == "$20.00" and text["imports.value"] == "-40 MW"


@pytest.mark.parametrize("clear,why", [(True, "share"), (False, "range")])
def test_when_the_largest_line_fails_the_bar_the_reason_is_kept(clear, why):
    t = lines()
    t.loc[0, "clear"] = clear
    assert made(event(verdict="not explained", fails="top"), listed=t)[2]["top_fail"] == why


def test_the_typical_locations_share_is_registered_next_to_the_headlines():
    numbers, words = cr.card("nyiso", event(), lines(), seen(), typical=(0.189, "market-wide"))
    text = {name: said for name, _, said, _ in numbers}
    assert text["local_share"] == "50%" and text["typical_share"] == "19%"
    assert words["kind"] == "both" and words["typical"] == "market-wide"
    numbers, words = cr.card("spp", event(zone="North Hub"), lines(), seen())          # two hubs have no typical one
    assert "typical_share" not in {n[0] for n in numbers} and words["typical"] is None


@pytest.mark.parametrize("rise,text,side", [(1429.3, "$1,429", "above"), (-163.0, "$163", "below")])
def test_the_least_affected_location_is_given_with_the_side_of_usual_it_was_on(rise, text, side):
    """A market-wide event says every location paid more only when the least affected one did."""
    numbers, words = cr.card("nyiso", event(kind="market-wide", verdict="no line needed"), lines(), seen(), least=("NORTH", rise, 0.2, "market-wide"))
    assert {name: said for name, _, said, _ in numbers}["least"] == text
    assert words["least"] == {"place": "North", "side": side} and words["everywhere"] == (side == "above")


def test_a_card_says_when_the_least_affected_location_gives_another_answer():
    """The operator's split leaves out how it was measured, so an event that reads differently without it says so."""
    numbers, words = cr.card("ercot", event(zone="LZ_HOUSTON", kind="both", verdict="lines not checked"), lines(), seen(), least=("HB_WEST", -205.0, 1.021, "local"))
    assert words["against_least"] == "local" and {n[0]: n[2] for n in numbers}["gap"] == "102%"
    numbers, words = cr.card("ercot", event(zone="LZ_HOUSTON", kind="both", verdict="lines not checked"), lines(), seen(), least=("HB_WEST", 900.0, 0.55, "both"))
    assert words["against_least"] is None and "gap" not in {n[0] for n in numbers}


@pytest.mark.parametrize("share, said", [(0.5, "50%"), (0.2516, "25.2%"), (0.25, "25%"), (0.2501, "25.01%"), (0.7466, "74.7%"), (0.752, "75.2%"), (0.76, "76%"), (-0.03, "-3%")])
def test_a_share_that_would_round_to_a_cutoff_gets_another_digit(share, said):
    """25.2% is over the line for market-wide, and "25%" would read as if it were on it."""
    assert cr.share_text(share) == said


def test_the_cable_goes_by_its_short_name_on_pages_that_introduce_it():
    words = made(event())[2]
    assert words["lines"][0]["plain"] == "the Dunwoodie cable" and words["lines"][0]["label"] == "Dunwoodie to Shore Road, 345 kV"


@pytest.mark.parametrize("market,zone,said,city", [
    ("nyiso", "LONGIL", "on Long Island", None),
    ("nyiso", "N.Y.C.", "in New York City", None),
    ("nyiso", "CAPITL", "in the Capital zone", "Albany"),
    ("spp", "North Hub", "at the North Hub", None),
    ("caiso", "SP-15", "at SP-15", "Southern California"),
    ("caiso", "NP-15", "at NP-15", "Northern California"),
])
def test_a_location_reads_as_a_place(market, zone, said, city):
    words = cr.whereabouts(market, zone)
    assert words["where"] == said and words["city"] == city


def california(checks=(), ties=(), account=None, **change):
    numbers, words = cr.card("caiso", event(zone="SP-15", locations=3, ties=ties, **change), lines().assign(lines=[["6110_COI_N-S"], ["OMS_19695948_DEV_RDB_ALIS"], ["A"], ["B"], ["C"]]),
                             seen(checks), typical=(0.4, "both"), account=account)
    return {name: text for name, _, text, _ in numbers}, words


def test_a_check_the_files_do_not_reach_says_so_and_registers_nothing():
    text, words = california([("held", True, 6.14, 8.02, None), ("renewables", None, np.nan, np.nan, None)])
    assert text["held.value"] == "6.1%" and text["held.line"] == "8.0%"
    assert words["checks"] == [{"check": "held", "seen": True, "level": True}, {"check": "renewables", "seen": None, "level": False, "missing": True}]
    assert not [k for k in text if k.startswith("renewables")]


def test_a_check_with_too_few_earlier_days_gives_its_level_and_nothing_to_compare_it_with():
    """The first two weeks of a file have a figure for the hour and not enough days before it. That is not a missing file."""
    text, words = california([("plants", None, 4000.0, np.nan, None)])
    assert words["checks"] == [{"check": "plants", "seen": None, "level": False, "few": True}]
    assert "plants.value" in text and "plants.line" not in text


def test_a_check_set_against_the_same_clock_hour_says_so_in_the_registry():
    rows = [("demand", True, 9.0, 5.0, None), ("imports", False, 4000.0, 1000.0, None)]
    notes = {name: note for name, _, _, note in cr.card("caiso", event(zone="SP-15", ties=()), lines().assign(lines=[["A"], ["B"], ["C"], ["D"], ["E"]]), seen(rows))[0]}
    assert notes["demand.line"] == "95th percentile of the same clock hour on the 30 days before" and notes["imports.line"] == "5th percentile of the 30 days before"
    assert {n[3] for n in cr.card("nyiso", event(), lines(), seen(rows[:1]))[0] if n[0] == "demand.line"} == {"95th percentile of the 30 days before"}


def test_limits_at_the_ties_are_named_and_carry_no_dollars():
    text, words = california(ties=np.array(["NOB_ITC import", "MALIN500_ISL import", "X_ITC export", "Y_ITC export"], dtype=object))
    assert text["ties"] == "4" and words["ties"] == [
        "NOB_ITC import (Nevada-Oregon border)", "MALIN500_ISL import (Malin, at the Oregon border)", "X_ITC export"]
    assert not [k for k in text if k.startswith("ties.")]
    text, words = california(ties=np.array([], dtype=object))
    assert "ties" not in text and words["ties"] == []
    assert "ties" not in made(event())[2]                      # New York's and SPP's words stay as they were


ACCOUNT = {"hours": 2, "reports": ["r1", "r2"], "reasons": ["load_changes", "line_limits"], "limits": ["6410_CP1_NG", "6110_COI_N-S"]}


def test_what_california_iso_said_stands_next_to_this_studys_answer():
    text, words = california(account=ACCOUNT)
    assert text["iso_hours"] == "2" and words["iso"]["all"] is False and california(account={**ACCOUNT, "hours": 3})[1]["iso"]["all"] is True
    assert words["iso"]["links"] == ["https://www.caiso.com/documents/r1.html", "https://www.caiso.com/documents/r2.html"]
    assert words["iso"]["reasons"] == "changes in demand and congestion"
    assert [x["label"] for x in words["iso"]["limits"]] == ["Path 26, Control Point 1", "California-Oregon Intertie, north to south"]
    assert words["iso"]["same"] is True                         # the second limit it names is the line with the most dollars here
    assert california(account={**ACCOUNT, "limits": ["6410_CP1_NG"]})[1]["iso"]["same"] is False
    assert california(account={**ACCOUNT, "reasons": ["load_changes"], "limits": []})[1]["iso"]["same"] is None


def test_an_event_the_isos_table_leaves_out_says_so_and_other_markets_have_no_such_table():
    text, words = california(account=None)
    assert words["iso"] is None and "iso_hours" not in text and "iso" not in made(event())[2]


def test_californias_alerts_are_spelled_out_from_the_mildest_to_the_most_serious():
    detail = [f"2022-09-06T2{n}:00:00Z {kind}" for n, kind in enumerate(["EEA 3", "transmission emergency", "EEA 1", "Flex Alert", "EEA Watch", "EEA 1"])]
    words = california([("log", True, None, None, detail)])[1]
    assert words["log"] == ["Flex Alert", "transmission emergency", "energy emergency watch", "energy emergency alert 1", "energy emergency alert 3"]


def test_every_alert_in_the_file_has_its_place_in_the_order():
    from ppf.ingest import caiso_causes
    assert set(caiso_causes.notices()["kind"]) <= set(cr.ALERTS)


def test_a_limit_set_for_an_outage_is_marked():
    words = california()[1]
    assert [x.get("outage", False) for x in words["lines"]] == [False, True] and words["lines"][1]["plain"] == "a limit set for an outage"


def test_the_pages_state_the_settings_the_code_runs_on(tmp_path):
    from ppf import causes, checks, weights
    res = results.Results(tmp_path / "r.json")
    cr.rules(res)
    assert res.value("rules.causes.days") == weights.WINDOW and res.value("rules.causes.rare") == checks.RARE
    assert res.value("rules.causes.r2") == causes.MIN_R2 and res.text("rules.causes.miss") == "20%"
    assert res.text("rules.causes.local_high") == "75%" and res.text("rules.causes.local_low") == "25%"


# --- the numbers and words that are committed -----------------------------------------------

@pytest.fixture(scope="module")
def registry():
    return results.Results.load()


def words_of(market):
    return json.loads((config.SITE_SRC / "data" / "causes" / f"{market}.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("market", causes_study.LINED)
def test_every_event_with_a_local_part_adds_up_to_its_charge(registry, market):
    checked = 0
    for e in words_of(market)["events"]:
        v = lambda name: registry.value(f"causes.{market}.{e['id']}.{name}")        # noqa: E731,B023
        if e["kind"] == "market-wide":
            assert f"causes.{market}.{e['id']}.congestion" not in registry.entries
            continue
        parts = [v(f"{x['id']}.dollars") for x in e["lines"]] + ([v("other_dollars")] if e["others"] else []) + [v("unexplained")]
        assert sum(parts) == pytest.approx(v("congestion"), abs=0.01), e["id"]
        for x in e["lines"]:
            low, high = v(f"{x['id']}.range")
            assert 0 < low <= v(f"{x['id']}.dollars") <= high, (e["id"], x["name"])
        checked += 1
    assert checked >= 20


@pytest.mark.parametrize("market", causes_study.LINED)
def test_not_explained_shows_whenever_the_bar_is_not_met_and_only_then(registry, market):
    for e in words_of(market)["events"]:
        if e["kind"] == "market-wide":
            assert e["verdict"] == "no line needed"
            continue
        v = lambda name: registry.value(f"causes.{market}.{e['id']}.{name}")        # noqa: E731,B023
        charge = v("matched_charge") if "close" in e["fails"] else v("congestion")
        weak = {"fit": v("r2") < 0.5, "paired": v("matched") < 0.5}
        assert all((name in e["fails"]) == bad for name, bad in weak.items()), e["id"]
        if "close" in e["fails"]:
            assert abs(v("predicted") - charge) > 0.2 * abs(charge), e["id"]
        if "top" in e["fails"] and e["top_fail"] == "share" and e["lines"]:
            assert v("l1.dollars") < charge / 3, e["id"]
        assert ("top_fail" in e) == ("top" in e["fails"]), e["id"]
        assert (e["verdict"] == "not explained") == bool(e["fails"]), e["id"]


def test_a_texas_event_with_a_local_part_says_its_lines_were_not_checked(registry):
    """No file with the cost of Texas's lines goes back far enough, which is not the same as public data failing to explain an event."""
    events = words_of("ercot")["events"]
    local = [e for e in events if e["kind"] != "market-wide"]
    assert {e["verdict"] for e in local} == {causes_study.NOT_CHECKED} and {e["verdict"] for e in events if e not in local} == {"no line needed"}
    assert not any(e["lines"] or e["fails"] for e in events) and not words_of("ercot")["lines"]
    assert registry.value("causes.ercot.list.needs") == len(local) == 22
    assert all(f"causes.ercot.{e['id']}.congestion" in registry.entries for e in local)
    assert not {"causes.ercot.list.unexplained", "causes.ercot.list.named", "causes.ercot.list.firm"} & set(registry.entries)


def test_the_record_event_matches_the_figures_checked_by_hand(registry):
    text = lambda name: registry.text(f"causes.nyiso.e03.{name}")        # noqa: E731
    assert text("date") == "June 24, 2025" and text("hours") == "10" and text("size") == "$15,089"
    assert text("peak5") == "$7,337.77" and text("peak5_at") == "June 24 at 5:45 p.m."
    assert text("l1.dollars") == "$4,520" and text("l1.range") == "$4,240 to $4,702"


@pytest.mark.parametrize("market", causes_study.MARKETS)
def test_lists_and_counts_agree_with_the_events_themselves(registry, market):
    words = words_of(market)
    count = lambda name: registry.value(f"causes.{market}.{name}")        # noqa: E731
    kinds = [e["kind"] for e in words["events"]]
    assert len(kinds) == count("list.size") == 50
    assert {k: kinds.count(k) for k in cr.KINDS} == {k: count(f"list.{k}") for k in cr.KINDS}
    if market not in causes_study.LINED:
        return
    verdicts = [e["verdict"] for e in words["events"]]
    assert verdicts.count("not explained") == count("list.unexplained") and verdicts.count("firm") == count("list.firm")
    tops = [e["lines"][0]["name"] for e in words["events"] if e["verdict"] in ("firm", "leans on nearby days")]
    assert {x["name"]: tops.count(x["name"]) for x in words["lines"]} == {x["name"]: count(f"line.{x['name']}.top") for x in words["lines"]}
    assert len(tops) == count("list.named")


@pytest.mark.parametrize("market", causes_study.MARKETS)
def test_the_month_with_the_most_events_can_be_counted_from_the_list(registry, market):
    count = lambda name: registry.value(f"causes.{market}.list.busiest.{name}")        # noqa: E731
    began = [(e["event"].split("-")[1][:6], e["kind"]) for e in words_of(market)["events"]]
    months = [m for m, _ in began]
    assert count("n") == months.count(count("month")) == max(months.count(m) for m in months)
    assert count("market-wide") == began.count((count("month"), "market-wide"))


@pytest.mark.parametrize("market,first,typical,changed,several", [
    ("nyiso", (23, 18, 9), (17, 6, 27), 18, (42, 37)), ("caiso", (2, 23, 25), (2, 18, 30), 5, (38, 27)),
    ("ercot", (7, 15, 28), (1, 9, 40), 12, (49, 46))])
def test_the_second_count_can_be_followed_event_by_event_and_leaves_the_first_alone(registry, market, first, typical, changed, several):
    from ppf import causes
    events, value = words_of(market)["events"], lambda name: registry.value(f"causes.{market}.{name}")
    second = [causes.kind_of(value(f"{e['id']}.typical_share")) for e in events]
    assert [e["typical"] for e in events] == second
    assert {k: value(f"list.typical.{k}") for k in cr.KINDS} == {k: second.count(k) for k in cr.KINDS} == dict(zip(cr.KINDS, typical))
    assert {k: value(f"list.{k}") for k in cr.KINDS} == dict(zip(cr.KINDS, first))
    moved = [e["id"] for e in events if e["kind"] != "market-wide" and e["typical"] == "market-wide"]
    assert value("list.typical.changed") == len(moved) == changed
    assert not any(e["kind"] == "market-wide" and e["typical"] != "market-wide" for e in events)
    assert all(value(f"{e['id']}.typical_share") == value(f"{e['id']}.local_share") for e in events if value(f"{e['id']}.locations") == 1)
    assert (value("list.several"), value("list.several_congested")) == (sum(value(f"{e['id']}.locations") > 1 for e in events), several[1]) == several


def test_spp_has_no_second_count(registry):
    assert not [k for k in registry.entries if k.startswith("causes.spp.") and ("typical" in k or ".list.several" in k)]


@pytest.mark.parametrize("market,with_spike,agree,typical_agree,whole,whole_agree,whole_typical,rest_agree", [
    ("nyiso", 23, 6, 11, 10, 2, 7, 4), ("caiso", 5, 2, 3, 5, 2, 3, 0), ("ercot", 8, 4, 6, 8, 4, 6, 0)])
def test_the_second_comparison_moves_only_the_reports_about_the_whole_market(registry, market, with_spike, agree, typical_agree, whole,
                                                                             whole_agree, whole_typical, rest_agree):
    value = lambda name: registry.value(f"causes.{market}.monitor.{name}")        # noqa: E731
    assert value("whole") + value("rest") == value("with_spike") == with_spike
    assert value("whole_agree") + value("rest_agree") == value("agree") == agree
    assert value("whole_typical") + value("rest_agree") == value("typical_agree") == typical_agree
    assert value("typical_agree") == value("common")                    # no better than calling every event market-wide
    assert (value("whole"), value("whole_agree"), value("whole_typical"), value("rest_agree")) == (whole, whole_agree, whole_typical, rest_agree)
    shown = [r for r in words_of(market)["monitor"] if r["use"] == "scored" and r["typical"]]
    assert len(shown) == whole and {r["area"] for r in shown} == {"Whole market"}
    assert sum(r["typical"] == r["theirs"] for r in shown) == whole_typical and sum(r["ours"] == r["theirs"] for r in shown) == whole_agree
    assert not any(r["typical"] for r in words_of("spp")["monitor"])


@pytest.mark.parametrize("market", causes_study.MARKETS)
def test_every_mention_links_to_the_page_of_a_listed_report(market):
    from ppf import monitors
    known = set(monitors.reports()["link"])
    for e in words_of(market)["events"]:
        for m in e["monitor"]:
            link, page = m["link"].split("#page=")
            assert link in known and int(page) == m["page"]


@pytest.mark.parametrize("market,gap,exceptions", [("nyiso", (27, 20, 3), []), ("spp", (19, 12, 19), []), ("caiso", (17, 10, 23), ["e38"]),
                                                   ("ercot", (16, 19, 15), [])])
def test_the_count_that_needs_no_reference_point_can_be_followed_event_by_event(registry, market, gap, exceptions):
    from ppf import causes
    value, events = lambda name: registry.value(f"causes.{market}.{name}"), words_of(market)["events"]        # noqa: E731
    spared = [causes.kind_of(1 - value(f"{e['id']}.least") / value(f"{e['id']}.size")) for e in events]
    assert {k: value(f"list.gap.{k}") for k in cr.KINDS} == {k: spared.count(k) for k in cr.KINDS} == dict(zip(cr.KINDS, gap))
    assert all(e["everywhere"] == (value(f"{e['id']}.least") > 0) for e in events)
    assert [e["id"] for e in events if e["kind"] == "market-wide" and not e["everywhere"]] == exceptions


def test_what_california_iso_said_adds_up_event_by_event(registry):
    value, events = lambda name: registry.value(f"causes.caiso.iso.{name}"), words_of("caiso")["events"]        # noqa: E731
    told = {e["id"]: e["iso"] for e in events}
    verdict = lambda *names: [e["id"] for e in events if e["verdict"] in names]        # noqa: E731
    missing, named = verdict("not explained"), verdict("firm", "leans on nearby days")
    assert value("rows") == sum(x is not None for x in told.values()) == 48 and [k for k, x in told.items() if x is None] == ["e39", "e42"]
    assert (value("unexplained_limit"), value("unexplained_same")) == (sum(bool(told[k] and told[k]["limits"]) for k in missing), sum(bool(told[k] and told[k]["same"]) for k in missing)) == (12, 11)
    assert (value("named_row"), value("named_same")) == (len(named), sum(bool(told[k]["same"]) for k in named)) == (12, 10)
    assert (value("wide_row"), value("wide_none")) == (24, 20)


# --- what the pages say about Texas in words ------------------------------------------------

def test_the_texas_claims_that_carry_no_number(registry):
    value = lambda name: registry.value(f"causes.ercot.{name}")        # noqa: E731
    assert value("monitor.scored") == value("monitor.with_spike") == value("monitor.whole") == 8 and value("monitor.opposite") == 0
    assert value("monitor.entries") - value("monitor.scored") == sum(x["use"] != "scored" for x in words_of("ercot")["monitor"])
    charge = {name: (value(f"charge.{name}.n"), value(f"charge.{name}.share")) for name in cr.CHARGE_PERIODS}
    assert sum(n for n, _ in charge.values()) == 45                       # the storm's 2 events and the 3 after December 4, 2025 are in no period
    assert charge["2022"][1] > 0.2 and all(share < 0.1 for name, (_, share) in charge.items() if name != "2022")      # "large only in 2022"
    assert value("e01.size") > 20 * value("e02.size") and value("e01.reliability_charge") > value("e01.size") / 2
    assert registry.text("causes.ercot.e01.date") == "February 12 to 19, 2021"


def test_the_monitors_cost_of_the_new_reserve_product_names_its_page(registry):
    entry = registry.entries["causes.ercot.cited.new_reserve"]
    assert entry["text"] == "$12 billion" and "page 57" in entry["note"]


# --- what the pages say about California in words -------------------------------------------

def test_every_california_event_of_december_2022_was_market_wide(registry):
    assert registry.text("causes.caiso.list.busiest.month") == "December 2022"
    assert registry.value("causes.caiso.list.busiest.market-wide") == registry.value("causes.caiso.list.busiest.n") == 9


def test_california_iso_lists_gas_prices_for_every_event_of_that_month():
    began = [e for e in words_of("caiso")["events"] if e["event"].split("-")[1].startswith("202212")]
    assert len(began) == 9 and all("high natural gas prices" in e["iso"]["reasons"] for e in began)


def test_the_two_named_events_the_isos_table_gives_no_line_for_are_the_heat_wave(registry):
    odd = [e["id"] for e in words_of("caiso")["events"] if e["verdict"] in ("firm", "leans on nearby days") and not e["iso"]["same"]]
    assert [registry.text(f"causes.caiso.{k}.date") for k in odd] == ["September 6, 2022", "September 7, 2022"]
    assert {e["iso"]["reasons"] for e in words_of("caiso")["events"] if e["id"] in odd} == {"changes in demand and power plant outages"}


def test_no_check_but_the_notices_stands_out_in_california(registry):
    """The page says so. A check stands out when it turns up in twice the share of events as of ordinary days, on 20 events or more."""
    share = lambda k: (registry.value(f"causes.caiso.checks.{k}.event_share"), registry.value(f"causes.caiso.checks.{k}.ordinary_share"))        # noqa: E731
    assert {k for k in ("held", "demand", "plants", "imports", "log") if share(k)[0] >= 2 * share(k)[1]} == {"log"}
    assert registry.value("causes.caiso.checks.renewables.event_n") < 20


def test_california_events_that_fail_on_the_fit_are_all_near_the_one_bad_day(registry):
    bad = pd.Timestamp(registry.value("causes.caiso.fit.worst_day.date"))
    fails = [pd.Timestamp(e["event"].split("-")[1]) for e in words_of("caiso")["events"] if "fit" in e["fails"]]
    assert len(fails) == registry.value("causes.caiso.list.why.fit") and all(abs((day - bad).days) <= 45 for day in fails)


def test_the_two_california_events_the_monitor_section_links_to(registry):
    events = {e["id"]: e for e in words_of("caiso")["events"]}
    rows = {r["event"]: r for r in words_of("caiso")["monitor"] if r["use"] == "scored" and r["event"] in ("e01", "e10")}
    heat, fire = rows["e01"], rows["e10"]
    assert (heat["theirs"], heat["ours"], heat["largest_on_path"]) == ("both", "both", True) and registry.text("causes.caiso.e01.date") == "September 6, 2022"
    assert (fire["theirs"], fire["ours"]) == ("both", "market-wide") and registry.text("causes.caiso.e10.date") == "July 9, 2021"
    assert next(c for c in events["e10"]["checks"] if c["check"] == "imports")["seen"] and {"MALIN500", "NOB"} <= {x.split("_")[0] for x in events["e10"]["ties"]}
    assert events["e01"]["lines"][0]["name"] == "6110_COI_N_S"


def test_most_of_californias_local_events_trace_to_two_groups_of_lines(registry):
    """Counted by the line with the most dollars, named or not, so the count does not turn on which events pass the bar."""
    value = lambda name: registry.value(f"causes.caiso.list.top.{name}")        # noqa: E731
    named = [e["lines"][0]["name"] for e in words_of("caiso")["events"] if e["verdict"] in ("firm", "leans on nearby days")]
    assert (value("north_south"), value("oregon")) == (12, 7) and value("north_south") + value("oregon") <= registry.value("causes.caiso.list.needs")
    assert sum("COI" in n for n in named) == 6 and sum("VINCENT" in n or "WIRLWIND" in n or "CP1" in n for n in named) == 5


def test_the_lines_named_in_california_are_the_oregon_limit_and_the_north_south_lines():
    names = {x["name"] for x in words_of("caiso")["lines"]}
    assert len(names) == 5 and {n for n in names if "COI" in n} == {"6110_COI_N_S"}
    plain = {x["plain"] for x in words_of("caiso")["lines"] if "COI" not in x["name"]}
    assert all("between northern and southern California" in p or "San Joaquin Valley" in p for p in plain), plain
