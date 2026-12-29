"""The fit that puts each line in dollars (docs/plan.md, Q14), on made-up grids with known weights."""
import numpy as np
import pandas as pd
import pytest

from ppf import weights

TRUE = pd.DataFrame({"X": [1.0, -0.25, 0.03], "Y": [0.0, 0.5, 0.9]}, index=["cable", "feeder", "stub"])


def grid(n_days=120, per_day=24, noise=0.0, seed=1, first="2021-01-01"):
    """Congestion built from three lines that come and go, with known weights."""
    rng = np.random.default_rng(seed)
    stamps = pd.date_range(first, periods=n_days * per_day, freq=f"{24 * 60 // per_day}min", tz="UTC")
    cost = pd.DataFrame(rng.exponential(80, (len(stamps), 3)) * (rng.random((len(stamps), 3)) < 0.4), index=stamps, columns=TRUE.index)
    cost["feeder"] *= -1
    y = cost @ TRUE + noise * rng.normal(size=(len(stamps), 2))
    long = cost.rename_axis("stamp").reset_index().melt(id_vars="stamp", var_name="constraint", value_name="cost")
    return y, long[long["cost"] != 0], pd.Series(stamps.tz_localize(None).normalize(), index=stamps)


@pytest.fixture(scope="module")
def panel():
    return weights.build_panel(*grid(noise=1.0))


def test_the_panel_holds_every_interval_and_cost(panel):
    y, costs, _ = grid(noise=1.0)
    assert sum(len(d.stamps) for d in panel.days) == len(y)
    assert np.isclose(sum(d.X.sum() for d in panel.days), costs["cost"].sum())
    d = panel.days[7]
    assert np.allclose(d.Y, y.loc[d.stamps].to_numpy())


def test_known_weights_are_recovered(panel):
    f = weights.fit(panel, list(range(len(panel.days))), penalty=1)
    assert list(panel.names[f.cols]) == ["cable", "feeder", "stub"]
    assert np.allclose(f.W, TRUE.to_numpy(), atol=0.01)


@pytest.mark.parametrize("kind,sees", [
    ("main", lambda gap: gap != 0 and abs(gap) <= 45),
    ("week", lambda gap: 3 < abs(gap) <= 45),
    ("forward", lambda gap: -90 <= gap < 0),
])
def test_each_fit_sees_only_the_days_the_plan_allows(panel, kind, sees):
    day = panel.days[95].day if kind == "forward" else panel.days[60].day
    gaps = {(panel.days[i].day - day).days for i in weights.days_used(panel, day, kind)}
    expected = {(d.day - day).days for d in panel.days if sees((d.day - day).days)}
    assert gaps == expected


@pytest.mark.parametrize("kind", ["main", "week", "forward"])
def test_changing_the_hidden_day_does_not_move_its_own_weights(kind):
    y, costs, days = grid(noise=1.0)
    target = pd.Timestamp("2021-04-05")
    changed = y.copy()
    changed[(days == target).to_numpy()] = 9999.0
    fits = [weights.fit(p, weights.days_used(p, target, kind), 50) for p in
            (weights.build_panel(y, costs, days), weights.build_panel(changed, costs, days))]
    assert np.array_equal(fits[0].W, fits[1].W)


def test_the_forward_fit_does_not_move_when_later_days_change():
    y, costs, days = grid(noise=1.0)
    target = pd.Timestamp("2021-04-05")
    changed = y.copy()
    changed[(days >= target).to_numpy()] *= -3
    fits = [weights.fit(p, weights.days_used(p, target, "forward"), 50) for p in
            (weights.build_panel(y, costs, days), weights.build_panel(changed, costs, days))]
    assert np.array_equal(fits[0].W, fits[1].W)


def test_a_constraint_seen_five_times_is_not_weighed():
    y, costs, days = grid(n_days=30)
    rare = pd.DataFrame({"stamp": y.index[:5], "constraint": "rare", "cost": 10.0})
    p = weights.build_panel(y, pd.concat([costs, rare]), days)
    f = weights.fit(p, list(range(len(p.days))), 50)
    assert "rare" not in p.names[f.cols]
    assert not f.knows(p.days[0])[list(p.names[p.days[0].cols]).index("rare")]
    more = pd.DataFrame({"stamp": y.index[:6], "constraint": "rare", "cost": 10.0})
    p = weights.build_panel(y, pd.concat([costs, more]), days)
    assert "rare" in p.names[weights.fit(p, list(range(len(p.days))), 50).cols]


def test_a_constraint_spelled_two_ways_is_one():
    """New York's file gained a colon in one contingency's name partway through, and once used both spellings in the same interval."""
    ts = pd.date_range("2022-12-12", periods=6, freq="h", tz="UTC")
    old, new, other = "GORDONRD | 7 | SCB:G(220)55&31", "GORDONRD | 7 | SCB:G(220):55&31", "GORDONRD | 8 | SCB:G(220):55&31"
    costs = pd.DataFrame({"stamp": ts[[0, 1, 2, 2, 3]], "constraint": [old, new, old, new, other], "cost": [1.0, 2.0, 3.0, 4.0, 5.0]})
    costs = pd.concat([costs, pd.DataFrame({"stamp": [ts[4]], "constraint": [new], "cost": [6.0]})])
    p = weights.build_panel(pd.DataFrame({"X": 0.0}, index=ts), costs, pd.Series(ts.tz_localize(None).normalize(), index=ts))
    assert list(p.names) == [new, other]                                    # under the commoner spelling
    assert p.days[0].X.tolist() == [[1, 0], [2, 0], [7, 0], [0, 5], [6, 0], [0, 0]]


def test_lines_that_always_move_together_are_one_group():
    y, costs, days = grid(n_days=60)
    twin = costs[costs["constraint"] == "cable"].assign(constraint="twin", cost=lambda d: -2 * d["cost"])
    p = weights.build_panel(y, pd.concat([costs, twin]), days)
    f = weights.fit(p, list(range(len(p.days))), 50)
    groups = [sorted(p.names[f.cols[g]]) for g in weights.together(p, f)]
    assert ["cable", "twin"] in groups and ["feeder"] in groups


def test_the_resampled_range_is_repeatable_and_holds_the_true_weight(panel):
    f = weights.fit(panel, list(range(90)), 50)
    a, b = (weights.resampled(panel, f, 0, 50, n=200) for _ in range(2))
    assert np.array_equal(a, b)
    lo, hi = np.quantile(a, [0.025, 0.975], axis=0)
    assert (lo - 0.01 <= TRUE["X"].to_numpy()).all() and (TRUE["X"].to_numpy() <= hi + 0.01).all()


def test_resampling_agrees_with_a_plain_refit_on_the_same_days(panel):
    used = list(range(20))
    f = weights.fit(panel, used, 50)
    draw = np.random.default_rng(weights.SEED).multinomial(20, np.full(20, 1 / 20), size=1)[0]
    cols, G, C = weights._sums(panel, used, times=draw.astype(float))
    plain = np.linalg.solve(G + 50 * np.eye(len(cols)), C)[:, 1]
    assert np.allclose(weights.resampled(panel, f, 1, 50, n=1)[0], plain)


def test_scores():
    s = weights.score(np.array([10.0, -10.0, 0.0]), np.array([8.0, -10.0, 1.0]))
    assert s["share"] == pytest.approx(1 - 3 / 20) and s["mae"] == pytest.approx(1.0)
    assert s["r2"] == pytest.approx(1 - 5 / 200)
    assert np.isnan(weights.score(np.zeros(3), np.zeros(3))["share"])


def test_the_penalty_with_the_lowest_error_is_picked(panel):
    best, table = weights.pick_penalty(panel, panel.days[0].day, panel.days[-1].day, choices=(1, 1e7))
    assert best == 1 and len(table) == 2


def test_a_day_with_no_line_at_its_limit_predicts_zero():
    y, costs, days = grid(n_days=40)
    quiet = pd.Timestamp("2021-01-20")
    costs = costs[pd.DatetimeIndex(costs["stamp"]).tz_localize(None).normalize() != quiet]
    p = weights.build_panel(y, costs, days)
    pred = weights.predictions(p, 50)[p.where[quiet]]
    assert pred.shape == (24, 2) and not pred.any()


# --- intervals that are not all as long, as ERCOT's dispatch runs ------------------------------

def one_day(stamps, until=None):
    at = pd.DatetimeIndex(stamps, tz="UTC")
    y = pd.DataFrame({"X": np.arange(len(at), dtype=float)}, index=at)
    if until is not None:
        y["until_utc"] = pd.DatetimeIndex(until, tz="UTC")
    costs = pd.DataFrame({"stamp": at[:1], "constraint": "cable", "cost": [2.0]})
    return weights.build_panel(y, costs, pd.Series(at.tz_localize(None).normalize(), index=at)).days[0]


def test_an_interval_counts_once_in_its_own_hour():
    day = one_day(["2021-06-01 16:55", "2021-06-01 17:00", "2021-06-01 17:05", "2021-06-01 18:00"])
    assert weights.counted(day, pd.DatetimeIndex(["2021-06-01 17:00"], tz="UTC"), 12).tolist() == [0, 1, 1, 0]
    assert weights.counted(day, pd.DatetimeIndex(["2021-06-01 16:00", "2021-06-01 18:00"], tz="UTC"), 12).tolist() == [1, 0, 0, 1]


def test_a_dispatch_run_counts_by_how_long_it_was_in_force_in_the_hours():
    """Twelve runs of five minutes make an hour, so a run in force for a minute counts for a fifth of one."""
    day = one_day(["2021-06-01 16:55:15", "2021-06-01 17:00:15", "2021-06-01 17:01:15", "2021-06-01 17:59:00"],
                  ["2021-06-01 17:00:15", "2021-06-01 17:01:15", "2021-06-01 17:06:15", "2021-06-01 18:04:00"])
    five = pd.DatetimeIndex(["2021-06-01 17:00"], tz="UTC")
    assert weights.counted(day, five, 12) == pytest.approx([15 / 300, 60 / 300, 1.0, 60 / 300])
    both = pd.DatetimeIndex(["2021-06-01 17:00", "2021-06-01 18:00"], tz="UTC")
    assert weights.counted(day, both, 12) == pytest.approx([15 / 300, 60 / 300, 1.0, 1.0])
    assert day.Y.shape == (4, 1)                                         # when a run ended is not a location


def test_a_run_in_force_for_more_than_an_hour_fills_every_hour_it_covers():
    day = one_day(["2021-06-01 16:30"], ["2021-06-01 18:15"])
    counted = lambda *hours: weights.counted(day, pd.DatetimeIndex([f"2021-06-01 {h}:00" for h in hours], tz="UTC"), 12).item()       # noqa: E731
    assert (counted(16), counted(17), counted(18), counted(16, 17, 18)) == pytest.approx((6, 12, 3, 21))
