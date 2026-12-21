"""Features for the models: what each one is, and that none of them sees past the deadline."""
import numpy as np
import pandas as pd
import pytest

import synth
from ppf import features


def utc(text: str) -> pd.Timestamp:
    return pd.Timestamp(text, tz="UTC")


def local(text: str, tz: str) -> pd.Timestamp:
    return pd.Timestamp(text, tz=tz).tz_convert("UTC")


def row(table: pd.DataFrame, zone: str, day: str, hour: int) -> pd.Series:
    hit = table[(table["zone"] == zone) & (table["local_date"] == pd.Timestamp(day)) & (table["local_hour"] == hour)]
    assert len(hit) == 1
    return hit.iloc[0]


def source(frame: pd.DataFrame, zone: str, day: str, hours=None) -> pd.DataFrame:
    hit = frame[(frame["zone"] == zone) & (frame["local_date"] == pd.Timestamp(day))]
    return hit if hours is None else hit[hit["local_hour"].isin(hours)]


# --- deadlines ------------------------------------------------------------------------------

@pytest.mark.parametrize("market, stamp", [
    ("nyiso", "2022-01-14 05:00-05:00"),
    ("pjm", "2022-01-14 11:00-05:00"),
    ("isone", "2022-01-14 10:30-05:00"),
    ("miso", "2022-01-14 10:30-05:00"),
    ("spp", "2022-01-14 09:30-06:00"),
    ("ercot", "2022-01-14 10:00-06:00"),
    ("caiso", "2022-01-14 10:00-08:00"),
])
def test_deadline_is_on_the_day_before_the_operating_day(market, stamp):
    got = features.deadline_utc(market, pd.DatetimeIndex(["2022-01-15"]))
    assert got[0] == pd.Timestamp(stamp).tz_convert("UTC")


def test_miso_deadline_follows_eastern_prevailing_time_in_summer():
    # 10:30 a.m. Eastern daylight time is 9:30 a.m. on MISO's standard-time clock
    got = features.deadline_utc("miso", pd.DatetimeIndex(["2022-07-15"]))
    assert got[0] == utc("2022-07-14 14:30")
    assert got[0].tz_convert("Etc/GMT+5").strftime("%H:%M") == "09:30"


def test_deadline_on_a_clock_change_day_uses_that_days_own_offset():
    # March 13, 2022 is the spring clock change. 5:00 a.m. that day is already daylight time.
    got = features.deadline_utc("nyiso", pd.DatetimeIndex(["2022-03-14", "2022-11-07"]))
    assert got[0] == utc("2022-03-13 09:00")
    assert got[1] == utc("2022-11-06 10:00")   # after the fall change, standard time


# --- what the price features are --------------------------------------------------------------

@pytest.fixture(scope="module")
def pjm():
    frame = synth.hourly("pjm", "2022-01-01", 75)
    X, P = features.build("pjm", frame)
    return frame, X, P


def test_one_feature_row_per_input_row(pjm):
    frame, X, P = pjm
    assert len(X) == len(frame)
    assert list(X["ts_utc"]) == list(frame["ts_utc"])
    assert set(features.PRICE_FEATURES) <= set(X.columns)
    assert list(P.columns) == features.PRICE_FEATURES


def test_day_ahead_lag_is_the_same_hour_one_day_back(pjm):
    frame, X, _ = pjm
    got = row(X, "A", "2022-02-10", 17)
    assert got["da_d1_h"] == source(frame, "A", "2022-02-09", [17])["da"].iloc[0]
    assert got["da_d1_mean"] == pytest.approx(source(frame, "A", "2022-02-09")["da"].mean())
    assert got["da_d1_max"] == source(frame, "A", "2022-02-09")["da"].max()
    assert got["da_d1_min"] == source(frame, "A", "2022-02-09")["da"].min()


def test_real_time_lag_is_two_days_back(pjm):
    frame, X, _ = pjm
    got = row(X, "B", "2022-02-10", 17)
    two_back = source(frame, "B", "2022-02-08")
    assert got["rt_d2_h"] == two_back[two_back["local_hour"] == 17]["rt"].iloc[0]
    assert got["rt_d2_mean"] == pytest.approx(two_back["rt"].mean())
    assert got["rt_d2_max"] == two_back["rt"].max()
    assert got["prem_d2_h"] == pytest.approx((two_back["rt"] - two_back["da"])[two_back["local_hour"] == 17].iloc[0])
    assert got["prem_d2_mean"] == pytest.approx((two_back["rt"] - two_back["da"]).mean())


def test_morning_features_stop_an_hour_before_the_deadline(pjm):
    # PJM's deadline is 11:00, so the last usable hour is the one that ends at 10:00
    frame, X, _ = pjm
    got = row(X, "A", "2022-02-10", 3)
    morning = source(frame, "A", "2022-02-09", range(0, 10))
    assert got["rt_am_mean"] == pytest.approx(morning["rt"].mean())
    assert got["prem_am_mean"] == pytest.approx((morning["rt"] - morning["da"]).mean())
    assert got["rt_am_last"] == morning[morning["local_hour"] == 9]["rt"].iloc[0]


def test_new_york_morning_features_use_four_hours():
    frame = synth.hourly("nyiso", "2022-01-01", 40)
    X, _ = features.build("nyiso", frame)
    got = row(X, "A", "2022-02-03", 12)
    morning = source(frame, "A", "2022-02-02", range(0, 4))
    assert got["rt_am_mean"] == pytest.approx(morning["rt"].mean())
    assert got["rt_am_last"] == morning[morning["local_hour"] == 3]["rt"].iloc[0]


def test_trailing_means_end_two_days_back(pjm):
    frame, X, _ = pjm
    got = row(X, "A", "2022-02-20", 8)
    prem = (frame["rt"] - frame["da"])[frame["zone"] == "A"]
    days = frame.loc[frame["zone"] == "A", "local_date"]
    hours = frame.loc[frame["zone"] == "A", "local_hour"]
    week = (days >= "2022-02-12") & (days <= "2022-02-18")
    month = (days >= "2022-01-20") & (days <= "2022-02-18")
    assert got["prem_7"] == pytest.approx(prem[week].groupby(days[week]).mean().mean())
    assert got["prem_h_7"] == pytest.approx(prem[week & (hours == 8)].mean())
    assert got["prem_h_30"] == pytest.approx(prem[month & (hours == 8)].mean())
    assert got["prem_sd_30"] == pytest.approx(prem[month].std(ddof=1), rel=1e-9)
    rt = frame.loc[frame["zone"] == "A", "rt"]
    assert got["rt_max_7"] == rt[week].max()
    da = frame.loc[frame["zone"] == "A", "da"]
    da_week = (days >= "2022-02-13") & (days <= "2022-02-19")
    assert got["da_7"] == pytest.approx(da[da_week].groupby(days[da_week]).mean().mean())


def test_market_features_average_across_locations(pjm):
    frame, X, _ = pjm
    a, b = row(X, "A", "2022-02-10", 5), row(X, "B", "2022-02-10", 5)
    assert a["mk_da_d1_mean"] == pytest.approx((a["da_d1_mean"] + b["da_d1_mean"]) / 2)
    assert a["mk_da_d1_mean"] == b["mk_da_d1_mean"]
    assert a["da_d1_rel"] == pytest.approx(a["da_d1_mean"] - a["mk_da_d1_mean"])
    assert a["mk_prem_d2_mean"] == pytest.approx((a["prem_d2_mean"] + b["prem_d2_mean"]) / 2)


def test_calendar_features(pjm):
    _, X, _ = pjm
    got = row(X, "A", "2022-01-17", 6)   # Martin Luther King Jr. Day, a Monday
    assert (got["hour"], got["dow"], got["month"], got["holiday"]) == (6, 0, 1, 1)
    assert row(X, "A", "2022-01-18", 6)["holiday"] == 0


def test_early_rows_have_no_trailing_values(pjm):
    _, X, _ = pjm
    first = row(X, "A", "2022-01-01", 4)
    assert np.isnan(first["da_d1_h"]) and np.isnan(first["prem_30"])
    assert np.isnan(row(X, "A", "2022-01-10", 4)["prem_30"])     # fewer than 15 days so far
    assert not np.isnan(row(X, "A", "2022-01-20", 4)["prem_30"])


# --- clock changes --------------------------------------------------------------------------

def test_spring_clock_change_leaves_the_missing_hour_empty():
    frame = synth.hourly("pjm", "2022-02-20", 30)
    X, _ = features.build("pjm", frame)
    # March 13 has no 2 a.m. hour, so nothing to look up for 2 a.m. on March 14
    assert np.isnan(row(X, "A", "2022-03-14", 2)["da_d1_h"])
    assert not np.isnan(row(X, "A", "2022-03-14", 3)["da_d1_h"])


def test_fall_clock_change_gives_the_repeated_hour_one_value():
    frame = synth.hourly("pjm", "2022-10-15", 30)
    X, _ = features.build("pjm", frame)
    twice = X[(X["zone"] == "A") & (X["local_date"] == "2022-11-06") & (X["local_hour"] == 1)]
    assert len(twice) == 2
    assert twice["da_d1_h"].nunique() == 1
    # and the day after looks up the mean of the two repeated hours
    both = source(frame, "A", "2022-11-06", [1])["da"]
    assert row(X, "A", "2022-11-07", 1)["da_d1_h"] == pytest.approx(both.mean())


# --- nothing from after the deadline ---------------------------------------------------------

def test_every_feature_was_public_before_the_deadline(pjm):
    frame, X, P = pjm
    deadline = features.deadline_utc("pjm", pd.DatetimeIndex(X["local_date"]))
    seconds = (deadline - pd.Timestamp("1970-01-01", tz="UTC")).total_seconds().to_numpy()
    for name in features.PRICE_FEATURES:
        if name in features.CALENDAR:
            continue
        known = X[name].notna().to_numpy()
        assert not np.isnan(P[name].to_numpy()[known]).any(), name
        assert (P[name].to_numpy()[known] < seconds[known]).all(), name


def test_check_public_refuses_a_feature_from_after_the_deadline(pjm):
    frame, X, P = pjm
    leaky_X, leaky_P = X.copy(), P.copy()
    leaky_X["rt_same_day"] = frame["rt"].to_numpy()
    leaky_P["rt_same_day"] = (frame["ts_utc"] + pd.Timedelta(hours=1)).astype("int64").to_numpy() / 1e9
    with pytest.raises(features.LookAhead, match="rt_same_day"):
        features.check_public("pjm", leaky_X, leaky_P)


def test_check_public_refuses_a_value_with_no_publication_time(pjm):
    _, X, P = pjm
    broken = P.copy()
    broken["da_d1_h"] = np.nan
    with pytest.raises(features.LookAhead, match="da_d1_h"):
        features.check_public("pjm", X, broken)


@pytest.mark.parametrize("market, start, day", [
    ("pjm", "2022-01-01", "2022-02-15"),
    ("nyiso", "2022-02-01", "2022-03-14"),     # the day after the spring clock change
    ("nyiso", "2022-10-01", "2022-11-07"),     # the day after the fall clock change
    ("miso", "2022-06-01", "2022-07-20"),      # daylight time: MISO's deadline is an hour earlier on its clock
    ("caiso", "2022-01-01", "2022-02-15"),
    ("spp", "2022-01-01", "2022-02-15"),
])
def test_features_do_not_move_when_later_data_changes(market, start, day):
    frame = synth.hourly(market, start, 60)
    X, _ = features.build(market, frame)
    deadline = features.deadline_utc(market, pd.DatetimeIndex([day]))[0]
    changed = frame.copy()
    late_rt = changed["ts_utc"] + pd.Timedelta(hours=2) > deadline
    late_da = changed["local_date"] >= pd.Timestamp(day)
    assert late_rt.any() and late_da.any()
    changed.loc[late_rt, "rt"] = changed.loc[late_rt, "rt"] * -7 + 1234.5
    changed.loc[late_da, "da"] = changed.loc[late_da, "da"] * 3 - 999.0
    X2, _ = features.build(market, changed)
    cols = [c for c in features.PRICE_FEATURES]
    before = X.loc[X["local_date"] == pd.Timestamp(day), cols].reset_index(drop=True)
    after = X2.loc[X2["local_date"] == pd.Timestamp(day), cols].reset_index(drop=True)
    assert len(before) >= 23
    pd.testing.assert_frame_equal(before, after)


def test_features_do_move_when_usable_data_changes():
    # the check above would pass for a builder that ignored its inputs, so show this one does not
    frame = synth.hourly("pjm", "2022-01-01", 60)
    X, _ = features.build("pjm", frame)
    deadline = features.deadline_utc("pjm", pd.DatetimeIndex(["2022-02-15"]))[0]
    changed = frame.copy()
    last_usable = (changed["ts_utc"] + pd.Timedelta(hours=2) <= deadline) & (changed["local_date"] == "2022-02-14")
    changed.loc[last_usable, "rt"] += 50.0
    X2, _ = features.build("pjm", changed)
    day = X["local_date"] == pd.Timestamp("2022-02-15")
    assert (X2.loc[day, "rt_am_mean"] - X.loc[day, "rt_am_mean"]).round(6).eq(50.0).all()


def test_same_input_gives_the_same_features(pjm):
    frame, X, P = pjm
    X2, P2 = features.build("pjm", frame.sample(frac=1.0, random_state=3))
    X2 = X2.sort_values(["zone", "ts_utc"], kind="stable").reset_index(drop=True)
    pd.testing.assert_frame_equal(X.sort_values(["zone", "ts_utc"], kind="stable").reset_index(drop=True), X2)


# --- New York's extra inputs ------------------------------------------------------------------

@pytest.fixture(scope="module")
def ny():
    frame = synth.hourly("nyiso", "2022-01-01", 60, zones=("WEST", "N.Y.C."))
    extras, files = synth.nyiso_extras(frame)
    X, P = features.build("nyiso", frame, extras=extras, forecasts=files)
    return frame, extras, files, X, P


def forecast(files, zone, file_date, day, tz="America/New_York"):
    local_day = files["ts_utc"].dt.tz_convert(tz).dt.tz_localize(None).dt.normalize()
    hit = files[(files["zone"] == zone) & (files["file_date"] == pd.Timestamp(file_date)) & (local_day == pd.Timestamp(day))]
    return hit.assign(local_hour=hit["ts_utc"].dt.tz_convert(tz).dt.hour)


def test_full_model_has_the_extra_columns(ny):
    _, _, _, X, P = ny
    assert set(features.FULL_FEATURES) <= set(X.columns)
    assert list(P.columns) == features.PRICE_FEATURES + features.FULL_FEATURES


def test_load_forecast_comes_from_the_file_dated_the_day_before(ny):
    _, _, files, X, _ = ny
    got = row(X, "WEST", "2022-02-10", 18)
    right = forecast(files, "WEST", "2022-02-09", "2022-02-10")
    wrong = forecast(files, "WEST", "2022-02-10", "2022-02-10")
    assert got["fc_h"] == right[right["local_hour"] == 18]["forecast_mw"].iloc[0]
    assert got["fc_h"] != wrong[wrong["local_hour"] == 18]["forecast_mw"].iloc[0]
    assert got["fc_peak"] == right["forecast_mw"].max()
    assert got["fc_mean"] == pytest.approx(right["forecast_mw"].mean())
    same_file_today = forecast(files, "WEST", "2022-02-09", "2022-02-09")
    assert got["fc_chg_h"] == pytest.approx(
        got["fc_h"] - same_file_today[same_file_today["local_hour"] == 18]["forecast_mw"].iloc[0])
    state = forecast(files, "NYISO", "2022-02-09", "2022-02-10")
    assert got["ny_fc_h"] == state[state["local_hour"] == 18]["forecast_mw"].iloc[0]
    assert got["ny_fc_peak"] == state["forecast_mw"].max()


def test_load_forecast_falls_back_to_an_older_file_when_one_is_missing():
    frame = synth.hourly("nyiso", "2022-01-01", 40, zones=("WEST",))
    extras, files = synth.nyiso_extras(frame)
    files = files[files["file_date"] != pd.Timestamp("2022-02-01")]
    X, _ = features.build("nyiso", frame, extras=extras, forecasts=files)
    older = forecast(files, "WEST", "2022-01-31", "2022-02-02")
    assert row(X, "WEST", "2022-02-02", 9)["fc_h"] == older[older["local_hour"] == 9]["forecast_mw"].iloc[0]


def test_recent_load_and_temperature_are_two_days_back(ny):
    frame, extras, _, X, _ = ny
    got = row(X, "N.Y.C.", "2022-02-10", 18)
    joined = frame.merge(extras, on=["zone", "ts_utc"])
    back = source(joined, "N.Y.C.", "2022-02-08")
    assert got["load_d2_h"] == pytest.approx(back[back["local_hour"] == 18]["load_mw"].iloc[0])
    assert got["load_d2_peak"] == pytest.approx(back["load_mw"].max())
    assert got["ny_load_d2_peak"] == pytest.approx(back["nyca_load_mw"].max())
    assert got["fc_vs_load"] == pytest.approx(got["fc_peak"] / got["load_d2_peak"])
    assert got["temp_d2_h"] == pytest.approx(back[back["local_hour"] == 18]["temp_f"].iloc[0])
    assert got["temp_d2_mean"] == pytest.approx(back["temp_f"].mean())
    assert got["temp_d2_max"] == pytest.approx(back["temp_f"].max())
    assert got["temp_d2_min"] == pytest.approx(back["temp_f"].min())
    morning = source(joined, "N.Y.C.", "2022-02-09", range(0, 4))
    assert got["temp_am_mean"] == pytest.approx(morning["temp_f"].mean())
    assert got["temp_am_last"] == pytest.approx(morning[morning["local_hour"] == 3]["temp_f"].iloc[0])


def test_full_features_were_public_before_the_deadline(ny):
    _, _, _, X, P = ny
    features.check_public("nyiso", X, P)     # raises if any was not
    deadline = features.deadline_utc("nyiso", pd.DatetimeIndex(X["local_date"]))
    seconds = (deadline - pd.Timestamp("1970-01-01", tz="UTC")).total_seconds().to_numpy()
    known = X["fc_h"].notna().to_numpy()
    assert known.sum() > 1000
    # a forecast file counts as public at noon the day before its date
    assert (seconds[known] - P["fc_h"].to_numpy()[known]).min() == pytest.approx(17 * 3600)


@pytest.mark.parametrize("day", ["2022-02-15", "2022-03-14"])
def test_full_features_do_not_move_when_later_data_changes(day):
    frame = synth.hourly("nyiso", "2022-01-20", 60, zones=("WEST", "N.Y.C."))
    extras, files = synth.nyiso_extras(frame)
    X, _ = features.build("nyiso", frame, extras=extras, forecasts=files)
    deadline = features.deadline_utc("nyiso", pd.DatetimeIndex([day]))[0]
    late = extras["ts_utc"] + pd.Timedelta(hours=2) > deadline
    extras2 = extras.copy()
    extras2.loc[late, ["load_mw", "nyca_load_mw", "temp_f"]] *= 9.0
    files2 = files.copy()
    late_file = files2["file_date"] >= pd.Timestamp(day)      # the file dated D posts after the deadline
    assert late.any() and late_file.any()
    files2.loc[late_file, "forecast_mw"] += 5000.0
    X2, _ = features.build("nyiso", frame, extras=extras2, forecasts=files2)
    before = X.loc[X["local_date"] == pd.Timestamp(day), features.FULL_FEATURES].reset_index(drop=True)
    after = X2.loc[X2["local_date"] == pd.Timestamp(day), features.FULL_FEATURES].reset_index(drop=True)
    # the only gap allowed is the hour the spring clock change skipped the day before
    assert before.notna().mean().min() > 0.95
    pd.testing.assert_frame_equal(before, after)
