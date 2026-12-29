"""Registered numbers and words for each event (ppf.causes_report), from made-up tables and from the ones committed."""
import json
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from ppf import causes_report as cr, config, results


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


def california(checks=(), ties=(), **change):
    numbers, words = cr.card("caiso", event(zone="SP-15", locations=3, ties=ties, **change), lines().assign(lines=[["6110_COI_N-S"], ["OMS_19695948_DEV_RDB_ALIS"], ["A"], ["B"], ["C"]]),
                             seen(checks), typical=(0.4, "both"))
    return {name: text for name, _, text, _ in numbers}, words


def test_a_check_the_files_do_not_reach_says_so_and_registers_nothing():
    text, words = california([("held", True, 6.14, 8.02, None), ("renewables", None, np.nan, np.nan, None), ("plants", None, 4000.0, np.nan, None)])
    assert text["held.value"] == "6.1%" and text["held.line"] == "8.0%"
    assert words["checks"][0] == {"check": "held", "seen": True, "level": True}
    assert [c for c in words["checks"] if c.get("missing")] == [{"check": k, "seen": None, "level": False, "missing": True} for k in ("renewables", "plants")]
    assert not [k for k in text if k.startswith(("renewables", "plants"))]


def test_limits_at_the_ties_are_named_and_carry_no_dollars():
    text, words = california(ties=np.array(["NOB_ITC import", "MALIN500_ISL import", "X_ITC export", "Y_ITC export"], dtype=object))
    assert text["ties"] == "4" and words["ties"] == ["NOB_ITC import", "MALIN500_ISL import", "X_ITC export"]
    assert not [k for k in text if k.startswith("ties.")]
    text, words = california(ties=np.array([], dtype=object))
    assert "ties" not in text and words["ties"] == []
    assert "ties" not in made(event())[2]                      # New York's and SPP's words stay as they were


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


@pytest.mark.parametrize("market", ["nyiso", "spp"])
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


@pytest.mark.parametrize("market", ["nyiso", "spp"])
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


def test_the_record_event_matches_the_figures_checked_by_hand(registry):
    text = lambda name: registry.text(f"causes.nyiso.e03.{name}")        # noqa: E731
    assert text("date") == "June 24, 2025" and text("hours") == "10" and text("size") == "$15,089"
    assert text("peak5") == "$7,337.77" and text("peak5_at") == "June 24 at 5:45 p.m."
    assert text("l1.dollars") == "$4,520" and text("l1.range") == "$4,240 to $4,702"


@pytest.mark.parametrize("market", ["nyiso", "spp"])
def test_lists_and_counts_agree_with_the_events_themselves(registry, market):
    words = words_of(market)
    count = lambda name: registry.value(f"causes.{market}.{name}")        # noqa: E731
    kinds = [e["kind"] for e in words["events"]]
    assert len(kinds) == count("list.size") == 50
    assert {k: kinds.count(k) for k in cr.KINDS} == {k: count(f"list.{k}") for k in cr.KINDS}
    verdicts = [e["verdict"] for e in words["events"]]
    assert verdicts.count("not explained") == count("list.unexplained") and verdicts.count("firm") == count("list.firm")
    tops = [e["lines"][0]["name"] for e in words["events"] if e["verdict"] in ("firm", "leans on nearby days")]
    assert {x["name"]: tops.count(x["name"]) for x in words["lines"]} == {x["name"]: count(f"line.{x['name']}.top") for x in words["lines"]}
    assert len(tops) == count("list.named")


def test_the_second_count_can_be_followed_event_by_event_and_leaves_the_first_alone(registry):
    from ppf import causes
    events, value = words_of("nyiso")["events"], lambda name: registry.value(f"causes.nyiso.{name}")
    second = [causes.kind_of(value(f"{e['id']}.typical_share")) for e in events]
    assert [e["typical"] for e in events] == second
    assert {k: value(f"list.typical.{k}") for k in cr.KINDS} == {k: second.count(k) for k in cr.KINDS} == {"local": 17, "both": 6, "market-wide": 27}
    assert {k: value(f"list.{k}") for k in cr.KINDS} == {"local": 23, "both": 18, "market-wide": 9}
    moved = [e["id"] for e in events if e["kind"] != "market-wide" and e["typical"] == "market-wide"]
    assert value("list.typical.changed") == len(moved) == 18
    assert not any(e["kind"] == "market-wide" and e["typical"] != "market-wide" for e in events)
    assert all(value(f"{e['id']}.typical_share") == value(f"{e['id']}.local_share") for e in events if value(f"{e['id']}.locations") == 1)
    assert (value("list.several"), value("list.several_congested")) == (sum(value(f"{e['id']}.locations") > 1 for e in events), 37) == (42, 37)
    assert not [k for k in registry.entries if k.startswith("causes.spp.") and ("typical" in k or ".list.several" in k)]


def test_the_second_comparison_moves_only_the_reports_about_the_whole_market(registry):
    value = lambda name: registry.value(f"causes.nyiso.monitor.{name}")        # noqa: E731
    assert value("whole") + value("rest") == value("with_spike") == 23
    assert value("whole_agree") + value("rest_agree") == value("agree") == 6
    assert value("whole_typical") + value("rest_agree") == value("typical_agree") == 11
    assert value("typical_agree") == value("common")                    # no better than calling every event market-wide
    assert (value("whole"), value("whole_agree"), value("whole_typical"), value("rest_agree")) == (10, 2, 7, 4)
    shown = [r for r in words_of("nyiso")["monitor"] if r["use"] == "scored" and r["typical"]]
    assert len(shown) == 10 and {r["area"] for r in shown} == {"Whole market"}
    assert sum(r["typical"] == r["theirs"] for r in shown) == 7 and sum(r["ours"] == r["theirs"] for r in shown) == 2
    assert not any(r["typical"] for r in words_of("spp")["monitor"])


@pytest.mark.parametrize("market", ["nyiso", "spp"])
def test_every_mention_links_to_the_page_of_a_listed_report(market):
    from ppf import monitors
    known = set(monitors.reports()["link"])
    for e in words_of(market)["events"]:
        for m in e["monitor"]:
            link, page = m["link"].split("#page=")
            assert link in known and int(page) == m["page"]
