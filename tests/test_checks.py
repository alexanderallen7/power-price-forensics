"""What else was going on (docs/plan.md, Q15), on a made-up month with one odd hour."""
import numpy as np
import pandas as pd
import pytest

from ppf import checks

TZ = "America/New_York"
at = lambda s: pd.Timestamp(s, tz=TZ).tz_convert("UTC")


def month(**odd):
    """Sixty ordinary days whose values wander a little. `odd` sets one column's value at 5 p.m. on August 20."""
    ts = pd.date_range("2022-07-01", "2022-08-31 23:00", freq="h", tz=TZ).tz_convert("UTC")
    rng = np.random.default_rng(0)
    df = pd.DataFrame({"ts_utc": ts, **{c: 100 + rng.normal(size=len(ts)) for c in ("reserve", "demand_miss", "imports")}})
    for col, value in odd.items():
        df.loc[df["ts_utc"] == at("2022-08-20 17:00"), col] = value
    return df


LOG = pd.DataFrame({"ts_utc": [at("2022-08-20 09:07"), at("2022-08-20 18:14"), at("2022-08-19 12:00")],
                    "kind": ["demand response", "alert or emergency state", "reserve pickup"], "message": ["a", "b", "c"]})
OUT = pd.DataFrame({"out_utc": [at("2022-08-20 17:41"), at("2022-08-20 17:42"), at("2022-08-20 16:30"), at("2022-08-05 03:10"), at("2022-08-05 03:20")],
                    "ptid": range(5), "equipment": list("ABCDE"), "kv": [138, 115, 345, 230, 345]})


def market(**odd):
    return checks.Conditions("nyiso", month(**odd), LOG, OUT)


PEAK, PEAK5 = at("2022-08-20 17:00"), at("2022-08-20 17:50")


@pytest.mark.parametrize("column,value,key,seen", [
    ("reserve", 500, "reserves", True), ("reserve", 100, "reserves", False), ("reserve", 1, "reserves", False),
    ("imports", 1, "imports", True), ("imports", 500, "imports", False), ("demand_miss", 500, "demand", True)])
def test_each_percentile_check_looks_on_its_own_side(column, value, key, seen):
    assert market(**{column: value}).seen(key, PEAK) is seen


def test_a_missing_value_or_a_short_history_cannot_be_checked():
    assert market(reserve=np.nan).seen("reserves", PEAK) is None
    assert market().seen("reserves", at("2022-07-10 17:00")) is None       # nine days of history
    assert market().seen("reserves", at("2022-07-20 17:00")) is not None


def test_the_day_itself_is_not_part_of_its_own_yardstick():
    df = month(reserve=500)
    df.loc[(df["ts_utc"] >= at("2022-08-20 00:00")) & (df["ts_utc"] < at("2022-08-20 17:00")), "reserve"] = 9999
    assert checks.Conditions("nyiso", df, LOG, OUT).seen("reserves", PEAK) is True


def test_the_log_counts_that_day_up_to_the_end_of_the_peak_hour():
    m = market()
    assert m.logged(PEAK)["kind"].tolist() == ["demand response"]           # the 6:14 p.m. entry comes later
    assert m.seen("log", at("2022-08-20 18:00")) and not m.seen("log", at("2022-08-20 08:00"))


CALLS = pd.DataFrame({"ts_utc": [at("2022-08-19 19:16")], "end_utc": [at("2022-08-20 00:47")], "kind": ["demand response"], "message": ["2,627 MW at most"]})


def test_a_call_left_over_from_the_evening_before_counts_only_while_it_lasts():
    """As on September 7, 2023, when ERCOT's call on customers of the evening before ran on to 12:50 a.m. The clock here
    is New York's, like the rest of this file."""
    m = checks.Conditions("nyiso", month(), CALLS, carried=False)
    assert m.seen("log", at("2022-08-19 20:00")) and m.seen("log", at("2022-08-20 00:00"), zone="LZ_WEST")
    assert not m.seen("log", at("2022-08-20 01:00")) and not m.seen("log", PEAK) and not m.seen("log", at("2022-08-19 18:00"))
    assert checks.Conditions("nyiso", month(), CALLS).seen("log", PEAK)            # a notice that holds for days counts all day
    long = checks.Conditions("nyiso", month(), CALLS.assign(end_utc=at("2022-08-22 16:20")), carried=False)
    assert long.seen("log", PEAK) and not long.seen("log", at("2022-08-22 17:00"))


def test_only_circuits_of_138_kv_in_the_hour_before_the_top_price_count():
    m = market()
    assert m.went_out(PEAK5)["equipment"].tolist() == ["A"]                 # B is 115 kV, C went out too early
    assert m.seen("lines_out", PEAK, PEAK5) is True
    assert m.seen("lines_out", PEAK, at("2022-08-20 17:40")) is False


def test_how_common_new_outages_are():
    assert market().outage_hours(PEAK) == pytest.approx(1 / 720)            # two in one hour count once
    assert market().outage_hours(PEAK, kv=345) == pytest.approx(1 / 720) and market().outage_hours(PEAK, kv=138) == 0


def test_ordinary_days_leave_out_days_with_a_spike():
    days = checks.ordinary_days(PEAK, {pd.Timestamp("2022-08-19"), pd.Timestamp("2022-08-01")}, TZ)
    local = [d.tz_convert(TZ) for d in days]
    assert len(days) == 28 and all(d.hour == 17 for d in local)
    assert pd.Timestamp("2022-08-19") not in {d.tz_localize(None).normalize() for d in local}


def test_the_base_rate_uses_the_same_checks_on_ordinary_days():
    m = market(reserve=500)
    events = pd.DataFrame({"peak_utc": [PEAK], "peak5_utc": [PEAK5]})
    table = checks.base_rate(m, events, set()).set_index("key")
    assert table.loc["reserves", ["event_seen", "event_n"]].tolist() == [1, 1]
    assert table.loc["reserves", "ordinary_seen"] <= 5 and table.loc["reserves", "ordinary_n"] > 10
    assert table.loc["log", ["ordinary_seen", "ordinary_n"]].tolist() == [1, 30]


@pytest.mark.parametrize("message,kind", [
    ("NYISO has initiated reserve pick-up.", "reserve pickup"),
    ("06/24/2025 17:43:15 NYISO large event reserve pick-up executed.", "reserve pickup"),
    ("NYISO has terminated reserve pick-up.", None),
    ("**State Change. System now operating in alert state.**", "alert or emergency state"),
    ("**State Change. System now operating in major emergency state.**", "alert or emergency state"),
    ("**State Change. System no longer operating in alert state.**", None),
    ("**State Change. System now operating in normal state.**", None),
    ("Start of day system state is NORMAL", None),
    ("Start of day system state is ALERT", "alert or emergency state"),
    ("**System now operating in thunderstorm alert.**", "thunderstorm alert"),
    ("**System no longer operating in thunderstorm alert.**", None),
    ("SCR resources have been activated in zones J, K starting at 14:00 and ending at 21:00.", "demand response"),
    ("A Day-Ahead Advisory has been given to SCR resources in Zones K starting at 14:00 and ending at 21:00.", None),
    ("TDRP EDRP resources may be needed later today in load pockets J8 starting at 12:00 and ending at 20:00.", None),
    ("NYISO Emergency transaction added 660 MWs. 06/24/2025 17:44 EDT", "emergency purchase"),
    ("O H Emergency transaction added 100 MWs. 01/02/2025 17:44 EST", None),
])
def test_which_log_lines_count(message, kind):
    got = checks.log_entries(pd.DataFrame({"ts_utc": [PEAK], "message": [message]}))["kind"].tolist()
    assert got == ([kind] if kind else [])


# --- California -----------------------------------------------------------------------------

def california(**odd):
    ts = pd.date_range("2022-07-01", "2022-08-31 23:00", freq="h", tz="America/Los_Angeles").tz_convert("UTC")
    rng = np.random.default_rng(1)
    df = pd.DataFrame({"ts_utc": ts, **{c: 100 + rng.normal(size=len(ts)) for c in ("held", "demand_miss", "renewable_miss", "plants_out", "imports")}})
    for col, value in odd.items():
        df.loc[df["ts_utc"] == west("2022-08-20 17:00"), col] = value
    notices = pd.DataFrame({"ts_utc": [west("2022-08-20 16:00"), west("2022-08-20 18:30"), west("2022-08-19 13:00"), west("2022-08-12 09:00")],
                            "end_utc": [west("2022-08-20 21:00"), west("2022-08-20 20:00"), west("2022-08-20 02:00"), west("2022-08-12 12:00")],
                            "kind": ["Flex Alert", "EEA 2", "transmission emergency", "Warning"],
                            "zones": [("NP-15", "ZP-26", "SP-15"), ("NP-15", "ZP-26", "SP-15"), ("NP-15", "ZP-26"), ("SP-15",)]})
    return checks.Conditions("caiso", df, notices)


west = lambda s: pd.Timestamp(s, tz="America/Los_Angeles").tz_convert("UTC")
EVENING = west("2022-08-20 17:00")


def test_california_looks_at_reserves_held_and_not_at_their_price():
    assert california(held=1).seen("held", EVENING) is True and california(held=500).seen("held", EVENING) is False
    assert "reserves" not in checks.PUBLISHED["caiso"] and "lines_out" not in checks.PUBLISHED["caiso"]


def test_a_notice_counts_while_it_is_in_effect_and_only_where_it_applies():
    """The EEA 2 starts at 6:30 p.m., after the peak hour. The northern emergency of the day before ran until 2 a.m."""
    m = california()
    assert m.logged(EVENING, "NP-15")["kind"].tolist() == ["Flex Alert", "transmission emergency"]
    assert m.logged(EVENING, "SP-15")["kind"].tolist() == ["Flex Alert"]
    assert m.logged(west("2022-08-20 18:00"), "SP-15")["kind"].tolist() == ["Flex Alert", "EEA 2"]
    assert m.seen("log", west("2022-08-12 17:00"), zone="SP-15") is True and m.seen("log", west("2022-08-12 17:00"), zone="NP-15") is False


def solar_state(evening: float) -> pd.DataFrame:
    """Two months in which demand runs 40% over its forecast, and wind and solar 900 MW under theirs, from 10 a.m. to 2 p.m. every
    day. The hour from 5 p.m. on August 20 misses by `evening`, and every other hour by 1."""
    ts = pd.date_range("2022-07-01", "2022-08-31 23:00", freq="h", tz="America/Los_Angeles")
    midday = np.isin(ts.hour, range(10, 15))
    df = pd.DataFrame({"ts_utc": ts.tz_convert("UTC"), "demand_miss": np.where(midday, 40.0, 1.0), "renewable_miss": np.where(midday, -900.0, -1.0)})
    df.loc[df["ts_utc"] == EVENING, ["demand_miss", "renewable_miss"]] = [evening, -evening]
    return df


def test_a_forecast_that_misses_every_midday_is_set_against_the_same_clock_hour():
    """Against all hours of the month, nothing in the evening could ever pass, however far off it was."""
    noon, own = west("2022-08-20 12:00"), {"demand_miss", "renewable_miss"}
    plain, by_hour = checks.Conditions("caiso", solar_state(10)), checks.Conditions("caiso", solar_state(10), by_hour=own)
    assert [plain.seen(k, EVENING) for k in ("demand", "renewables")] == [False, False]
    assert [by_hour.seen(k, EVENING) for k in ("demand", "renewables")] == [True, True]
    assert [by_hour.seen(k, noon) for k in ("demand", "renewables")] == [False, False]
    assert checks.Conditions("caiso", solar_state(1), by_hour=own).seen("demand", EVENING) is False


def test_the_same_clock_hour_needs_fifteen_days_of_its_own():
    df = solar_state(10)
    local = df["ts_utc"].dt.tz_convert("America/Los_Angeles")
    df.loc[(local.dt.hour == 17) & (local < "2022-08-06"), "demand_miss"] = np.nan             # 14 days are left before August 20
    assert checks.Conditions("caiso", df, by_hour={"demand_miss"}).seen("demand", EVENING) is None
    df.loc[df["ts_utc"] == west("2022-08-05 17:00"), "demand_miss"] = 1.0
    assert checks.Conditions("caiso", df, by_hour={"demand_miss"}).seen("demand", EVENING) is True


def test_ordinary_days_are_checked_at_the_events_own_location():
    m = california()
    events = pd.DataFrame({"peak_utc": [EVENING, EVENING], "peak5_utc": [pd.NaT, pd.NaT], "zone": ["SP-15", "NP-15"]})
    south, north = (checks.base_rate(m, events[events["zone"] == z], {pd.Timestamp("2022-08-20")}).set_index("key").loc["log"] for z in ("SP-15", "NP-15"))
    assert (south["ordinary_seen"], south["ordinary_n"]) == (1, 30)          # the warning in the south on August 12
    assert (north["ordinary_seen"], north["ordinary_n"]) == (1, 30)          # the emergency in the north on August 19
    assert list(checks.base_rate(m, events, set())["key"]) == list(checks.PUBLISHED["caiso"])
