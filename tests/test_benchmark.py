"""The benchmark against the day-ahead price and the decision rule (docs/plan.md, Q9)."""
import numpy as np
import pandas as pd
import pytest
from scipy import stats

import synth
from ppf import benchmark, model
from ppf.results import Results

FIRST = "2022-08-01"
Z = stats.norm.ppf(model.QUANTILES)


def market_and_forecast(skill: float, days: int = 420, seed: int = 0, sd: float = 8.0):
    """A made-up market and a forecast that knows `skill` of the premium's swing.

    The premium is a slow daily swing plus noise. The forecast sees the swing scaled by `skill`,
    so 1.0 is as good as a forecast can be here and 0.0 knows nothing.
    """
    def premium(f, rng):
        day = (f["local_date"] - f["local_date"].min()).dt.days
        return 6.0 * np.sin(day / 9.0) + rng.normal(0, sd, len(f))
    frame = synth.hourly("pjm", "2021-08-01", days, seed=seed, premium=premium)
    frame["prem"] = frame["rt"] - frame["da"]
    day = (frame["local_date"] - frame["local_date"].min()).dt.days
    known = skill * 6.0 * np.sin(day / 9.0)
    preds = frame[["zone", "ts_utc", "local_date", "local_hour", "da", "rt", "prem"]].copy()
    preds["prem_mean"] = known
    preds["price_mean"] = preds["da"] * 0 + 30.0
    preds["price_q50"] = 30.0
    width = sd if skill else np.sqrt(sd ** 2 + 18.0)
    for q, z in zip(model.QUANTILES, Z):
        preds[model.qname(q)] = known + z * width
    preds["p_up"] = stats.norm.cdf(known / width)
    preds["p_up10"] = stats.norm.sf((10 - known) / width)
    preds["p_down10"] = stats.norm.cdf((-10 - known) / width)
    return frame, preds[preds["local_date"] >= FIRST].reset_index(drop=True)


@pytest.fixture(scope="module")
def skilled():
    frame, preds = market_and_forecast(1.0)
    return frame, preds, benchmark.evaluate("pjm", preds, frame)


@pytest.fixture(scope="module")
def clueless():
    frame, preds = market_and_forecast(0.0)
    return frame, preds, benchmark.evaluate("pjm", preds, frame)


def test_point_errors_by_hand(skilled):
    _, preds, ev = skilled
    assert ev["n_hours"] == len(preds)
    assert ev["n_days"] == preds["local_date"].nunique()
    assert ev["first"] == pd.Timestamp(FIRST) and ev["last"] == preds["local_date"].max()
    assert ev["mae_da"] == pytest.approx(preds["prem"].abs().mean())
    assert ev["mae_model"] == pytest.approx((preds["prem"] - preds["prem_mean"]).abs().mean())
    assert ev["mae_median"] == pytest.approx((preds["prem"] - preds["prem_q50"]).abs().mean())
    assert ev["mae_price_mean"] == pytest.approx((preds["rt"] - 30.0).abs().mean())
    assert ev["rmse_da"] == pytest.approx(np.sqrt((preds["prem"] ** 2).mean()))
    assert ev["rmse_model"] == pytest.approx(np.sqrt(((preds["prem"] - preds["prem_mean"]) ** 2).mean()))
    assert ev["mae_change"] == pytest.approx(ev["mae_model"] / ev["mae_da"] - 1)


def test_a_forecast_that_knows_the_swing_beats_the_day_ahead_price(skilled):
    _, _, ev = skilled
    assert ev["mae_model"] < ev["mae_da"]
    assert ev["dm"]["mean"] > 0 and ev["dm"]["p"] < 0.01
    assert ev["pinball_model"] < ev["pinball_bench"]
    assert ev["events"]["up"]["bss"] > 0 and ev["events"]["up"]["lo"] > 0
    assert ev["events"]["up"]["logloss_model"] < ev["events"]["up"]["logloss_base"]


def test_a_forecast_that_knows_nothing_does_not(clueless):
    _, _, ev = clueless
    assert ev["mae_model"] == pytest.approx(ev["mae_da"])
    assert ev["dm"]["mean"] == pytest.approx(0.0)
    assert not ev["events"]["up"]["lo"] > 0


def test_quantile_bands_cover_what_they_say(skilled):
    _, _, ev = skilled
    assert ev["cover90_model"] == pytest.approx(0.90, abs=0.02)
    assert ev["cover50_model"] == pytest.approx(0.50, abs=0.03)
    assert 0.8 < ev["cover90_bench"] <= 1.0


def test_event_rates_and_reliability_tables(skilled):
    _, preds, ev = skilled
    assert ev["events"]["up"]["rate"] == pytest.approx((preds["prem"] > 0).mean())
    assert ev["events"]["up10"]["rate"] == pytest.approx((preds["prem"] > 10).mean())
    assert ev["events"]["down10"]["rate"] == pytest.approx((preds["prem"] < -10).mean())
    table = ev["reliability"]
    assert set(table["event"]) == {"up", "up10", "down10"}
    assert (table.groupby("event").size() == 10).all()
    up = table[table["event"] == "up"]
    assert (up["mean_p"] - up["share"]).abs().max() < 0.06


def test_monthly_and_hourly_tables(skilled):
    _, preds, ev = skilled
    months = ev["by_month"]
    assert list(months["month"]) == sorted(months["month"])
    assert months["n"].sum() == len(preds)
    first = preds[preds["local_date"] < "2022-09-01"]
    assert months.iloc[0]["mae_da"] == pytest.approx(first["prem"].abs().mean())
    hours = ev["by_hour"]
    assert list(hours["hour"]) == list(range(24))
    assert hours.iloc[5]["prem"] == pytest.approx(preds[preds["local_hour"] == 5]["prem"].mean())
    assert hours.iloc[5]["predicted"] == pytest.approx(preds[preds["local_hour"] == 5]["prem_mean"].mean())


def test_rows_without_an_outcome_or_a_benchmark_are_left_out():
    frame, preds = market_and_forecast(1.0)
    preds.loc[preds["local_date"] == "2022-08-05", ["rt", "prem"]] = np.nan
    ev = benchmark.evaluate("pjm", preds, frame)
    assert ev["n_hours"] == len(preds) - 48
    # with a benchmark window longer than the history, nothing can be scored
    with pytest.raises(ValueError, match="nothing to score"):
        benchmark.evaluate("pjm", preds, frame[frame["local_date"] >= "2022-07-15"])


def test_numbers_added_after_the_first_results(skilled):
    _, preds, ev = skilled
    assert ev["corr"] == pytest.approx(np.corrcoef(preds["prem"], preds["prem_mean"])[0, 1])
    assert ev["pred_min"] == pytest.approx(preds["prem_mean"].min())
    assert ev["pred_max"] == pytest.approx(preds["prem_mean"].max())
    assert ev["mean_prem"] == pytest.approx(preds["prem"].mean())
    assert ev["mean_pred"] == pytest.approx(preds["prem_mean"].mean())
    # day-ahead moved by last year's median gap: a forecast with no model in it
    assert ev["mae_shift"] > 0 and ev["mae_shift"] != ev["mae_da"]
    for name in model.EVENTS:
        assert {"bss_level", "bss_vs_level"} <= set(ev["events"][name])
    # this made-up premium has nothing to do with yesterday's price, so a rate that knows the
    # price level is no better than one that does not, and the skilled forecast beats both
    assert abs(ev["events"]["up"]["bss_level"]) < 0.03
    assert ev["events"]["up"]["bss_vs_level"] > 0.02


# --- the decision rule ----------------------------------------------------------------------------

def fake(mean, p, lo, change=-0.02):
    return {"dm": {"mean": mean, "p": p}, "events": {"up": {"lo": lo, "bss": lo + 0.01, "hi": lo + 0.02}},
            "mae_change": change}


def test_rule_needs_both_parts():
    got = benchmark.decide({"a": fake(0.5, 0.001, 0.01), "b": fake(0.5, 0.001, -0.01),
                            "c": fake(0.5, 0.6, 0.01), "d": fake(-0.5, 0.001, 0.01)})
    assert got["a"] == {"rule1": True, "rule2": True, "adds": True, "worse": False, "tripwire": False}
    assert got["d"]["worse"] and not got["c"]["worse"]          # worse needs the test to pass too
    assert got["b"]["rule1"] and not got["b"]["rule2"] and not got["b"]["adds"]
    assert not got["c"]["rule1"] and got["c"]["rule2"] and not got["c"]["adds"]
    assert not got["d"]["rule1"] and not got["d"]["adds"]       # significant, but the model is the worse one


def test_rule_one_controls_the_false_discovery_rate_across_markets():
    # 0.04 passes alone and fails among seven tests where it is the smallest
    assert benchmark.decide({"a": fake(0.5, 0.04, 0.01)})["a"]["rule1"]
    seven = {name: fake(0.5, p, 0.01) for name, p in zip("abcdefg", [0.04, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8])}
    assert not benchmark.decide(seven)["a"]["rule1"]


def test_tripwire_goes_off_on_an_improvement_over_ten_percent():
    got = benchmark.decide({"a": fake(0.5, 0.001, 0.01, change=-0.11), "b": fake(0.5, 0.001, 0.01, change=-0.09)})
    assert got["a"]["tripwire"] and not got["b"]["tripwire"]
    assert benchmark.TRIPWIRE_MAE == 0.10


# --- what gets registered ---------------------------------------------------------------------------

def test_register_writes_the_numbers_a_page_needs(skilled, tmp_path):
    _, _, ev = skilled
    res = Results(tmp_path / "results.json")
    verdict = benchmark.decide({"pjm": ev})["pjm"]
    benchmark.register(res, "model.pjm", "PJM", ev, verdict)
    assert res.value("model.pjm.mae_da") == pytest.approx(ev["mae_da"])
    assert res.text("model.pjm.mae_da").startswith("$")
    assert res.text("model.pjm.mae_change").endswith("%")
    assert res.text("model.pjm.adds") == "yes"
    assert res.value("model.pjm.up.bss") == pytest.approx(ev["events"]["up"]["bss"])
    for key in ("n_hours", "n_days", "first", "last", "mae_model", "mae_median", "mae_price_mean", "mae_price_median",
                "rmse_da", "rmse_model", "dm_p", "pinball_model", "pinball_bench", "pinball_change", "cover90_model",
                "cover50_model", "rule1", "rule2", "up.rate", "up.brier_model", "up.brier_base", "up.bss_lo",
                "up.bss_hi", "up10.bss", "down10.bss", "up.logloss_model", "up.logloss_base", "mae_shift", "mae_shift_change",
                "corr", "pred_min", "pred_max", "mean_prem", "mean_pred", "down10.bss_level", "down10.bss_vs_level",
                "up.bss_level", "quarters", "quarters_worse"):
        assert f"model.pjm.{key}" in res.entries, key
    assert (res.value("model.pjm.quarters_worse"), res.value("model.pjm.quarters")) == benchmark.quarters_worse(ev)


# --- do the two prices share a clock? -------------------------------------------------------------

def shaped_market(shift_hours: int = 0):
    frame = synth.hourly("pjm", "2022-01-01", 120, zones=("A", "B"), seed=2, premium=lambda f, rng: rng.normal(0, 3, len(f)))
    if shift_hours:
        frame["rt"] = frame.groupby("zone")["rt"].shift(shift_hours)
    return frame


def test_lag_check_peaks_at_the_same_hour_when_the_prices_line_up():
    got = benchmark.lag_check(shaped_market())
    assert set(got) == {-1, 0, 1}
    assert got[0] > got[-1] and got[0] > got[1] and got[0] > 0.5


def test_lag_check_catches_a_real_time_series_that_is_an_hour_late():
    got = benchmark.lag_check(shaped_market(shift_hours=1))
    assert got[1] > got[0]


# --- the numbers that sum up all the markets --------------------------------------------------------

def test_summary_counts_markets_and_quarters(skilled, clueless, tmp_path):
    evals = {"pjm": skilled[2], "ercot": clueless[2]}
    res = Results(tmp_path / "results.json")
    benchmark.register_summary(res, evals, benchmark.decide(evals))
    assert res.value("model.summary.markets") == 2
    assert res.value("model.summary.adds") == 1
    assert res.value("model.summary.corr_low") == pytest.approx(min(e["corr"] for e in evals.values()))
    assert res.value("model.summary.corr_high") == pytest.approx(max(e["corr"] for e in evals.values()))
    quarters = sum(benchmark.quarters_worse(e)[1] for e in evals.values())
    worse = sum(benchmark.quarters_worse(e)[0] for e in evals.values())
    assert res.value("model.summary.quarters") == quarters and quarters >= 2
    assert res.value("model.summary.quarters_worse") == worse
    assert benchmark.quarters_worse(skilled[2])[0] == 0             # a forecast that knows the swing helps every quarter
    gains = [-e["mae_shift_change"] for e in evals.values()]
    assert res.value("model.summary.shift_gain_low") == pytest.approx(min(gains))
    assert res.value("model.summary.shift_gain_high") == pytest.approx(max(gains))
    assert res.value("model.summary.shift_beats_median") == sum(e["mae_shift"] <= e["mae_median"] for e in evals.values())
    closer = sum(abs(e["cover90_bench"] - 0.9) < abs(e["cover90_model"] - 0.9) for e in evals.values())
    assert res.value("model.summary.bench_cover_closer") == closer


def test_quarters_worse_weights_months_by_their_hours():
    by_month = pd.DataFrame({"month": pd.to_datetime(["2022-01-01", "2022-02-01", "2022-04-01"]), "n": [100, 300, 50],
                             "mae_da": [10.0, 10.0, 5.0], "mae_model": [14.0, 9.0, 6.0]})
    # first quarter: (1400 + 2700) / 400 = 10.25 against 10; second quarter: 6 against 5
    assert benchmark.quarters_worse({"by_month": by_month}) == (2, 2)
    by_month.loc[0, "mae_model"] = 12.0                             # (1200 + 2700) / 400 = 9.75
    assert benchmark.quarters_worse({"by_month": by_month}) == (1, 2)


def test_settings_name_the_refit_interval_and_the_event_level(tmp_path):
    res = Results(tmp_path / "results.json")
    benchmark.register_settings(res)
    assert res.value("model.settings.refit_months") == model.REFIT_MONTHS
    assert res.text("model.settings.event_level") == "$10"


def test_a_second_set_of_scores_goes_under_its_own_prefix(skilled, tmp_path):
    ev = skilled[2]
    evals = {"nyiso": ev, "ercot": ev, "spp": ev, "caiso": ev}
    res = Results(tmp_path / "r.json")
    verdicts = benchmark.decide(evals)
    benchmark.register(res, "main.model.spp", "SPP", ev, verdicts["spp"], n_markets=4)
    benchmark.register_summary(res, evals, verdicts, prefix="main.model")
    assert res.value("main.model.summary.markets") == 4
    assert "four markets" in res.entries["main.model.summary.hours"]["note"]
    assert "four markets" in res.entries["main.model.spp.rule1"]["note"]
    assert not [k for k in res.entries if k.startswith("model.")]


def test_one_model_is_scored_against_another_on_the_same_rows(skilled, clueless):
    _, preds, _ = skilled
    _, blind, _ = clueless
    got = benchmark.against(blind, preds)
    both = preds.dropna(subset=["prem", "prem_mean"])
    assert got["n_hours"] == len(both)
    assert got["mae_other"] == pytest.approx((both["prem"] - both["prem_mean"]).abs().mean())
    assert got["mae"] > got["mae_other"]
    assert got["change"] == pytest.approx(got["mae"] / got["mae_other"] - 1.0)
    assert got["dm"]["mean"] < 0                     # the other model's daily error minus this one's
    assert benchmark.against(preds, preds)["change"] == 0.0
    assert benchmark.against(blind.iloc[:1000], preds)["n_hours"] == 1000 < len(both)


def test_two_sets_of_forecasts_are_counted_identical_row_by_row(skilled):
    _, preds, _ = skilled
    longer = pd.concat([preds, preds.tail(48).assign(ts_utc=lambda d: d["ts_utc"] + pd.Timedelta(days=400),
                                                     local_date=lambda d: d["local_date"] + pd.Timedelta(days=400))])
    through = preds["local_date"].max()
    got = benchmark.same_forecasts(longer, preds, through)
    assert got == {"n": len(preds), "n_identical": len(preds), "max_gap": 0.0}
    moved = longer.copy()
    moved.loc[moved.index[:7], "prem_q95"] += 0.25
    got = benchmark.same_forecasts(moved, preds, through)
    assert got["n_identical"] == len(preds) - 7 and got["max_gap"] == pytest.approx(0.25)
    short = benchmark.same_forecasts(longer, preds, through - pd.Timedelta(days=10))
    assert short["n"] == int((preds["local_date"] <= through - pd.Timedelta(days=10)).sum())
