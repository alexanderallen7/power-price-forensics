"""California ISO's own table of causes, set next to this study's answers (docs/plan.md, section 10)."""
import pandas as pd
import pytest

from ppf import root_causes

VINCENT, OREGON = "30060_MIDWAY _500_24156_VINCENT _500_BR_2 _3", "6110_COI_N-S"


def hours(first: str, n: int) -> pd.DatetimeIndex:
    return pd.date_range(first, periods=n, freq="h", tz="America/Los_Angeles").tz_convert("UTC")


def table(*rows) -> pd.DataFrame:
    return pd.DataFrame([{"report": report, "day": pd.Timestamp(day), "hours": list(hours(*when)) if when else [], "reasons": reasons, "limits": limits}
                         for report, day, when, reasons, limits in rows])


ROWS = table(("one", "2022-08-31", ("2022-08-31 14:00", 4), ["load_changes", "line_limits"], [VINCENT]),
             ("one", "2022-08-31", ("2022-08-31 18:00", 2), ["load_changes"], []),
             ("one", "2022-08-31", ("2022-08-31 20:00", 1), ["low_imports", "line_limits"], [OREGON, VINCENT]),
             ("two", "2022-09-01", None, [], []))


def test_an_events_hours_get_every_row_that_meets_them():
    got = root_causes.account(hours("2022-08-31 16:00", 6), ROWS)          # 4 p.m. to 10 p.m., and nothing is said about 9 p.m.
    assert got["hours"] == 5 and got["reports"] == ["one"]
    assert got["reasons"] == ["load_changes", "low_imports", "line_limits"]              # in the order the study always uses
    assert got["limits"] == [VINCENT, OREGON]                             # the one named for the most of these hours is first


def test_hours_the_table_leaves_out_have_no_account():
    assert root_causes.account(hours("2022-08-31 21:00", 2), ROWS) is None
    assert root_causes.account(hours("2022-09-01 15:00", 2), ROWS) is None


def test_two_sections_of_one_line_are_the_same_line():
    assert root_causes.same("30060_MIDWAY _500_24156_VINCENT _500_BR_2 _1", VINCENT)
    assert not root_causes.same("30060_MIDWAY _500_24156_VINCENT _500_BR_1 _3", VINCENT) and not root_causes.same(OREGON, VINCENT)


def events(**verdicts) -> pd.DataFrame:
    return pd.DataFrame([{"event": e, "kind": "market-wide" if v == "no line needed" else "both", "verdict": v} for e, v in verdicts.items()])


def said(limits: list[str]) -> dict:
    return {"hours": 1, "reports": ["one"], "reasons": ["line_limits"] if limits else ["load_changes"], "limits": limits}


def test_the_count_keeps_named_unexplained_and_market_wide_events_apart():
    table = events(a="firm", b="leans on nearby days", c="not explained", d="not explained", e="not explained", f="no line needed", g="no line needed")
    accounts = {"a": said([VINCENT]), "b": said([OREGON]), "c": said([OREGON, VINCENT]), "d": said([OREGON]), "e": None, "f": said([]), "g": said([VINCENT])}
    largest = {"a": VINCENT, "b": VINCENT, "c": VINCENT, "d": VINCENT, "e": VINCENT}
    got = root_causes.count(table, accounts, largest)
    assert got == {"rows": 6, "named": 2, "named_row": 2, "named_same": 1, "unexplained": 3, "unexplained_limit": 2, "unexplained_same": 1,
                   "wide": 2, "wide_row": 2, "wide_none": 1}


@pytest.mark.parametrize("reasons, words", [(["fuel_cost"], "high natural gas prices"), (["load_changes", "line_limits"], "changes in demand and congestion"),
                                            (["load_changes", "plant_outages", "line_limits"], "changes in demand, power plant outages and congestion")])
def test_reasons_read_as_a_sentence(reasons, words):
    assert root_causes.sentence(reasons) == words
