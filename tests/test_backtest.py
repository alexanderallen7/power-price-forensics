"""The paper trading test: every rule in docs/plan.md Q10, and that it finds nothing in noise."""
import numpy as np
import pandas as pd
import pytest

import synth
from ppf import backtest, features, model
from ppf.results import Results
from ppf.backtest import Rules

RULES = Rules()


def book_of(rows: list[dict]) -> pd.DataFrame:
    """A hand-written set of location-hours. Defaults: one market, one location, sd of $10."""
    out = []
    for i, r in enumerate(rows):
        day = pd.Timestamp(r.get("day", "2022-01-01"))
        hour = r.get("hour", 0)
        out.append({"market": r.get("market", "pjm"), "zone": r.get("zone", "A"), "local_date": day,
                    "local_hour": hour, "ts_utc": (day + pd.Timedelta(hours=hour)).tz_localize("UTC"),
                    "prem": r.get("prem", 0.0), "signal": r.get("signal", 0.0), "sd": r.get("sd", 10.0),
                    "da": r.get("da", 40.0)})
    return pd.DataFrame(out)


def run(rows, rules=RULES):
    book = backtest.Book(book_of(rows))
    return book, backtest.simulate(book, rules=rules)


# --- the rules ----------------------------------------------------------------------------------

def test_rules_are_the_ones_in_the_plan():
    assert (RULES.cost, RULES.min_edge, RULES.kelly) == (1.00, 2.00, 0.25)
    assert (RULES.cap_location, RULES.cap_market, RULES.bankroll) == (25.0, 50.0, 100_000.0)
    assert (RULES.sd_floor, RULES.var_days, RULES.var_min_days, RULES.lag_days) == (5.0, 60, 30, 2)
    assert backtest.SHUFFLES == 1000
    assert backtest.COST_CHECKS == (0.50, 2.50)


def test_no_trade_unless_the_edge_after_cost_is_two_dollars():
    book, res = run([{"signal": 2.99, "prem": 5.0, "hour": 0}, {"signal": -2.99, "prem": 5.0, "hour": 1},
                     {"signal": 3.00, "prem": 5.0, "hour": 2}])
    assert list(res.mwh[0] > 0) == [False, False, True]


def test_a_predicted_premium_buys_day_ahead_and_sells_real_time():
    # buy at day-ahead, sell at real time: earns the premium, pays the cost
    _, res = run([{"signal": 8.0, "prem": 6.0}])
    assert res.mwh[0, 0] == 25.0
    assert res.profit_rows[0, 0] == pytest.approx(25.0 * (6.0 - 1.0))


def test_a_predicted_discount_sells_day_ahead_and_buys_real_time():
    _, res = run([{"signal": -8.0, "prem": 6.0, "hour": 0}, {"signal": -8.0, "prem": -6.0, "hour": 1}])
    assert res.profit_rows[0, 0] == pytest.approx(25.0 * (-6.0 - 1.0))
    assert res.profit_rows[0, 1] == pytest.approx(25.0 * (6.0 - 1.0))


def test_size_is_quarter_kelly_on_the_edge_after_cost():
    # 0.25 x 100,000 x (5 - 1) / 100^2 = 10 MWh
    _, res = run([{"signal": 5.0, "prem": 0.0, "sd": 100.0}])
    assert res.mwh[0, 0] == pytest.approx(10.0)
    _, res = run([{"signal": -5.0, "prem": 0.0, "sd": 200.0}])
    assert res.mwh[0, 0] == pytest.approx(2.5)


def test_size_is_capped_per_location_hour():
    _, res = run([{"signal": 50.0, "sd": 10.0}])
    assert res.mwh[0, 0] == 25.0


def test_market_hour_total_is_scaled_down_to_the_cap():
    rows = [{"zone": z, "signal": 50.0, "sd": 10.0} for z in "ABCD"]          # four at 25 MWh each
    rows.append({"zone": "E", "signal": 5.0, "sd": 100.0})                   # and one at 10 MWh
    _, res = run(rows)
    assert res.mwh[0].sum() == pytest.approx(50.0)
    assert res.mwh[0, :4] == pytest.approx(25.0 * 50 / 110)
    assert res.mwh[0, 4] == pytest.approx(10.0 * 50 / 110)


def test_market_cap_is_per_market_and_per_hour():
    rows = [{"market": m, "zone": z, "hour": h, "signal": 50.0} for m in ("pjm", "miso") for z in "ABC" for h in (0, 1)]
    book, res = run(rows)
    totals = pd.Series(res.mwh[0]).groupby([book.rows["market"], book.rows["local_hour"]]).sum()
    assert len(totals) == 4 and np.allclose(totals, 50.0)


def test_bankroll_is_taken_after_the_profit_two_days_back():
    # Sizes here are below the cap, so they move with the bankroll: 0.25 x bank x 4 / 100^2.
    rows = [{"day": "2022-01-01", "signal": 5.0, "prem": 1001.0, "sd": 100.0},     # +10 MWh x 1000 = +10,000
            {"day": "2022-01-02", "signal": 5.0, "prem": 1.0, "sd": 100.0},
            {"day": "2022-01-03", "signal": 5.0, "prem": 1.0, "sd": 100.0},
            {"day": "2022-01-04", "signal": 5.0, "prem": 1.0, "sd": 100.0}]
    _, res = run(rows)
    assert res.mwh[0, 0] == pytest.approx(10.0)
    assert res.mwh[0, 1] == pytest.approx(10.0)       # day 2 cannot see day 1's profit yet
    assert res.mwh[0, 2] == pytest.approx(11.0)       # day 3 can
    assert res.mwh[0, 3] == pytest.approx(11.0)
    assert res.daily[0, 0] == pytest.approx(10_000.0)


def test_trading_stops_for_good_once_the_bankroll_is_gone():
    rules = Rules(bankroll=1000.0)
    rows = [{"day": "2022-01-01", "signal": 50.0, "prem": -100.0, "sd": 5.0},      # 25 MWh x -101 = -2,525
            {"day": "2022-01-02", "signal": 50.0, "prem": 1000.0, "sd": 5.0},      # still sized off day 0
            {"day": "2022-01-03", "signal": 50.0, "prem": 1000.0, "sd": 5.0},      # bankroll after day 1 is below zero
            {"day": "2022-01-04", "signal": 50.0, "prem": 1000.0, "sd": 5.0}]      # and it never comes back
    _, res = run(rows, rules)
    assert list(res.mwh[0] > 0) == [True, True, False, False]
    assert bool(res.stopped[0])


def test_hours_with_a_missing_price_signal_or_variance_are_not_traded():
    _, res = run([{"signal": 9.0, "prem": np.nan, "hour": 0}, {"signal": np.nan, "prem": 4.0, "hour": 1},
                  {"signal": 9.0, "prem": 4.0, "sd": np.nan, "hour": 2}, {"signal": 9.0, "prem": 4.0, "hour": 3}])
    assert list(res.mwh[0] > 0) == [False, False, False, True]
    assert res.trades[0] == 1


def test_higher_cost_trades_less_and_charges_more():
    rows = [{"signal": 4.0, "prem": 4.0, "hour": 0}, {"signal": 9.0, "prem": 4.0, "hour": 1}]
    _, cheap = run(rows, Rules(cost=0.50))
    _, dear = run(rows, Rules(cost=2.50))
    assert cheap.trades[0] == 2 and dear.trades[0] == 1
    assert dear.profit_rows[0, 1] == pytest.approx(25.0 * (4.0 - 2.5))


# --- the variance behind the sizing -------------------------------------------------------------

def test_trailing_sd_uses_sixty_days_ending_two_days_back():
    frame = synth.hourly("pjm", "2022-01-01", 100)
    frame["prem"] = frame["rt"] - frame["da"]
    got = backtest.trailing_sd("pjm", frame, RULES).set_index(["zone", "local_date"])["sd"]
    a = frame[(frame["zone"] == "A") & (frame["local_date"] >= "2022-01-31") & (frame["local_date"] <= "2022-03-31")]
    assert got.loc[("A", pd.Timestamp("2022-04-02"))] == pytest.approx(a["prem"].std(ddof=1))


def test_trailing_sd_has_a_floor_and_needs_thirty_days():
    frame = synth.hourly("pjm", "2022-01-01", 100, premium=lambda f, rng: rng.normal(0, 0.5, len(f)))
    frame["prem"] = frame["rt"] - frame["da"]
    got = backtest.trailing_sd("pjm", frame, RULES).set_index(["zone", "local_date"])["sd"]
    assert got.loc[("A", pd.Timestamp("2022-04-02"))] == 5.0
    assert np.isnan(got.loc[("A", pd.Timestamp("2022-01-25"))])       # 23 days of history
    assert not np.isnan(got.loc[("A", pd.Timestamp("2022-02-01"))])   # 30


# --- what is reported ---------------------------------------------------------------------------

def test_summary_numbers_by_hand():
    rows = [{"day": "2022-01-01", "signal": 50.0, "prem": 5.0},      # 25 x 4 = +100
            {"day": "2022-01-02", "signal": 50.0, "prem": -7.0},     # 25 x -8 = -200
            {"day": "2022-01-03", "signal": 0.0, "prem": 3.0},       # no trade
            {"day": "2022-01-04", "signal": -50.0, "prem": -3.0}]    # 25 x 2 = +50
    book, res = run(rows)
    s = backtest.summary(book, res)
    assert s["profit"] == pytest.approx(-50.0)
    assert s["trades"] == 3 and s["mwh"] == 75.0
    assert s["hit_rate"] == pytest.approx(2 / 3)
    assert s["profit_per_mwh"] == pytest.approx(-50.0 / 75.0)
    assert s["days"] == 4 and s["days_traded"] == 3
    daily = np.array([100.0, -200.0, 0.0, 50.0])
    assert s["sharpe"] == pytest.approx(daily.mean() / daily.std(ddof=1) * np.sqrt(365))
    assert s["drawdown"] == pytest.approx(200.0)
    assert s["drawdown_pct"] == pytest.approx(200.0 / 100_100.0)


def test_summary_by_market_adds_up():
    rows = [{"market": m, "day": d, "signal": 50.0, "prem": p}
            for m, p in (("pjm", 5.0), ("miso", -3.0)) for d in ("2022-01-01", "2022-01-02")]
    book, res = run(rows)
    by = backtest.summary_by_market(book, res)
    assert set(by["market"]) == {"pjm", "miso"}
    assert by["profit"].sum() == pytest.approx(backtest.summary(book, res)["profit"])
    assert by.set_index("market").loc["pjm", "profit"] == pytest.approx(2 * 25 * 4.0)
    assert by.set_index("market").loc["miso", "hit_rate"] == 0.0


# --- the shuffle test ----------------------------------------------------------------------------

def noise_book(days=120, zones=("A", "B"), seed=0, signal=None):
    frame = synth.hourly("pjm", "2022-01-01", days, zones=zones, seed=seed)
    frame["market"] = "pjm"
    frame["prem"] = frame["rt"] - frame["da"]
    rng = np.random.default_rng(seed + 100)
    frame["signal"] = rng.normal(0, 6, len(frame)) if signal is None else signal(frame, rng)
    frame["sd"] = 8.0
    return backtest.Book(frame)


def test_shuffle_keeps_each_locations_days_and_only_moves_them():
    book = noise_book(days=30)
    rng = np.random.default_rng(1)
    perm = book.permutations(3, rng)
    assert perm.shape == (3, book.n_cells)
    for z in range(len(book.zones)):
        block = np.arange(book.cell_start[z], book.cell_start[z + 1])
        for k in range(3):
            assert sorted(perm[k, block]) == list(block)       # a location's days stay its own
        assert not (perm[0, block] == block).all()
    shuffled = book.shuffled_signal(perm[:1], 0, len(book.rows))[0]
    a = book.rows["zone"].to_numpy() == "A"
    assert sorted(np.round(shuffled[a], 6)) == sorted(np.round(book.signal[a], 6))
    # a day moves as a block: hour h of a day gets hour h of one other day
    first_day = a & (book.rows["local_date"].to_numpy() == book.rows["local_date"].to_numpy()[0])
    donor = book.rows[a & np.isclose(book.signal, shuffled[first_day][0])]["local_date"].iloc[0]
    donor_rows = a & (book.rows["local_date"].to_numpy() == donor.to_datetime64())
    assert np.allclose(shuffled[first_day], book.signal[donor_rows])


def test_shuffle_test_is_repeatable():
    book = noise_book(days=60)
    one = backtest.shuffle_test(book, RULES, n=40, seed=3)
    two = backtest.shuffle_test(book, RULES, n=40, seed=3)
    assert np.array_equal(one["profits"], two["profits"])
    assert not np.array_equal(one["profits"], backtest.shuffle_test(book, RULES, n=40, seed=4)["profits"])


def test_a_signal_with_no_information_loses_the_cost():
    book = noise_book(days=200)
    res = backtest.simulate(book)
    s = backtest.summary(book, res)
    assert s["trades"] > 3000
    assert s["profit_per_mwh"] == pytest.approx(-RULES.cost, abs=0.5)
    assert s["hit_rate"] == pytest.approx(0.45, abs=0.05)
    shuffled = backtest.shuffle_test(book, RULES, n=200, seed=1)
    assert not shuffled["profitable"]
    assert 0.02 < shuffled["percentile"] < 0.98


def test_a_signal_that_knows_the_answer_is_found():
    knows = lambda frame, rng: frame["prem"] + rng.normal(0, 8, len(frame))
    book = noise_book(days=120, signal=knows)
    s = backtest.summary(book, backtest.simulate(book))
    assert s["profit"] > 0 and s["hit_rate"] > 0.6
    shuffled = backtest.shuffle_test(book, RULES, n=200, seed=1)
    assert shuffled["profitable"] and shuffled["percentile"] == 1.0
    assert shuffled["p95"] < s["profit"]


def test_a_right_but_biased_signal_does_not_pass_on_bias_alone():
    # Always "sell day-ahead" in a market where day-ahead happens to run high earns money on any
    # day. The shuffle keeps that and takes away only the timing, so it must not call this skill.
    frame = synth.hourly("pjm", "2022-01-01", 150, premium=lambda f, rng: -4.0 + rng.normal(0, 8, len(f)))
    frame["market"], frame["prem"], frame["sd"] = "pjm", frame["rt"] - frame["da"], 8.0
    frame["signal"] = -4.0
    book = backtest.Book(frame)
    assert backtest.summary(book, backtest.simulate(book))["profit"] > 0
    shuffled = backtest.shuffle_test(book, RULES, n=100, seed=2)
    assert not shuffled["profitable"]


# --- the whole pipeline on made-up markets --------------------------------------------------------

FAST = {**model.PARAMS, "n_estimators": 40, "min_child_samples": 20, "n_jobs": 2}
FIRST = pd.Timestamp("2022-04-01")


def pipeline(premium, days=210, seed=0):
    frame = synth.hourly("pjm", "2022-01-01", days, seed=seed, premium=premium)
    X, _ = features.build("pjm", frame)
    preds = model.walk_forward(model.add_targets(X, frame), features.PRICE_FEATURES, FAST, first=FIRST, refit_months=1)
    frame["prem"] = frame["rt"] - frame["da"]
    book = backtest.make_book({"pjm": preds}, {"pjm": frame}, RULES)
    return book, backtest.simulate(book)


def test_pipeline_finds_nothing_when_the_premium_is_noise():
    # The bar is the 95th percentile of the shuffles, so about one noise market in twenty clears
    # it by luck. Four made-up markets are run here. At most one may clear it, and in none of them
    # may the forecast track what happened.
    cleared = 0
    for seed in range(4):
        book, res = pipeline(lambda f, rng: rng.normal(0, 8, len(f)), seed=seed)
        assert abs(np.corrcoef(book.signal, book.prem)[0, 1]) < 0.05
        assert backtest.summary(book, res)["trades"] < 100       # a model of noise rarely sees a $3 edge
        cleared += backtest.shuffle_test(book, RULES, n=200, seed=1)["profitable"]
    assert cleared <= 1


def test_pipeline_finds_a_premium_that_can_be_predicted():
    # a premium that follows yesterday morning's real-time price, which the model is allowed to see
    def follows(f, rng):
        day = f.groupby(["zone", "local_date"]).ngroup()
        swing = np.random.default_rng(42).choice([-12.0, 12.0], day.max() + 1)[day]
        return swing + rng.normal(0, 5, len(f))
    frame = synth.hourly("pjm", "2022-01-01", 210, premium=follows)
    # tomorrow's swing shows up in this morning's real-time prices
    nxt = frame.groupby("zone")["rt"].shift(-24) - frame.groupby("zone")["da"].shift(-24)
    hint = nxt.groupby([frame["zone"], frame["local_date"]]).transform("mean").fillna(0)
    early = frame["local_hour"] < 8
    frame.loc[early, "rt"] = (frame.loc[early, "da"] + hint[early] + np.random.default_rng(1).normal(0, 2, int(early.sum()))).round(2)
    X, _ = features.build("pjm", frame)
    preds = model.walk_forward(model.add_targets(X, frame), features.PRICE_FEATURES, FAST, first=FIRST, refit_months=1)
    frame["prem"] = frame["rt"] - frame["da"]
    book = backtest.make_book({"pjm": preds}, {"pjm": frame}, RULES)
    s = backtest.summary(book, backtest.simulate(book))
    shuffled = backtest.shuffle_test(book, RULES, n=200, seed=1)
    assert s["profit"] > 0 and s["hit_rate"] > 0.6
    assert shuffled["profitable"] and shuffled["percentile"] > 0.99


# --- the study: everything a page reports ---------------------------------------------------------

@pytest.fixture(scope="module")
def study():
    """Two made-up markets and a signal that half knows the premium."""
    preds, hourly = {}, {}
    for market, seed in (("pjm", 3), ("ercot", 4)):
        frame = synth.hourly(market, "2022-01-01", 150, seed=seed, premium=lambda f, rng: rng.normal(0, 9, len(f)))
        frame["prem"] = frame["rt"] - frame["da"]
        p = frame[frame["local_date"] >= "2022-03-15"][features.KEYS + ["da", "rt", "prem"]].copy()
        p["prem_mean"] = 0.5 * p["prem"] + np.random.default_rng(seed).normal(0, 4, len(p))
        preds[market], hourly[market] = p.reset_index(drop=True), frame
    return preds, hourly, backtest.study(preds, hourly, RULES, shuffles=60, seed=5)


def test_study_totals_add_up(study):
    _, _, s = study
    total = s["total"]
    assert total["trades"] > 100 and total["profit"] > 0
    assert s["by_market"]["profit"].sum() == pytest.approx(total["profit"])
    assert s["by_market"]["trades"].sum() == total["trades"]
    assert list(s["by_market"]["market"]) == ["ercot", "pjm"]         # the project's market order
    daily = s["daily"]
    assert daily["profit"].sum() == pytest.approx(total["profit"])
    assert daily["cum"].iloc[-1] == pytest.approx(total["profit"])
    assert daily["bankroll"].iloc[-1] == pytest.approx(RULES.bankroll + total["profit"])
    assert (daily[["cum_pjm", "cum_ercot"]].iloc[-1].sum()) == pytest.approx(total["profit"])
    assert s["by_year"]["profit"].sum() == pytest.approx(total["profit"])
    assert total["end_bankroll"] == pytest.approx(RULES.bankroll + total["profit"])
    assert total["gross_profit"] == pytest.approx(total["profit"] + RULES.cost * total["mwh"])
    assert 0 < total["share_traded"] < 1


def test_study_splits_trades_by_side(study):
    _, _, s = study
    long, short = s["sides"]["long"], s["sides"]["short"]
    assert long["trades"] + short["trades"] == s["total"]["trades"]
    assert long["profit"] + short["profit"] == pytest.approx(s["total"]["profit"])
    assert long["mwh"] + short["mwh"] == pytest.approx(s["total"]["mwh"])
    assert long["trades"] > 0 and short["trades"] > 0


def test_study_says_what_the_model_expected_to_make(study):
    _, _, s = study
    book, res = s["book"], s["result"]
    edge = np.abs(book.signal) - RULES.cost
    placed = res.mwh[0] > 0
    assert s["total"]["expected_per_mwh"] == pytest.approx((res.mwh[0][placed] * edge[placed]).sum() / res.mwh[0].sum())
    assert s["total"]["expected_per_mwh"] >= RULES.min_edge


def test_study_reruns_the_rules_at_both_other_costs(study):
    preds, hourly, s = study
    assert set(s["costs"]) == {0.50, 2.50}
    assert s["costs"][0.50]["trades"] > s["total"]["trades"] > s["costs"][2.50]["trades"]
    assert s["costs"][0.50]["profit"] > s["total"]["profit"] > s["costs"][2.50]["profit"]
    cheap = Rules(cost=0.50)
    direct = backtest.simulate(backtest.make_book(preds, hourly, cheap), cheap)
    assert s["costs"][0.50]["profit"] == pytest.approx(float(direct.daily.sum()))


def test_study_shuffle_band_brackets_the_shuffled_runs(study):
    _, _, s = study
    daily, shuffle = s["daily"], s["shuffle"]
    assert len(shuffle["profits"]) == 60
    assert (daily["lo"] <= daily["mid"]).all() and (daily["mid"] <= daily["hi"]).all()
    assert daily["hi"].iloc[-1] == pytest.approx(shuffle["p95"])
    assert daily["mid"].iloc[-1] == pytest.approx(shuffle["median"])
    assert shuffle["profitable"] and shuffle["percentile"] == 1.0     # this signal does know something
    assert shuffle["beaten_by"] == 0
    assert len(shuffle["market_percentile"]) == 2


def test_study_is_the_same_twice(study):
    preds, hourly, s = study
    again = backtest.study(preds, hourly, RULES, shuffles=60, seed=5)
    assert again["total"] == s["total"]
    assert np.array_equal(again["shuffle"]["profits"], s["shuffle"]["profits"])
    pd.testing.assert_frame_equal(again["daily"], s["daily"])


def test_register_writes_the_numbers_a_page_needs(study, tmp_path):
    from ppf.results import Results
    _, _, s = study
    res = Results(tmp_path / "results.json")
    backtest.register(res, s)
    assert res.value("trading.total.profit") == pytest.approx(s["total"]["profit"])
    assert res.text("trading.total.profit").startswith("$")
    assert res.text("trading.shuffle.profitable") == "yes"
    assert res.text("trading.rules.cost") == "$1.00" and res.text("trading.rules.bankroll") == "$100,000"
    assert res.text("trading.rules.threshold") == "$3.00"
    for key in ("total.trades", "total.mwh", "total.hit_rate", "total.profit_per_mwh", "total.expected_per_mwh",
                "total.sharpe", "total.drawdown", "total.drawdown_pct", "total.return_pct", "total.days",
                "total.days_traded", "total.first", "total.last", "total.share_traded", "total.cost_paid",
                "total.gross_profit", "total.tripwire", "shuffle.percentile", "shuffle.p95", "shuffle.median",
                "shuffle.beaten_by", "shuffle.runs", "cost_low.profit", "cost_low.trades", "cost_high.profit",
                "cost_high.sharpe", "long.trades", "long.profit", "short.hit_rate", "pjm.profit", "pjm.trades",
                "pjm.hit_rate", "pjm.shuffle_percentile", "ercot.profit_per_mwh", "year.2022.profit",
                "summary.markets_positive", "rules.kelly", "rules.cap_location", "rules.cap_market",
                "rules.var_days", "rules.shuffles", "rules.cost_low", "rules.cost_high", "rules.max_daily_mwh", "rules.pass_share",
                "total.peak", "total.peak_day", "total.worst_day", "total.worst_day_profit", "total.last_trade_day",
                "flat.profit", "flat.trades", "flat.hit_rate", "flat.profit_per_mwh", "flat.sharpe", "flat.p",
                "flat.shuffle_percentile", "flat.shuffle_p95", "flat.profitable", "flat.pjm.profit_per_mwh",
                "flat.pjm.shuffle_percentile", "flat.long.profit_per_mwh", "flat.short.trades"):
        assert f"trading.{key}" in res.entries, key


def test_register_copes_with_a_run_that_never_trades(tmp_path):
    from ppf.results import Results
    frame = synth.hourly("pjm", "2022-01-01", 120, premium=lambda f, rng: rng.normal(0, 9, len(f)))
    frame["prem"] = frame["rt"] - frame["da"]
    p = frame[frame["local_date"] >= "2022-03-15"][features.KEYS + ["da", "rt", "prem"]].copy()
    p["prem_mean"] = 0.0
    s = backtest.study({"pjm": p}, {"pjm": frame}, RULES, shuffles=20, seed=5)
    assert s["total"]["trades"] == 0 and not s["shuffle"]["profitable"]
    res = Results(tmp_path / "results.json")
    backtest.register(res, s)
    assert res.text("trading.total.trades") == "0"
    assert res.text("trading.total.sharpe") == "none"
    assert res.text("trading.total.hit_rate") == "none"


# --- a flat size, added after the first results --------------------------------------------------

def test_flat_size_trades_one_megawatt_hour_and_never_stops():
    rows = [dict(day="2022-01-01", signal=10.0, prem=-5000.0),            # the planned rule loses everything here
            dict(day="2022-01-04", signal=4.0, prem=6.0),
            dict(day="2022-01-04", hour=1, signal=-4.0, prem=6.0),
            dict(day="2022-01-04", hour=2, signal=1.0, prem=6.0)]         # under the entry threshold
    _, planned = run(rows)
    assert planned.stopped[0] and planned.trades[0] == 1
    book, flat = run(rows, Rules(flat_mwh=1.0))
    assert list(flat.mwh[0]) == [1.0, 1.0, 1.0, 0.0]
    assert list(flat.profit_rows[0]) == pytest.approx([-5001.0, 5.0, -7.0, 0.0])
    assert not flat.stopped[0]
    s = backtest.summary(book, flat, Rules(flat_mwh=1.0))
    assert s["profit"] == pytest.approx(-5003.0) and s["profit_per_mwh"] == pytest.approx(-5003.0 / 3)
    assert s["drawdown"] == pytest.approx(5003.0)


def test_flat_size_ignores_the_caps_and_the_variance_level():
    rows = [dict(zone=z, signal=5.0, prem=3.0, sd=sd) for z, sd in (("A", 5.0), ("B", 50.0), ("C", 500.0))]
    _, flat = run(rows, Rules(flat_mwh=1.0))
    assert list(flat.mwh[0]) == [1.0, 1.0, 1.0]
    _, none = run([dict(signal=5.0, prem=3.0, sd=np.nan)], Rules(flat_mwh=1.0))
    assert none.trades[0] == 0                       # the same hours are open to trade as under the planned rule


def test_study_reports_the_flat_size_run_next_to_the_planned_one(study):
    preds, hourly, s = study
    flat = s["flat"]
    assert flat["total"]["trades"] >= s["total"]["trades"]             # it never stops and is never crowded out
    assert flat["total"]["mwh"] == pytest.approx(flat["total"]["trades"])
    assert flat["by_market"]["profit"].sum() == pytest.approx(flat["total"]["profit"])
    assert set(flat["sides"]) == {"long", "short"}
    assert flat["shuffle"]["profitable"] and len(flat["shuffle"]["profits"]) == 60
    assert 0 <= flat["test"]["p"] <= 1 and flat["test"]["mean"] == pytest.approx(flat["total"]["profit"] / flat["total"]["days"])
    daily = s["daily"]
    assert daily["flat_cum"].iloc[-1] == pytest.approx(flat["total"]["profit"])
    assert (daily["flat_lo"] <= daily["flat_hi"]).all()
    assert daily["flat_hi"].iloc[-1] == pytest.approx(flat["shuffle"]["p95"])


def test_study_marks_the_peak_the_worst_day_and_the_last_trade(study):
    _, _, s = study
    daily, total = s["daily"], s["total"]
    assert total["peak"] == pytest.approx(daily["cum"].max())
    assert total["peak_day"] == daily.loc[daily["cum"].idxmax(), "local_date"]
    assert total["worst_day_profit"] == pytest.approx(daily["profit"].min())
    assert total["worst_day"] == daily.loc[daily["profit"].idxmin(), "local_date"]
    assert total["last_trade_day"] == daily.loc[daily["trades"] > 0, "local_date"].max()
    assert total["max_day_mwh"] > 0


def test_study_compares_each_market_with_selling_day_ahead_in_every_hour(study):
    _, _, s = study
    book, flat = s["book"], s["flat"]["by_market"].set_index("market")
    for market in ("pjm", "ercot"):
        rows = book.tradable & (book.rows["market"] == market).to_numpy()
        assert flat.loc[market, "always_short_per_mwh"] == pytest.approx(-book.prem[rows].mean() - RULES.cost)
    assert s["flat"]["markets_above_95"] == int((flat["shuffle_percentile"] > 0.95).sum())


def test_study_says_which_market_lost_most_after_the_peak_and_how_many_shuffles_went_broke(study):
    _, _, s = study
    total, daily = s["total"], backtest.market_daily(s["book"], s["result"])
    after = daily[daily["local_date"] > total["peak_day"]].groupby("market")["profit"].sum()
    if len(after) and after.min() < 0:
        assert total["fall_market"] == after.idxmin()
        assert total["fall_market_profit"] == pytest.approx(after.min())
    else:
        assert total["fall_market"] is None
    broke = s["shuffle"]["lost_all"]
    assert broke == pytest.approx(float((s["shuffle"]["profits"] <= -RULES.bankroll).mean()))


def test_register_names_the_market_behind_the_fall(tmp_path):
    rows = [dict(day="2022-01-01", signal=10.0, prem=30.0), dict(day="2022-01-04", signal=10.0, prem=-9000.0),
            dict(day="2022-01-04", market="ercot", zone="H", signal=10.0, prem=-20.0)]
    s = backtest.study_book(backtest.Book(book_of(rows)), RULES, shuffles=20)
    assert s["total"]["fall_market"] == "pjm"
    res = Results(tmp_path / "results.json")
    backtest.register(res, s)
    assert res.text("trading.total.fall_market") == "PJM"
    # what the model expected in that market's trades after the peak, and what happened
    assert s["total"]["fall_pred"] == pytest.approx(10.0) and s["total"]["fall_prem"] == pytest.approx(-9000.0)
    assert s["total"]["fall_long_share"] == pytest.approx(1.0)
    assert res.value("trading.total.fall_pred") == pytest.approx(10.0)
    assert res.text("trading.total.fall_prem") == "-$9,000.00"
    assert res.value("trading.total.fall_market_profit") < 0
    assert 0 <= res.value("trading.shuffle.lost_all") <= 1


# --- the second run: a fixed share of the bankroll at risk each day (docs/plan.md, section 9) ---

RUN2 = backtest.RUN2


def run2(rows, rules=RUN2):
    return run(rows, rules)


def test_the_second_runs_rules_are_the_ones_in_the_plan():
    assert (RUN2.risk_share, RUN2.exposure_cap) == (0.01, 1.0)
    assert (RUN2.cost, RUN2.min_edge, RUN2.bankroll, RUN2.lag_days) == (RULES.cost, RULES.min_edge, RULES.bankroll, RULES.lag_days)
    assert (RUN2.sd_floor, RUN2.var_days, RUN2.var_min_days) == (RULES.sd_floor, RULES.var_days, RULES.var_min_days)
    assert RULES.risk_share is None and RULES.exposure_cap is None        # the planned run is untouched


def test_one_trade_puts_one_percent_of_the_bankroll_at_risk():
    # 1% of 100,000 is 1,000 of risk; at a standard deviation of $10 that is 100 MWh
    _, res = run2([{"signal": 8.0, "prem": 6.0, "sd": 10.0}])
    assert res.mwh[0, 0] == pytest.approx(100.0)
    assert res.profit_rows[0, 0] == pytest.approx(100.0 * (6.0 - 1.0))


def test_a_days_risk_is_split_in_proportion_to_edge_over_variance():
    rows = [{"hour": 0, "signal": 5.0, "sd": 10.0},          # edge 4, variance 100: weight 0.04
            {"hour": 1, "signal": -9.0, "sd": 20.0},         # edge 8, variance 400: weight 0.02
            {"hour": 2, "signal": 2.5, "sd": 10.0}]          # under the entry rule: no trade
    _, res = run2(rows)
    size = res.mwh[0]
    assert size[2] == 0.0
    assert size[0] / size[1] == pytest.approx(2.0)
    assert size[0] * 10.0 + size[1] * 20.0 == pytest.approx(1000.0)


def test_the_days_risk_is_shared_across_markets():
    rows = [{"market": "pjm", "signal": 5.0, "sd": 10.0}, {"market": "ercot", "signal": 5.0, "sd": 10.0}]
    _, res = run2(rows)
    assert res.mwh[0].tolist() == pytest.approx([50.0, 50.0])


def test_the_day_ahead_value_traded_cannot_exceed_the_bankroll():
    # 1,000 of risk at a $5 standard deviation is 200 MWh; at $800 a MWh that is $160,000 of energy
    _, res = run2([{"signal": 8.0, "sd": 5.0, "da": 800.0}])
    assert res.mwh[0, 0] == pytest.approx(100_000.0 / 800.0)
    _, res = run2([{"signal": 8.0, "sd": 5.0, "da": -800.0}])           # a negative price counts by its size
    assert res.mwh[0, 0] == pytest.approx(100_000.0 / 800.0)


def test_the_second_run_sizes_from_the_bankroll_two_days_back():
    rows = [{"day": "2022-01-01", "signal": 8.0, "prem": 51.0, "sd": 10.0},      # 100 MWh x $50 = +5,000
            {"day": "2022-01-02", "signal": 8.0, "prem": 1.0, "sd": 10.0},       # day 1 is not banked yet
            {"day": "2022-01-03", "signal": 8.0, "prem": 1.0, "sd": 10.0}]       # sized on 105,000
    _, res = run2(rows)
    assert res.mwh[0].tolist() == pytest.approx([100.0, 100.0, 105.0])


def test_the_second_run_stops_for_good_at_zero():
    rows = [{"day": "2022-01-01", "signal": 8.0, "prem": -1999.0, "sd": 10.0},   # 100 MWh x -2,000 = -200,000
            {"day": "2022-01-02", "signal": 8.0, "prem": 50.0, "sd": 10.0},      # the loss is not known yet
            {"day": "2022-01-03", "signal": 8.0, "prem": 50.0, "sd": 10.0},
            {"day": "2022-01-04", "signal": 8.0, "prem": 50.0, "sd": 10.0}]
    _, res = run2(rows)
    assert res.mwh[0].tolist() == pytest.approx([100.0, 100.0, 0.0, 0.0])
    assert bool(res.stopped[0])


def test_the_second_run_gives_each_shuffle_its_own_bankroll():
    rng = np.random.default_rng(4)
    rows = [{"day": str(pd.Timestamp("2022-01-01") + pd.Timedelta(days=d))[:10], "hour": h, "zone": z,
             "signal": float(rng.normal(0, 6)), "prem": float(rng.normal(0, 12)), "sd": 12.0}
            for d in range(12) for h in range(3) for z in "AB"]
    book = backtest.Book(book_of(rows))
    perm = book.permutations(3, np.random.default_rng(1))
    together = backtest.simulate(book, RUN2, perm)
    for i in range(3):
        alone = backtest.simulate(book, RUN2, perm[i:i + 1])
        np.testing.assert_allclose(together.daily[i], alone.daily[0])


def test_study_reports_the_second_run_next_to_the_planned_one(study):
    _, _, s = study
    second, daily = s["second"], s["daily"]
    alone = backtest.simulate(s["book"], RUN2)
    assert second["rules"] == RUN2
    assert second["total"]["profit"] == pytest.approx(alone.daily[0].sum())
    assert second["total"]["profit"] != pytest.approx(s["total"]["profit"])
    assert len(second["shuffle"]["profits"]) == 60
    assert daily["run2_cum"].iloc[-1] == pytest.approx(second["total"]["profit"])
    assert daily["run2_bankroll"].iloc[-1] == pytest.approx(RUN2.bankroll + second["total"]["profit"])
    assert second["total"]["low_bankroll"] == pytest.approx(min(RUN2.bankroll, daily["run2_bankroll"].min()))
    assert (daily["run2_lo"] <= daily["run2_hi"]).all()
    assert second["by_market"]["profit"].sum() == pytest.approx(second["total"]["profit"])
    assert second["total"]["max_day_risk_share"] == pytest.approx(RUN2.risk_share)
    assert second["total"]["max_day_value_share"] <= RUN2.exposure_cap + 1e-9


def test_register_writes_the_second_runs_numbers(study, tmp_path):
    _, _, s = study
    res = Results(tmp_path / "results.json")
    backtest.register(res, s)
    assert res.text("trading.run2.rules.risk_share") == "1%"
    assert res.text("trading.run2.rules.exposure_cap") == "100%"
    assert res.value("trading.run2.total.profit") == pytest.approx(s["second"]["total"]["profit"])
    for key in ("total.trades", "total.mwh", "total.hit_rate", "total.profit_per_mwh", "total.sharpe", "total.drawdown",
                "total.drawdown_pct", "total.return_pct", "total.end_bankroll", "total.low_bankroll", "total.low_day",
                "total.stopped", "total.max_day_mwh", "total.days_capped", "total.days_traded", "total.peak",
                "total.peak_day", "shuffle.percentile", "shuffle.beaten_by", "shuffle.p05", "shuffle.median",
                "shuffle.p95", "shuffle.profitable", "shuffle.lost_all", "shuffle.stopped", "pjm.profit",
                "ercot.profit_per_mwh", "pjm.shuffle_percentile", "summary.markets_positive"):
        assert f"trading.run2.{key}" in res.entries, key


# --- a shuffle that keeps a market's locations together (added after the second run's result) -----

def two_location_book(days=40, markets_=("pjm",)):
    rows = []
    for market in markets_:
        for d in range(days):
            day = str((pd.Timestamp("2022-01-01") + pd.Timedelta(days=d)).date())
            for zone in ("A", "B"):
                rows.append({"market": market, "zone": zone, "day": day, "signal": float(d + 1), "prem": 1.0})
    return backtest.Book(book_of(rows))


def test_the_market_shuffle_gives_every_location_in_a_market_the_same_donor_day():
    book = two_location_book()
    perm = book.permutations(5, np.random.default_rng(3), together=True)
    moved = book.shuffled_signal(perm, 0, len(book.rows))
    a, b = (book.rows["zone"] == "A").to_numpy(), (book.rows["zone"] == "B").to_numpy()
    assert np.array_equal(moved[:, a], moved[:, b])                       # both locations got the same day's signal
    assert not np.array_equal(moved[0, a], book.signal[a])                # and the days did move
    assert sorted(moved[0, a]) == sorted(book.signal[a])                  # every day is used once


def test_the_location_shuffle_does_not_keep_them_together():
    book = two_location_book()
    moved = book.shuffled_signal(book.permutations(1, np.random.default_rng(3)), 0, len(book.rows))
    a, b = (book.rows["zone"] == "A").to_numpy(), (book.rows["zone"] == "B").to_numpy()
    assert not np.array_equal(moved[:, a], moved[:, b])


def test_the_market_shuffle_moves_each_market_on_its_own():
    book = two_location_book(markets_=("pjm", "spp"))
    moved = book.shuffled_signal(book.permutations(1, np.random.default_rng(5), together=True), 0, len(book.rows))
    rows = book.rows
    pjm = moved[0, ((rows["market"] == "pjm") & (rows["zone"] == "A")).to_numpy()]
    spp = moved[0, ((rows["market"] == "spp") & (rows["zone"] == "A")).to_numpy()]
    assert not np.array_equal(pjm, spp)


def test_a_location_with_no_forecast_on_the_donor_day_sits_that_day_out():
    rows = []
    for d in range(30):
        day = str((pd.Timestamp("2022-01-01") + pd.Timedelta(days=d)).date())
        rows.append({"zone": "A", "day": day, "signal": 5.0, "prem": 1.0})
        if d != 7:
            rows.append({"zone": "B", "day": day, "signal": 5.0, "prem": 1.0})
    book = backtest.Book(book_of(rows))
    moved = book.shuffled_signal(book.permutations(20, np.random.default_rng(1), together=True), 0, len(book.rows))
    b = (book.rows["zone"] == "B").to_numpy()
    assert np.isnan(moved[:, b]).sum(axis=1).max() == 1                   # at most the one day whose donor is the missing one
    assert np.isnan(moved[:, b]).any() and not np.isnan(moved[:, ~b]).any()


def test_the_shuffle_test_can_be_run_with_markets_kept_together():
    book = two_location_book(days=60)
    one = backtest.shuffle_test(book, RULES, n=20, seed=3, together=True)
    two = backtest.shuffle_test(book, RULES, n=20, seed=3, together=True)
    assert np.array_equal(one["profits"], two["profits"]) and len(one["profits"]) == 20


def test_study_runs_the_market_shuffle_for_all_three_runs(study):
    _, _, s = study
    for run in (s, s["flat"], s["second"]):
        both = run["shuffle_market"]
        assert len(both["profits"]) == 60 and 0.0 <= both["percentile"] <= 1.0
        assert both["p05"] <= both["median"] <= both["p95"]
    assert s["shuffle_market"]["profit"] == pytest.approx(s["total"]["profit"])


def test_study_tests_the_second_runs_average_day_and_says_where_its_profit_sits(study):
    _, _, s = study
    second = s["second"]
    daily = second["result"].daily[0]
    assert second["test"]["mean"] == pytest.approx(daily.mean()) and 0.0 <= second["test"]["p"] <= 1.0
    best = np.sort(daily)[::-1]
    total = second["total"]
    assert total["best_day_profit"] == pytest.approx(best[0])
    assert total["best10_profit"] == pytest.approx(best[:10].sum())
    assert total["worst10_profit"] == pytest.approx(best[-10:].sum())
    assert total["without_best10"] == pytest.approx(daily.sum() - best[:10].sum())
    assert s["daily"].loc[s["daily"]["local_date"] == total["best_day"], "profit"].size == 1
    years = second["by_year"]
    assert years["profit"].sum() == pytest.approx(daily.sum()) and list(years.columns)[:2] == ["year", "profit"]


def test_register_writes_the_checks_added_after_the_second_run(study, tmp_path):
    _, _, s = study
    res = Results(tmp_path / "results.json")
    backtest.register(res, s)
    for key in ("shuffle_market.percentile", "shuffle_market.beaten_by", "shuffle_market.p05", "shuffle_market.median",
                "shuffle_market.p95", "flat.shuffle_market.percentile", "flat.shuffle_market.p95",
                "run2.shuffle_market.percentile", "run2.shuffle_market.beaten_by", "run2.shuffle_market.p05",
                "run2.shuffle_market.median", "run2.shuffle_market.p95", "run2.shuffle_market.profitable",
                "run2.test.mean", "run2.test.p", "run2.test.different", "run2.total.best_day", "run2.total.best_day_profit",
                "run2.total.best10_profit", "run2.total.worst10_profit", "run2.total.without_best10"):
        assert f"trading.{key}" in res.entries, key
    year = int(s["second"]["by_year"]["year"].iloc[0])
    assert res.value(f"trading.run2.year.{year}.profit") == pytest.approx(s["second"]["by_year"]["profit"].iloc[0])
