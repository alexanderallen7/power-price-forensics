"""Scoring rules, trailing benchmarks and the tests behind the decision rule (docs/plan.md, Q9)."""
import numpy as np
import pandas as pd
import pytest

import synth
from ppf import scores


# --- scoring rules -----------------------------------------------------------------------------

def test_pinball_loss_by_hand():
    y = np.array([10.0, 10.0, 10.0])
    pred = np.array([8.0, 10.0, 13.0])
    # at the 90% quantile a forecast that is too low costs 0.9 per dollar, too high 0.1
    assert scores.pinball(y, pred, 0.9) == pytest.approx([1.8, 0.0, 0.3])
    assert scores.pinball(y, pred, 0.5) == pytest.approx([1.0, 0.0, 1.5])


def test_pinball_is_lowest_at_the_true_quantile():
    rng = np.random.default_rng(0)
    y = rng.normal(0, 1, 20000)
    true = np.quantile(y, 0.9)
    at = lambda level: scores.pinball(y, np.full_like(y, level), 0.9).mean()
    assert at(true) < at(true - 0.3) and at(true) < at(true + 0.3)


def test_brier_and_log_loss_by_hand():
    y = np.array([1.0, 0.0, 1.0])
    p = np.array([0.8, 0.3, 0.5])
    assert scores.brier(y, p) == pytest.approx([0.04, 0.09, 0.25])
    assert scores.log_loss(y, p) == pytest.approx([-np.log(0.8), -np.log(0.7), -np.log(0.5)])


def test_log_loss_clips_certain_forecasts():
    got = scores.log_loss(np.array([1.0, 0.0]), np.array([0.0, 1.0]))
    assert got == pytest.approx([-np.log(1e-6), -np.log(1e-6)])
    assert np.isfinite(got).all()


def test_reliability_has_ten_equal_bins_and_matches_a_calibrated_forecast():
    rng = np.random.default_rng(1)
    p = rng.uniform(0, 1, 50000)
    y = (rng.uniform(0, 1, 50000) < p).astype(float)
    table = scores.reliability(p, y)
    assert len(table) == 10
    assert table["n"].max() - table["n"].min() <= 1
    assert (table["mean_p"].diff().dropna() > 0).all()
    assert (table["mean_p"] - table["share"]).abs().max() < 0.03


def test_reliability_shows_an_overconfident_forecast():
    rng = np.random.default_rng(2)
    p = rng.uniform(0, 1, 50000)
    y = (rng.uniform(0, 1, 50000) < 0.5).astype(float)      # the truth is a coin flip
    table = scores.reliability(p, y)
    assert table["share"].between(0.45, 0.55).all()
    assert table["mean_p"].iloc[-1] > 0.9


def test_coverage_counts_outcomes_inside_the_band():
    y = np.array([1.0, 2.0, 3.0, 4.0])
    assert scores.coverage(y, np.full(4, 1.5), np.full(4, 3.0)) == 0.5
    assert scores.coverage(y, np.full(4, 1.0), np.full(4, 4.0)) == 1.0


# --- trailing benchmarks ------------------------------------------------------------------------

def test_trailing_benchmark_uses_the_window_ending_two_days_back():
    frame = synth.hourly("pjm", "2022-01-01", 40)
    frame["prem"] = frame["rt"] - frame["da"]
    got = scores.trailing_benchmark("pjm", frame, days=10, need=5).set_index(["zone", "local_date"])
    day = pd.Timestamp("2022-02-01")
    a = frame[(frame["zone"] == "A") & (frame["local_date"] >= "2022-01-21") & (frame["local_date"] <= "2022-01-30")]
    row = got.loc[("A", day)]
    assert row["bench_q50"] == pytest.approx(np.quantile(a["prem"], 0.5))
    assert row["bench_q95"] == pytest.approx(np.quantile(a["prem"], 0.95))
    assert row["bench_q05"] == pytest.approx(np.quantile(a["prem"], 0.05))
    assert row["base_up"] == pytest.approx((a["prem"] > 0).mean())
    assert row["base_up10"] == pytest.approx((a["prem"] > 10).mean())
    assert row["base_down10"] == pytest.approx((a["prem"] < -10).mean())


def test_trailing_benchmark_needs_enough_days():
    frame = synth.hourly("pjm", "2022-01-01", 40)
    frame["prem"] = frame["rt"] - frame["da"]
    got = scores.trailing_benchmark("pjm", frame, days=10, need=5).set_index(["zone", "local_date"])
    assert np.isnan(got.loc[("A", pd.Timestamp("2022-01-05")), "bench_q50"])     # three days of history
    assert np.isnan(got.loc[("A", pd.Timestamp("2022-01-05")), "base_up"])
    assert not np.isnan(got.loc[("A", pd.Timestamp("2022-01-07")), "bench_q50"])  # five


def test_trailing_benchmark_ignores_the_day_itself_and_the_day_before():
    frame = synth.hourly("pjm", "2022-01-01", 40)
    frame["prem"] = frame["rt"] - frame["da"]
    before = scores.trailing_benchmark("pjm", frame, days=10, need=5)
    changed = frame.copy()
    changed.loc[changed["local_date"] >= "2022-01-31", "prem"] = 9999.0
    after = scores.trailing_benchmark("pjm", changed, days=10, need=5)
    day = before["local_date"] == pd.Timestamp("2022-02-01")
    pd.testing.assert_frame_equal(before[day].reset_index(drop=True), after[day].reset_index(drop=True))


def test_plan_windows_are_a_year_with_half_a_year_needed():
    assert (scores.BENCH_DAYS, scores.BENCH_MIN_DAYS) == (365, 180)
    assert (scores.BOOT_DRAWS, scores.CLIP) == (2000, 1e-6)


# --- the two tests in the decision rule ----------------------------------------------------------

def daily(values, start="2022-01-01"):
    return pd.Series(values, index=pd.date_range(start, periods=len(values), freq="D"))


def test_diebold_mariano_sees_a_real_improvement():
    rng = np.random.default_rng(3)
    market = daily(10 + rng.normal(0, 1, 400))
    better = market - 0.5 + rng.normal(0, 0.5, 400)
    got = scores.diebold_mariano(market, better)
    assert got["mean"] == pytest.approx((market - better).mean())
    assert got["mean"] > 0 and got["p"] < 0.001 and got["n"] == 400


def test_diebold_mariano_finds_nothing_between_equal_forecasts():
    rng = np.random.default_rng(4)
    a = daily(10 + rng.normal(0, 1, 400))
    b = daily(10 + rng.normal(0, 1, 400))
    assert scores.diebold_mariano(a, b)["p"] > 0.05


def test_diebold_mariano_is_two_sided():
    rng = np.random.default_rng(5)
    market = daily(10 + rng.normal(0, 1, 400))
    worse = market + 0.5
    got = scores.diebold_mariano(market, worse)
    assert got["mean"] < 0 and got["p"] < 0.001


def test_brier_skill_is_zero_for_the_benchmark_itself_and_positive_for_a_better_forecast():
    rng = np.random.default_rng(6)
    n_days, per_day = 300, 24
    days = np.repeat(np.arange(n_days), per_day)
    truth = rng.uniform(0.2, 0.8, n_days * per_day)
    y = (rng.uniform(0, 1, len(truth)) < truth).astype(float)
    base = np.full(len(y), y.mean())
    same = scores.brier_skill(y, base, base, days)
    assert same["bss"] == 0 and same["lo"] == 0 and same["hi"] == 0
    good = scores.brier_skill(y, truth, base, days)
    assert good["bss"] > 0.05 and good["lo"] > 0 and good["lo"] < good["bss"] < good["hi"]
    bad = scores.brier_skill(y, 1 - truth, base, days)
    assert bad["hi"] < 0


def test_brier_skill_interval_is_repeatable_and_resamples_whole_days():
    rng = np.random.default_rng(7)
    days = np.repeat(np.arange(200), 24)
    y = (rng.uniform(0, 1, len(days)) < 0.5).astype(float)
    p = np.clip(0.5 + rng.normal(0, 0.1, len(days)), 0.01, 0.99)
    base = np.full(len(y), 0.5)
    one, two = scores.brier_skill(y, p, base, days), scores.brier_skill(y, p, base, days)
    assert one == two
    # Give every hour of a day the same outcome and forecast. Days are then the only independent
    # unit, and an interval that resampled hours would come out far too narrow.
    day_y = (rng.uniform(0, 1, 200) < 0.5).astype(float)
    day_p = np.clip(0.5 + 0.2 * (day_y - 0.5) + rng.normal(0, 0.2, 200), 0.01, 0.99)
    clustered = scores.brier_skill(np.repeat(day_y, 24), np.repeat(day_p, 24), base, days)
    single = scores.brier_skill(day_y, day_p, np.full(200, 0.5), np.arange(200))
    assert clustered["lo"] == pytest.approx(single["lo"]) and clustered["hi"] == pytest.approx(single["hi"])


def test_daily_loss_is_the_mean_over_a_days_rows():
    days = pd.to_datetime(["2022-01-01", "2022-01-01", "2022-01-02"])
    got = scores.daily_mean(np.array([1.0, 3.0, 5.0]), days)
    assert list(got.index) == list(pd.to_datetime(["2022-01-01", "2022-01-02"]))
    assert list(got) == [2.0, 5.0]


# --- a base rate that knows yesterday's price level (added after the first results) --------------

def level_market(days=400, seed=0):
    """Day-ahead is $20 or $80 for a whole day. Real time lands $15 under day-ahead on the day
    after an $80 day and $2 over it otherwise, so yesterday's price says which is coming."""
    frame = synth.hourly("pjm", "2022-01-01", days, zones=("A",), seed=seed)
    day = (frame["local_date"] - frame["local_date"].min()).dt.days.to_numpy()
    high = np.random.default_rng(seed).random(days + 1) < 0.5
    frame["da"] = np.where(high[day], 80.0, 20.0)
    frame["after_high"] = np.r_[False, high][day]
    frame["prem"] = np.where(frame["after_high"], -15.0, 2.0)
    frame["rt"] = frame["da"] + frame["prem"]
    return frame


FIRST_LEVEL = pd.Timestamp("2022-08-01")


def test_level_rates_follow_yesterdays_price():
    frame = level_market()
    rates = scores.level_rates(frame, first=FIRST_LEVEL)
    assert rates["local_date"].min() == FIRST_LEVEL and len(rates) == (frame["local_date"] >= FIRST_LEVEL).sum()
    got = frame.merge(rates, on=["zone", "ts_utc", "local_date"])
    assert got.loc[got["after_high"], "level_down10"].min() > 0.99
    assert got.loc[~got["after_high"], "level_down10"].max() < 0.01
    assert got.loc[~got["after_high"], "level_up"].min() > 0.99
    assert got["level_up10"].max() == 0.0
    # a rate that ignores the level sits near a half all the time
    flat = scores.trailing_benchmark("pjm", frame, only_from=FIRST_LEVEL)
    assert flat["base_down10"].dropna().between(0.35, 0.65).all()


def test_level_rates_for_a_block_ignore_what_happened_from_the_day_before_it():
    frame = level_market()
    base = scores.level_rates(frame, first=FIRST_LEVEL)
    changed = frame.copy()
    changed.loc[changed["local_date"] >= FIRST_LEVEL - pd.Timedelta(days=1), "prem"] = 99.0
    again = scores.level_rates(changed, first=FIRST_LEVEL)
    first_block = (base["local_date"] < "2022-11-01").to_numpy()
    pd.testing.assert_frame_equal(base[first_block], again[first_block])
    assert not base[~first_block].equals(again[~first_block])


def test_level_rates_fall_back_to_the_plain_rate_without_yesterdays_price():
    frame = level_market()
    frame.loc[frame["local_date"] == "2022-08-09", "da"] = np.nan
    rates = scores.level_rates(frame, first=FIRST_LEVEL)
    day = rates[rates["local_date"] == "2022-08-10"]
    cut = FIRST_LEVEL - pd.Timedelta(days=2)
    window = frame[(frame["local_date"] <= cut) & (frame["local_date"] > cut - pd.Timedelta(days=scores.BENCH_DAYS))]
    assert day["level_down10"].nunique() == 1
    assert day["level_down10"].iloc[0] == pytest.approx((window["prem"] < -10).mean())


def test_level_rates_use_five_buckets_of_the_trailing_year():
    assert scores.LEVEL_BUCKETS == 5
    frame = synth.hourly("pjm", "2022-01-01", 300, zones=("A",), seed=3)
    frame["prem"] = frame["rt"] - frame["da"]
    rates = scores.level_rates(frame, first=FIRST_LEVEL)
    assert rates["level_up"].nunique() <= 5 + 1          # five buckets, plus the fallback
    assert rates[["level_up", "level_up10", "level_down10"]].notna().all().all()
