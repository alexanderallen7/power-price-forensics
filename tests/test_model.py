"""Walk-forward models: what is trained on what, and that the past never sees the future."""
import numpy as np
import pandas as pd
import pytest

import synth
from ppf import features, model

FAST = {**model.PARAMS, "n_estimators": 40, "min_child_samples": 20, "n_jobs": 2}
FIRST = pd.Timestamp("2022-04-01")


def planted(frame: pd.DataFrame, rng) -> np.ndarray:
    """A premium that repeats: evenings run high in zone A and low in zone B, plus noise."""
    evening = frame["local_hour"].between(17, 21).to_numpy()
    sign = np.where(frame["zone"] == "A", 1.0, -1.0)
    return 12.0 * evening * sign + rng.normal(0, 6, len(frame))


def table_from(frame: pd.DataFrame, market: str = "pjm") -> pd.DataFrame:
    X, _ = features.build(market, frame)
    return model.add_targets(X, frame)


@pytest.fixture(scope="module")
def made_up():
    frame = synth.hourly("pjm", "2022-01-01", 150, premium=planted)
    table = table_from(frame)
    preds = model.walk_forward(table, features.PRICE_FEATURES, FAST, first=FIRST, refit_months=1)
    return frame, table, preds


def test_settings_are_the_ones_in_the_plan():
    p = model.PARAMS
    assert (p["n_estimators"], p["learning_rate"], p["num_leaves"], p["min_child_samples"]) == (400, 0.05, 31, 50)
    assert (p["subsample"], p["colsample_bytree"]) == (0.8, 0.8)
    assert p["deterministic"] is True and "random_state" in p
    assert model.QUANTILES == (0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95)


def test_headline_model_is_full_in_new_york_and_prices_elsewhere():
    assert model.HEADLINE["nyiso"] == "full"
    assert {v for k, v in model.HEADLINE.items() if k != "nyiso"} == {"prices"}
    assert len(model.HEADLINE) == 7


def test_targets_are_real_time_and_the_premium_over_day_ahead():
    frame = synth.hourly("pjm", "2022-01-01", 10)
    table = table_from(frame)
    assert np.allclose(table["prem"], frame["rt"] - frame["da"])
    assert list(table["rt"]) == list(frame["rt"]) and list(table["da"]) == list(frame["da"])


def test_training_stops_two_days_before_the_test_month():
    days = pd.DatetimeIndex(pd.date_range("2021-01-01", "2022-03-20", freq="D").repeat(3))
    got = list(model.splits(days, first=pd.Timestamp("2022-01-01"), refit_months=1))
    assert [m for m, _, _ in got] == list(pd.to_datetime(["2022-01-01", "2022-02-01", "2022-03-01"]))
    for month, train, test in got:
        assert days[train].max() == month - pd.Timedelta(days=2)
        assert days[test].min() == month
        assert days[test].max() < month + pd.offsets.MonthBegin(1)
        assert not (train & test).any()
    # the last month is a part month and is still predicted
    assert days[got[-1][2]].max() == pd.Timestamp("2022-03-20")


def test_models_are_refit_each_quarter_by_default():
    assert model.REFIT_MONTHS == 3
    days = pd.DatetimeIndex(pd.date_range("2021-01-01", "2022-08-10", freq="D"))
    got = list(model.splits(days, first=pd.Timestamp("2022-01-01")))
    assert [m for m, _, _ in got] == list(pd.to_datetime(["2022-01-01", "2022-04-01", "2022-07-01"]))
    for start, train, test in got:
        assert days[train].max() == start - pd.Timedelta(days=2)
        assert days[test].min() == start
    assert days[got[0][2]].max() == pd.Timestamp("2022-03-31")
    assert days[got[-1][2]].max() == pd.Timestamp("2022-08-10")      # a part quarter is still predicted
    covered = np.sum([test for _, _, test in got], axis=0)
    assert (covered[days >= "2022-01-01"] == 1).all() and (covered[days < "2022-01-01"] == 0).all()


def test_every_test_day_is_predicted_once(made_up):
    frame, table, preds = made_up
    wanted = table[table["local_date"] >= FIRST]
    assert len(preds) == len(wanted)
    assert not preds.duplicated(["zone", "ts_utc"]).any()
    assert preds["local_date"].min() == FIRST
    assert set(model.PRED_COLUMNS) <= set(preds.columns)
    assert preds[model.PRED_COLUMNS].notna().all().all()


def test_model_finds_a_premium_that_repeats(made_up):
    _, _, preds = made_up
    evening = preds["local_hour"].between(17, 21)
    a, b = preds["zone"] == "A", preds["zone"] == "B"
    assert preds.loc[evening & a, "prem_mean"].mean() > 6
    assert preds.loc[evening & b, "prem_mean"].mean() < -6
    assert abs(preds.loc[~evening, "prem_mean"].mean()) < 2
    assert preds.loc[evening & a, "p_up"].mean() > 0.8
    assert preds.loc[evening & b, "p_up"].mean() < 0.2
    assert np.corrcoef(preds["prem_mean"], preds["prem"])[0, 1] > 0.4


def test_quantiles_never_cross(made_up):
    _, _, preds = made_up
    q = preds[[model.qname(x) for x in model.QUANTILES]].to_numpy()
    assert (np.diff(q, axis=1) >= 0).all()


def test_probabilities_are_probabilities(made_up):
    _, _, preds = made_up
    for name in ("p_up", "p_up10", "p_down10"):
        assert preds[name].between(0, 1).all()
    # above $10 is a smaller event than above $0
    assert (preds["p_up10"].mean() < preds["p_up"].mean())


def test_price_forecast_tracks_the_daily_shape(made_up):
    _, _, preds = made_up
    assert np.corrcoef(preds["price_mean"], preds["rt"])[0, 1] > 0.5
    assert np.corrcoef(preds["price_q50"], preds["rt"])[0, 1] > 0.5


def test_same_input_gives_the_same_predictions(made_up):
    _, table, preds = made_up
    again = model.walk_forward(table, features.PRICE_FEATURES, FAST, first=FIRST, refit_months=1)
    pd.testing.assert_frame_equal(preds, again, check_exact=True)


def test_outcomes_from_the_test_month_on_cannot_change_its_forecast(made_up):
    # Keep every feature as it was and rewrite the outcomes from the day before the first test
    # month onward. A model that trained on any of those rows would now predict something else.
    _, table, preds = made_up
    changed = table.copy()
    late = changed["local_date"] >= FIRST - pd.Timedelta(days=1)
    rng = np.random.default_rng(5)
    changed.loc[late, "rt"] = rng.normal(500, 300, int(late.sum()))
    changed["prem"] = changed["rt"] - changed["da"]
    again = model.walk_forward(changed, features.PRICE_FEATURES, FAST, first=FIRST, refit_months=1)
    first_month = preds["local_date"] < FIRST + pd.offsets.MonthBegin(1)
    pd.testing.assert_frame_equal(preds.loc[first_month, model.PRED_COLUMNS],
                                  again.loc[first_month, model.PRED_COLUMNS], check_exact=True)
    # and the second month does change, because by then those rows are fair training data
    assert not np.allclose(preds.loc[~first_month, "prem_mean"], again.loc[~first_month, "prem_mean"])


def test_rows_without_an_outcome_are_predicted_but_not_trained_on():
    frame = synth.hourly("pjm", "2022-01-01", 130, premium=planted)
    frame.loc[frame["local_date"] == "2022-04-10", "rt"] = np.nan
    table = table_from(frame)
    preds = model.walk_forward(table, features.PRICE_FEATURES, FAST, first=FIRST, refit_months=1)
    gap = preds[preds["local_date"] == "2022-04-10"]
    assert len(gap) == 48 and gap["prem"].isna().all()
    assert gap[model.PRED_COLUMNS].notna().all().all()


def test_full_model_uses_the_extra_inputs():
    # Each day the load forecast is shifted up or down at random and the premium follows the
    # shift. Nothing in past prices says which way a day will go, so only the full model can tell.
    frame = synth.hourly("nyiso", "2022-01-01", 150, zones=("WEST", "N.Y.C."))
    extras, files = synth.nyiso_extras(frame)
    rng = np.random.default_rng(11)
    days = sorted(frame["local_date"].unique())
    shift = pd.Series(rng.choice([-150.0, 150.0], len(days)), index=days)
    target = files["ts_utc"].dt.tz_convert("America/New_York").dt.tz_localize(None).dt.normalize()
    files["forecast_mw"] += target.map(shift).to_numpy()
    frame["rt"] = (frame["da"] + 0.05 * frame["local_date"].map(shift) + rng.normal(0, 4, len(frame))).round(2)
    X, _ = features.build("nyiso", frame, extras=extras, forecasts=files)
    table = model.add_targets(X, frame)
    full = model.walk_forward(table, model.VARIANTS["full"], FAST, first=FIRST, refit_months=1)
    prices = model.walk_forward(table, model.VARIANTS["prices"], FAST, first=FIRST, refit_months=1)
    err_full = (full["prem"] - full["prem_mean"]).abs().mean()
    err_prices = (prices["prem"] - prices["prem_mean"]).abs().mean()
    assert err_full < 0.7 * err_prices


def test_fingerprint_changes_with_the_data_and_the_settings(made_up):
    _, table, _ = made_up
    base = model.fingerprint(table, features.PRICE_FEATURES, model.PARAMS)
    assert base == model.fingerprint(table.copy(), features.PRICE_FEATURES, model.PARAMS)
    moved = table.copy()
    moved.loc[moved.index[100], "rt"] += 1.0
    assert base != model.fingerprint(moved, features.PRICE_FEATURES, model.PARAMS)
    assert base != model.fingerprint(table, features.PRICE_FEATURES, {**model.PARAMS, "num_leaves": 15})
    assert base != model.fingerprint(table, features.PRICE_FEATURES[:-1], model.PARAMS)


# ---------------------------------------------------------------------------------------------
# Fitting and predicting apart, so the daily update can keep a quarter's models
# ---------------------------------------------------------------------------------------------

def first_block(table: pd.DataFrame):
    days = pd.DatetimeIndex(table["local_date"])
    train = np.asarray(days <= FIRST - pd.Timedelta(days=model.TRAIN_GAP_DAYS))
    test = np.asarray((days >= FIRST) & (days < FIRST + pd.DateOffset(months=1)))
    return model.design(table, features.PRICE_FEATURES), train, test


def test_fitting_then_predicting_gives_what_the_walk_forward_gives(made_up):
    _, table, preds = made_up
    X, train, test = first_block(table)
    fitted = model.fit_models(X[train], table.loc[train, model.TARGETS], FAST)
    again = model.predict(fitted, X[test])
    stored = preds[preds["local_date"] < FIRST + pd.DateOffset(months=1)]
    assert np.array_equal(again[model.PRED_COLUMNS].to_numpy(), stored[model.PRED_COLUMNS].to_numpy())


def test_models_written_out_and_read_back_forecast_the_same(made_up):
    _, table, _ = made_up
    X, train, test = first_block(table)
    fitted = model.fit_models(X[train], table.loc[train, model.TARGETS], FAST)
    back = model.loads(model.dumps(fitted))
    assert set(back) == set(model.PRED_COLUMNS)
    assert np.array_equal(model.predict(back, X[test]).to_numpy(), model.predict(fitted, X[test]).to_numpy())


def test_an_event_that_never_happened_is_kept_as_its_rate():
    frame = synth.hourly("pjm", "2022-01-01", 120, premium=lambda f, rng: -5.0 - rng.random(len(f)))
    table = table_from(frame)
    X, train, test = first_block(table)
    back = model.loads(model.dumps(model.fit_models(X[train], table.loc[train, model.TARGETS], FAST)))
    assert back["p_up"] == 0.0                              # real time was never above day-ahead
    assert (model.predict(back, X[test])["p_up"] == 0.0).all()


@pytest.mark.parametrize("day,start", [
    ("2026-12-21", "2026-10-01"), ("2026-01-01", "2026-01-01"), ("2025-06-23", "2025-04-01"),
    ("2022-03-31", "2022-01-01"),
])
def test_a_day_belongs_to_the_block_that_starts_its_quarter(day, start):
    assert model.block_start(pd.Timestamp(day)) == pd.Timestamp(start)


def test_block_starts_agree_with_the_walk_forward_schedule():
    days = pd.date_range("2022-01-01", "2023-12-31", freq="D")
    for start, _, test in model.splits(days):
        assert {model.block_start(d) for d in days[test]} == {start}
