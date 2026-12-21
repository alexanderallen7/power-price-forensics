"""Drivers of spike hours, and whether the day-ahead price warned of them."""
import numpy as np
import pandas as pd
import pytest

from ppf import drivers


def test_temperature_bins_match_the_plan():
    out = drivers.temp_bin(pd.Series([-5.0, 19.9, 20.0, 39.9, 40.0, 74.9, 75.0, 84.9, 85.0, 101.0]))
    assert list(out.astype(str)) == ["<20", "<20", "20-40", "20-40", "40-75", "40-75", "75-85", "75-85",
                                    ">=85", ">=85"]


def test_hour_blocks_match_the_plan():
    out = drivers.hour_block(pd.Series([0, 5, 6, 9, 10, 15, 16, 20, 21, 23]))
    assert list(out.astype(str)) == ["0-5", "0-5", "6-9", "6-9", "10-15", "10-15", "16-20", "16-20",
                                    "21-23", "21-23"]


def test_seasons_match_the_plan():
    out = drivers.season(pd.Series([12, 1, 2, 3, 5, 6, 8, 9, 11]))
    assert list(out.astype(str)) == ["winter", "winter", "winter", "spring", "spring", "summer", "summer",
                                    "fall", "fall"]


def test_forecast_error_is_actual_minus_forecast_as_a_percent_of_forecast():
    assert drivers.forecast_error_pct(pd.Series([21000.0]), pd.Series([20000.0])).iloc[0] == pytest.approx(5.0)
    assert drivers.forecast_error_pct(pd.Series([19000.0]), pd.Series([20000.0])).iloc[0] == pytest.approx(-5.0)


def test_percentile_rank_is_within_zone():
    df = pd.DataFrame({"zone": ["A"] * 4 + ["B"] * 4, "load": [1, 2, 3, 4, 100, 200, 300, 400]})
    out = drivers.rank_within(df, "load", "zone")
    assert list(out) == [0.25, 0.5, 0.75, 1.0, 0.25, 0.5, 0.75, 1.0]


def test_rate_by_bin_gives_rate_and_ratio_to_base():
    df = pd.DataFrame({
        "bin": pd.Categorical(["cold"] * 100 + ["mild"] * 1000, categories=["cold", "mild"]),
        "spike": [True] * 10 + [False] * 90 + [True] * 10 + [False] * 990,
    })
    out = drivers.rate_by_bin(df, "bin", base="mild").set_index("bin")
    assert out.loc["cold", "rate"] == pytest.approx(0.10)
    assert out.loc["mild", "rate"] == pytest.approx(0.01)
    assert out.loc["cold", "ratio_to_base"] == pytest.approx(10.0)
    assert out.loc["cold", "n"] == 100 and out.loc["cold", "spikes"] == 10


def test_logit_recovers_the_direction_and_rough_size_of_a_known_effect():
    rng = np.random.default_rng(4)
    n = 40000
    x = rng.normal(size=n)
    noise = rng.normal(size=n)
    logit = -4.0 + 1.0 * x
    y = rng.random(n) < 1 / (1 + np.exp(-logit))
    df = pd.DataFrame({"spike": y, "x": x, "noise": noise,
                       "day": np.repeat(np.arange(n // 20), 20), "zone": "A", "local_year": 2021})
    out = drivers.fit_logit(df, continuous=["x", "noise"], categorical={}, cluster="day").set_index("term")
    assert out.loc["x", "odds_ratio"] == pytest.approx(np.e, rel=0.15)
    assert out.loc["x", "ci_low"] > 1.0
    # A driver with no effect should land near an odds ratio of 1. (Its 95% interval misses 1 in
    # one draw out of twenty by construction, so the interval itself is not asserted.)
    assert 0.85 < out.loc["noise", "odds_ratio"] < 1.15


def hours(n=24 * 60):
    ts = pd.date_range("2021-01-01 05:00", periods=n, freq="h", tz="UTC")
    return pd.DataFrame({"zone": "Z", "ts_utc": ts,
                         "local_date": ts.tz_convert("America/New_York").tz_localize(None).normalize(),
                         "da": 40.0, "rt": 40.0})


def test_day_ahead_warning_scores_recall_and_precision():
    df = hours()
    late = df["local_date"] >= "2021-02-10"
    idx = df.index[late][:4]
    df.loc[idx, "rt"] = [500.0, 500.0, 500.0, 40.0]     # three real-time spike hours
    df.loc[idx, "da"] = [300.0, 60.0, 50.0, 250.0]      # day-ahead at spike level for the first and fourth
    out = drivers.day_ahead_warning(df)
    assert out["rt_spike_hours"] == 3
    assert out["da_spike_hours"] == 2
    assert out["hits"] == 1
    assert out["recall"] == pytest.approx(1 / 3)
    assert out["precision"] == pytest.approx(1 / 2)
    assert out["median_da_over_rt"] == pytest.approx(60.0 / 500.0)


def test_day_ahead_elevated_flag_uses_only_the_prior_thirty_days():
    df = hours()
    late = df["local_date"] >= "2021-02-10"
    idx = df.index[late][:2]
    df.loc[idx, "rt"] = [500.0, 500.0]
    df.loc[idx, "da"] = [41.0, 40.0]        # one a dollar above everything in the prior month, one not
    out = drivers.day_ahead_warning(df)
    assert out["elevated"] == 1
    assert out["elevated_share"] == pytest.approx(0.5)
