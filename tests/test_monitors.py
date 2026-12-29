"""The monitors' answer key: how the two codings compare, and how mentions become events."""
import pandas as pd
import pytest

from ppf import causes, monitors

MARKETS = ("nyiso", "spp", "caiso", "ercot")


def mention(first, last, zones="K", reasons="line_limits", run="rt", report="R", page="1", effect="congestion", at_limit="", out=""):
    split = lambda s: tuple(x for x in s.split(";") if x)
    return {"report": report, "page": page, "first_day": pd.Timestamp(first), "last_day": pd.Timestamp(last), "zones": split(zones),
            "effect": split(effect), "run": run, "reasons": split(reasons), "at_limit": split(at_limit), "out": split(out)}


@pytest.mark.parametrize("reasons,kind", [(["high_demand", "fuel_cost"], "market-wide"), (["thunderstorm_alert"], "local"),
                                          (["high_demand", "line_limits"], "both")])
def test_the_kind_follows_from_the_reasons(reasons, kind):
    assert monitors.kind_of(reasons) == kind


def test_an_unknown_reason_is_an_error():
    with pytest.raises(ValueError):
        monitors.kind_of(["sunspots"])


def test_mentions_match_once_and_only_when_they_share_days_places_and_effects():
    one = pd.DataFrame([mention("2024-07-15", "2024-07-17"), mention("2024-07-15", "2024-07-16", "J;K")])
    two = pd.DataFrame([mention("2024-07-15", "2024-07-16"), mention("2024-07-17", "2024-07-17", effect="energy"),
                        mention("2024-07-15", "2024-07-17", report="S")])
    assert monitors.match(one, two) == [(0, 0)]


def test_overlapping_mentions_of_the_same_places_are_one_event():
    got = monitors.merge("nyiso", pd.DataFrame([
        mention("2024-07-10", "2024-07-12", reasons="line_limits", at_limit="A", page="3"),
        mention("2024-07-12", "2024-07-14", reasons="high_demand;line_limits", run="da", at_limit="A;B", page="9"),
        mention("2024-07-11", "2024-07-11", "J;K"), mention("2024-07-15", "2024-07-15", run="da")]))
    assert got["entry"].tolist() == ["nyiso-20240710-K", "nyiso-20240711-JK", "nyiso-20240715-K"]
    first = got.iloc[0]
    assert (first["last_day"], first["kind"], first["run"], first["use"]) == (pd.Timestamp("2024-07-14"), "both", "both", "scored")
    assert first["at_limit"] == ["A", "B"] and first["pages"] == ["R p3", "R p9"]
    assert got["use"].tolist() == ["scored", "scored", "day-ahead only"]


@pytest.mark.parametrize("market", MARKETS)
def test_the_key_is_what_the_settled_mentions_make(market):
    made, held = monitors.merge(market, monitors.settled(market)), monitors.key(market)
    for column in monitors.COLUMNS:
        assert [tuple(v) if isinstance(v, (list, tuple)) else v for v in made[column]] == held[column].tolist(), column


@pytest.mark.parametrize("market", MARKETS)
def test_every_coded_mention_is_accounted_for(market):
    table = monitors._of(monitors._read(monitors.DIR / f"settled_{market}.csv"), market)
    for which in (1, 2):
        found = table[table["found_by"].isin([str(which), "both"])]
        assert len(found) >= len(monitors.coding(market, which))
    differs = table[(table["found_by"] != "both") | (table["kept"] == "no")]
    assert (differs["settled"] != "").all()


@pytest.mark.parametrize("market", MARKETS)
def test_every_entry_follows_the_rules(market):
    table = monitors.settled(market)
    pages = monitors.reports().set_index("report")["pages"].astype(int)
    assert ((table["last_day"] - table["first_day"]).dt.days < 10).all()
    assert all(1 <= int(p) <= pages[r] for r, p in zip(table["report"], table["page"]))
    assert all(set(z) <= set(monitors.LOCATIONS[market]) for z in table["zones"])
    assert (table["note"].str.split().str.len() <= 25).all()
    only = table[table["effect"] == ("congestion",)]
    assert all("line_limits" in r for r in only["reasons"])


def test_the_readme_gives_the_agreement_the_files_give():
    text = (monitors.DIR / "README.md").read_text(encoding="utf-8")
    for market, name in (("nyiso", "New York"), ("spp", "SPP"), ("caiso", "California"), ("ercot", "Texas")):
        a = monitors.agreement(market)
        assert f"| {name} | {a['first']} | {a['second']} | {a['both']} | {a['same_kind']} |" in text
    dropped = sum((monitors._read(monitors.DIR / f"settled_{m}.csv")["kept"] == "no").sum() for m in MARKETS)
    assert dropped == 11 and "including the eleven that were dropped" in " ".join(text.split())


@pytest.mark.parametrize("market", [m for m in MARKETS if m != "ercot"])         # the study has no line costs for Texas to compare
def test_every_line_named_in_a_scored_entry_has_lines_to_compare(market):
    key = monitors.key(market)
    named = {x for v in key.loc[key["use"] == "scored", "at_limit"] for x in v}
    assert named and named <= set(monitors.paths(market))


def test_the_worked_examples_are_set_aside():
    key = monitors.key("nyiso")
    aside = key[key["use"] == "worked example"]
    assert [(f"{r.first_day:%Y-%m-%d}", f"{r.last_day:%Y-%m-%d}") for r in aside.itertuples()] == [causes.WORKED["nyiso"]]


def test_a_market_without_a_worked_example_sets_nothing_aside():
    got = monitors.merge("caiso", pd.DataFrame([mention("2026-12-13", "2026-12-13", "sp15"), mention("2022-09-06", "2022-09-06", "np15;zp26;sp15", "high_demand")]))
    assert got["use"].tolist() == ["scored", "scored"] and got["entry"].tolist() == ["caiso-20220906-all", "caiso-20261213-sp15"]


@pytest.mark.parametrize("market", MARKETS)
def test_passages_about_a_month_keep_to_the_reports_and_out_of_the_key(market):
    """Looked up after the results, so they are printed and score nothing."""
    table, pages = monitors.context(market), monitors.reports().set_index("report")["pages"].astype(int)
    assert len(table) >= 8 and all(1 <= int(p) <= pages[r] for r, p in zip(table["report"], table["page"]))
    assert all(z and set(z) <= set(monitors.LOCATIONS[market]) for z in table["zones"]) and (table["last_day"] >= table["first_day"]).all()
    assert set(table["about"]) <= {"market", "area"} and (table["note"].str.split().str.len() <= 40).all() and table["note"].is_unique
    assert all(z == tuple(monitors.LOCATIONS[market]) for z, about in zip(table["zones"], table["about"]) if about == "market")
    assert all(first <= (monitors.last_day(r) or first) for r, first in zip(table["report"], table["first_day"]))
    assert all(isinstance(x, tuple) for x in table["lines"]) and (market == "ercot" or not table["lines"].map(len).any())        # only Texas's are matched by name
    readme = (monitors.DIR / "README.md").read_text(encoding="utf-8")
    assert f"`context_{market}.csv`" in readme and f"{len(table)} for" in readme


def test_the_limits_ercots_monthly_reports_name_stay_out_of_the_key():
    """Looked up after the results, so they are printed and score nothing. No other operator's monthly reports are read."""
    table = monitors.months("ercot")
    assert table["month"].str.fullmatch(r"20\d\d-\d\d").all() and not table.duplicated(["month", "line"]).any()
    assert table.groupby("month")["link"].nunique().eq(1).all() and table["link"].str.startswith("https://www.ercot.com/files/docs/").all()
    assert table["page"].between(5, 20).all() and set(table["area"]) <= {"Houston", "North", "South", "West", "Cross Zone"}
    assert monitors.months("nyiso") is None
    readme = (monitors.DIR / "README.md").read_text(encoding="utf-8")
    assert "`months_ercot.csv`" in readme and f"{table['month'].nunique()} months" in readme


def test_a_report_covers_the_days_its_name_says():
    day = {name: f"{monitors.last_day(name):%Y-%m-%d}" for name in ("NY-2022-Q1", "CA-2026-Q3", "TX-2025-annual", "SPP-2024-Winter", "SPP-2026-Summer", "SPP-2025-Fall")}
    assert day == {"NY-2022-Q1": "2022-03-31", "CA-2026-Q3": "2026-09-30", "TX-2025-annual": "2025-12-31",
                   "SPP-2024-Winter": "2024-02-29", "SPP-2026-Summer": "2026-08-31", "SPP-2025-Fall": "2025-11-30"}
    assert monitors.last_day("SPP-event-2026-winter") is None                # a report on one storm covers no season
    assert {m: f"{monitors.read_through(m):%Y-%m-%d}" for m in MARKETS} == {"nyiso": "2026-09-30", "spp": "2026-08-31", "caiso": "2026-09-30", "ercot": "2025-12-31"}


def test_reports_are_linked_and_not_copied():
    table = monitors.reports()
    assert table["link"].str.startswith("https://").all() and table["report"].is_unique
    assert not [p for p in monitors.DIR.iterdir() if p.suffix not in (".csv", ".md")]
