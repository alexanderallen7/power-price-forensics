"""Spike rule S1/H1 from docs/plan.md, on small synthetic series where the answer is known."""
import numpy as np
import pandas as pd
import pytest

from ppf import spikes


def series(zone="Z", start="2021-01-01", days=40, per_day=24, price=50.0):
    ts = pd.date_range(start, periods=days * per_day, freq=f"{24 * 60 // per_day}min", tz="UTC")
    return pd.DataFrame({"zone": zone, "ts_utc": ts, "local_date": ts.tz_localize(None).normalize(),
                         "lbmp": price})


def test_baseline_is_the_median_of_the_prior_thirty_days():
    df = series(price=50.0)
    df.loc[df["local_date"] >= "2021-01-21", "lbmp"] = 80.0
    base = spikes.daily_baseline(df).set_index("local_date")["baseline"]
    # On Feb 5 the prior 30 days are Jan 6 to Feb 4: 15 days at 50 and 15 days at 80.
    assert base[pd.Timestamp("2021-02-05")] == pytest.approx(65.0)
    assert base[pd.Timestamp("2021-02-09")] == pytest.approx(80.0)


def test_baseline_never_uses_the_day_it_applies_to():
    df = series()
    before = spikes.daily_baseline(df).set_index("local_date")["baseline"]
    df.loc[df["local_date"] == "2021-02-05", "lbmp"] = 9000.0
    after = spikes.daily_baseline(df).set_index("local_date")["baseline"]
    assert after[pd.Timestamp("2021-02-05")] == before[pd.Timestamp("2021-02-05")]


def test_baseline_is_undefined_without_enough_history():
    base = spikes.daily_baseline(series(days=40)).set_index("local_date")["baseline"]
    assert np.isnan(base[pd.Timestamp("2021-01-01")])
    assert np.isnan(base[pd.Timestamp("2021-01-15")])   # 14 prior days
    assert base[pd.Timestamp("2021-01-16")] == 50.0     # 15 prior days


def test_baselines_are_kept_separate_by_zone():
    df = pd.concat([series("A", price=20.0), series("B", price=90.0)])
    base = spikes.daily_baseline(df).set_index(["zone", "local_date"])["baseline"]
    assert base[("A", pd.Timestamp("2021-02-01"))] == 20.0
    assert base[("B", pd.Timestamp("2021-02-01"))] == 90.0


@pytest.mark.parametrize("baseline,expected", [(30.0, 200.0), (66.0, 200.0), (100.0, 300.0), (-5.0, 200.0)])
def test_threshold_is_the_larger_of_the_floor_and_three_times_baseline(baseline, expected):
    assert spikes.threshold(np.array([baseline]))[0] == pytest.approx(expected)


def test_threshold_is_undefined_when_baseline_is():
    assert np.isnan(spikes.threshold(np.array([np.nan]))[0])


def test_a_price_exactly_at_the_threshold_is_a_spike_and_a_cent_below_is_not():
    df = series()
    day = df["local_date"] == "2021-02-05"
    df.loc[day & (df["ts_utc"].dt.hour == 3), "lbmp"] = 200.00
    df.loc[day & (df["ts_utc"].dt.hour == 4), "lbmp"] = 199.99
    out = spikes.flag(df)
    assert out.loc[day & (out["ts_utc"].dt.hour == 3), "spike"].all()
    assert not out.loc[day & (out["ts_utc"].dt.hour == 4), "spike"].any()
    assert out["spike"].sum() == 1


def test_no_spikes_are_flagged_while_the_baseline_is_undefined():
    df = series()
    df.loc[df["local_date"] == "2021-01-03", "lbmp"] = 5000.0
    assert spikes.flag(df)["spike"].sum() == 0


def test_expensive_fuel_periods_raise_the_bar():
    df = series(price=150.0)
    df.loc[(df["local_date"] == "2021-02-05") & (df["ts_utc"].dt.hour == 3), "lbmp"] = 400.0
    df.loc[(df["local_date"] == "2021-02-05") & (df["ts_utc"].dt.hour == 4), "lbmp"] = 450.0
    out = spikes.flag(df)
    assert out["spike"].sum() == 1          # 3 x 150 = 450, so only the 450 hour counts
    assert out.loc[out["spike"], "threshold"].iloc[0] == 450.0


def test_severity_tiers():
    assert list(spikes.tier(np.array([250.0, 499.99, 500.0, 999.99, 1000.0, 2500.0]))) == [0, 0, 1, 1, 2, 2]


def spike_rows(minutes, zone="Z", price=300.0):
    base = pd.Timestamp("2021-06-01 12:00", tz="UTC")
    return pd.DataFrame({"zone": zone, "ts_utc": [base + pd.Timedelta(minutes=m) for m in minutes],
                         "lbmp": price})


def test_spike_intervals_up_to_fifteen_minutes_apart_form_one_event():
    ev = spikes.events(spike_rows([0, 5, 20]))
    assert len(ev) == 1
    assert ev["n_intervals"].iloc[0] == 3
    assert ev["minutes"].iloc[0] == 25      # first interval start to last interval end


def test_a_twenty_minute_gap_starts_a_new_event():
    ev = spikes.events(spike_rows([0, 5, 25]))
    assert list(ev["n_intervals"]) == [2, 1]


def test_events_do_not_merge_across_zones():
    ev = spikes.events(pd.concat([spike_rows([0, 5], "A"), spike_rows([5, 10], "B")]))
    assert len(ev) == 2
    assert set(ev["zone"]) == {"A", "B"}


def test_event_reports_peak_and_mean_price():
    rows = spike_rows([0, 5, 10])
    rows["lbmp"] = [300.0, 900.0, 600.0]
    ev = spikes.events(rows).iloc[0]
    assert ev["peak"] == 900.0
    assert ev["mean"] == pytest.approx(600.0)
    assert ev["start_utc"] == pd.Timestamp("2021-06-01 12:00", tz="UTC")


def test_fixed_level_rule_ignores_the_baseline():
    df = series(price=150.0)
    df.loc[df.index[:3], "lbmp"] = [199.99, 200.0, 201.0]
    assert spikes.fixed_level(df).sum() == 2


def test_percentile_rule_flags_about_one_percent_in_every_zone_month():
    rng = np.random.default_rng(0)
    df = pd.concat([series("A", days=59, per_day=288), series("B", days=59, per_day=288)])
    df["lbmp"] = rng.lognormal(3.5, 0.6, len(df))
    df["ym"] = df["local_date"].dt.to_period("M").astype(str)
    share = spikes.monthly_percentile(df).groupby([df["zone"], df["ym"]]).mean()
    assert ((share > 0.009) & (share < 0.011)).all()
