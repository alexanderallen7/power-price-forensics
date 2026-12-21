"""Day-ahead minus real-time spread statistics."""
import numpy as np
import pandas as pd
import pytest
import statsmodels.api as sm

from ppf import spreads


def test_spread_is_day_ahead_minus_real_time():
    df = pd.DataFrame({"da": [50.0, 30.0], "rt": [40.0, 45.0]})
    assert list(spreads.spread(df)) == [10.0, -15.0]


def test_newey_west_matches_statsmodels():
    rng = np.random.default_rng(1)
    x = np.zeros(400)
    for i in range(1, 400):
        x[i] = 0.6 * x[i - 1] + rng.normal()
    x += 0.3
    mine = spreads.hac_mean_test(x, lags=7)
    ref = sm.OLS(x, np.ones_like(x)).fit(cov_type="HAC", cov_kwds={"maxlags": 7, "use_correction": False})
    assert mine["mean"] == pytest.approx(ref.params[0])
    assert mine["se"] == pytest.approx(ref.bse[0], rel=1e-9)
    assert mine["t"] == pytest.approx(ref.tvalues[0], rel=1e-9)


def test_newey_west_error_is_wider_than_the_naive_one_for_persistent_series():
    rng = np.random.default_rng(2)
    x = np.zeros(2000)
    for i in range(1, 2000):
        x[i] = 0.8 * x[i - 1] + rng.normal()
    naive = x.std(ddof=1) / np.sqrt(len(x))
    assert spreads.hac_mean_test(x, lags=7)["se"] > 1.5 * naive


def test_mean_test_ignores_missing_days():
    x = np.array([1.0, np.nan, 2.0, 3.0, np.nan, 2.0, 1.5, 2.5, 2.0, 1.0])
    out = spreads.hac_mean_test(x, lags=2)
    assert out["n"] == 8
    assert out["mean"] == pytest.approx(np.nanmean(x))


def test_benjamini_hochberg_textbook_example():
    p = np.array([0.001, 0.008, 0.039, 0.041, 0.042, 0.06, 0.074, 0.205, 0.212, 0.216])
    # At 5% with ten tests the cutoffs are 0.005, 0.010, 0.015, ... so only the first two pass.
    assert list(spreads.benjamini_hochberg(p, 0.05)) == [True, True] + [False] * 8


def test_benjamini_hochberg_keeps_original_order_and_skips_missing():
    p = np.array([0.9, 0.0001, np.nan, 0.01])
    assert list(spreads.benjamini_hochberg(p, 0.05)) == [False, True, False, True]


def hourly(days=60, da=40.0, rt=35.0, zone="Z"):
    ts = pd.date_range("2021-06-01 04:00", periods=days * 24, freq="h", tz="UTC")
    local = ts.tz_convert("America/New_York")
    return pd.DataFrame({"zone": zone, "ts_utc": ts, "local_date": local.tz_localize(None).normalize(),
                         "local_hour": local.hour, "local_year": local.year, "da": da, "rt": rt})


def test_summary_reports_mean_median_and_share_of_hours_with_day_ahead_above():
    df = hourly()
    df.loc[df["local_hour"] == 17, "rt"] = 100.0
    out = spreads.summary(df, ["zone"]).iloc[0]
    assert out["n"] == 60 * 24
    assert out["mean"] == pytest.approx((23 * 5.0 - 60.0) / 24)
    assert out["median"] == 5.0
    assert out["share_da_above"] == pytest.approx(23 / 24)
    assert out["mean_abs"] == pytest.approx((23 * 5.0 + 60.0) / 24)


def test_zone_hour_grid_finds_the_hour_with_a_real_gap_and_not_the_noise():
    rng = np.random.default_rng(3)
    df = hourly(days=400, da=40.0, rt=40.0)
    df["rt"] = df["rt"] + rng.normal(0, 10, len(df))
    df.loc[df["local_hour"] == 18, "rt"] += 8.0     # real-time runs $8 above day-ahead at 6 p.m.
    grid = spreads.zone_hour_grid(df)
    assert len(grid) == 24
    hit = grid.set_index("local_hour")
    assert hit.loc[18, "mean"] == pytest.approx(-8.0, abs=1.5)
    assert bool(hit.loc[18, "significant"])
    assert hit["significant"].sum() <= 2


def test_zone_test_uses_one_observation_per_day():
    df = hourly(days=50)
    out = spreads.zone_tests(df).iloc[0]
    assert out["n_days"] == 51 or out["n_days"] == 50   # the first UTC day straddles two local days
    assert out["mean"] == pytest.approx(5.0)
