"""The exploratory model's extra inputs: demand, the operator's demand forecast and forecast
temperature (docs/plan.md, section 9). Each must have been public before the deadline."""
import numpy as np
import pandas as pd
import pytest

import synth
from ppf import features


def built(market: str, start: str = "2022-01-01", days: int = 60):
    frame = synth.hourly(market, start, days)
    more = synth.explore_inputs(frame, market)
    X, P = features.build(market, frame, more=more)
    return frame, more, X, P


def cell(table: pd.DataFrame, day: str, hour: int, name: str) -> float:
    hit = table[(table["local_date"] == pd.Timestamp(day)) & (table["local_hour"] == hour) & (table["zone"] == "A")]
    assert len(hit) == 1
    return float(hit[name].iloc[0])


def local_day(more: dict, market: str, key: str, day: str) -> pd.DataFrame:
    tz = synth.markets.MARKETS[market].tz
    frame = more[key]
    local = frame["ts_utc"].dt.tz_convert(tz)
    return frame[(local.dt.tz_localize(None).dt.normalize() == pd.Timestamp(day)).to_numpy()].assign(hour=local.dt.hour)


def test_there_are_sixteen_extra_inputs_and_none_is_a_price_input():
    assert len(features.EXPLORE_FEATURES) == 16
    assert not set(features.EXPLORE_FEATURES) & set(features.PRICE_FEATURES + features.FULL_FEATURES)


@pytest.mark.parametrize("market", ["nyiso", "ercot", "pjm", "miso", "spp", "caiso", "isone"])
def test_every_extra_input_was_public_before_the_deadline(market):
    _, _, X, P = built(market)
    features.check_public(market, X, P)                # raises if any value was public too late
    assert X[features.EXPLORE_FEATURES].notna().mean().min() > 0.4


def test_demand_two_days_back_is_the_same_hour_of_that_day():
    _, more, X, _ = built("pjm")
    src = local_day(more, "pjm", "demand", "2022-02-13")
    assert cell(X, "2022-02-15", 17, "ld_d2_h") == float(src.loc[src["hour"] == 17, "demand_mw"].iloc[0])
    assert cell(X, "2022-02-15", 17, "ld_d2_peak") == float(src["demand_mw"].max())
    assert cell(X, "2022-02-15", 3, "ld_d2_mean") == pytest.approx(float(src["demand_mw"].mean()))


def test_the_morning_demand_stops_two_hours_before_the_deadline():
    # PJM's deadline is 11:00 Eastern. An hour is public one hour after it ends and usable one
    # hour after that, so hours 0 to 8 of the day before count.
    _, more, X, _ = built("pjm")
    src = local_day(more, "pjm", "demand", "2022-02-14")
    assert cell(X, "2022-02-15", 12, "ld_am_mean") == pytest.approx(float(src.loc[src["hour"] <= 8, "demand_mw"].mean()))


@pytest.mark.parametrize("market, back", [("caiso", 1), ("pjm", 2), ("nyiso", 2), ("ercot", 2), ("spp", 2)])
def test_the_newest_public_demand_forecast_is_yesterdays_only_in_california(market, back):
    _, more, X, _ = built(market)
    day = pd.Timestamp("2022-02-15") - pd.Timedelta(days=back)
    src = local_day(more, market, "demand", str(day.date()))
    assert cell(X, "2022-02-15", 10, "ldfc_peak") == float(src["forecast_mw"].max())
    assert cell(X, "2022-02-15", 10, "ldfc_mean") == pytest.approx(float(src["forecast_mw"].mean()))


def test_the_forecast_error_is_actual_over_forecast_two_days_back():
    _, more, X, _ = built("pjm")
    src = local_day(more, "pjm", "demand", "2022-02-13")
    ratio = src["demand_mw"] / src["forecast_mw"]
    assert cell(X, "2022-02-15", 10, "ldfc_err_d2") == pytest.approx(float(ratio.mean()))
    at_peak = src.loc[src["forecast_mw"].idxmax()]
    assert cell(X, "2022-02-15", 10, "ldfc_err_peak_d2") == pytest.approx(float(at_peak["demand_mw"] / at_peak["forecast_mw"]))


def test_the_temperature_forecast_is_for_the_hour_being_predicted():
    _, more, X, _ = built("pjm")
    src = local_day(more, "pjm", "temps", "2022-02-15")
    assert cell(X, "2022-02-15", 17, "tf_h") == float(src.loc[src["hour"] == 17, "temp_f"].iloc[0])
    assert cell(X, "2022-02-15", 17, "tf_max") == float(src["temp_f"].max())
    before = local_day(more, "pjm", "temps", "2022-02-14")
    assert cell(X, "2022-02-15", 17, "tf_chg") == pytest.approx(float(src["temp_f"].mean() - before["temp_f"].mean()))


def test_a_temperature_forecast_published_too_late_is_refused():
    frame = synth.hourly("pjm", "2022-01-01", 40)
    more = synth.explore_inputs(frame, "pjm")
    more["temps"]["public_utc"] = more["temps"]["ts_utc"] - pd.Timedelta(hours=6)     # a same-day run
    with pytest.raises(features.LookAhead, match="tf_"):
        features.build("pjm", frame, more=more)


def test_extra_inputs_do_not_move_when_later_data_changes():
    frame = synth.hourly("pjm", "2022-01-01", 60)
    more = synth.explore_inputs(frame, "pjm")
    X, _ = features.build("pjm", frame, more=more)
    deadline = features.deadline_utc("pjm", pd.DatetimeIndex(["2022-02-15"]))[0]
    changed = {k: v.copy() for k, v in more.items()}
    late = changed["demand"]["ts_utc"] + pd.Timedelta(hours=2) > deadline
    changed["demand"].loc[late, ["demand_mw", "forecast_mw"]] *= 3.0
    X2, _ = features.build("pjm", frame, more=changed)
    day = X["local_date"] == pd.Timestamp("2022-02-15")
    names = [n for n in features.EXPLORE_FEATURES if n.startswith("ld")]
    pd.testing.assert_frame_equal(X.loc[day, names], X2.loc[day, names])


def test_the_price_inputs_are_unchanged_by_the_extra_ones():
    frame = synth.hourly("pjm", "2022-01-01", 40)
    plain, _ = features.build("pjm", frame)
    X, _ = features.build("pjm", frame, more=synth.explore_inputs(frame, "pjm"))
    pd.testing.assert_frame_equal(plain[features.PRICE_FEATURES], X[features.PRICE_FEATURES])
