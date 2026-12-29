"""The second way to read a line's weight, added after the results: where one limit alone had a cost, the charge over that cost is the weight."""
import numpy as np
import pandas as pd
import pytest

from ppf import causes, clean, direct, weights

TRUE = {"CABLE | 1 | BASE CASE": 0.9, "FEEDER | 2 | LOSS OF X": -0.25, "STUB | 3 | BASE CASE": 0.03}
SPIKE = pd.DatetimeIndex(["2022-06-24 21:00", "2022-06-24 22:00"], tz="UTC")            # 5 and 6 p.m. in New York


def grid(new=None, shaky=False, moved=0.0, seed=4):
    """Two months with five-minute intervals. Three lines come and go, and all of them have a cost through the event. `new` adds
    lines that cost something in the event only, `shaky` gives the cable another weight each day, and `moved` changes the event's charges."""
    rng = np.random.default_rng(seed)
    ts = pd.date_range("2022-05-25", periods=60 * 288, freq="5min", tz="America/New_York").tz_convert("UTC")
    cost = pd.DataFrame(rng.exponential(60, (len(ts), 3)) * (rng.random((len(ts), 3)) < 0.3), index=ts, columns=list(TRUE))
    cost["FEEDER | 2 | LOSS OF X"] *= -1
    event = np.isin(ts.floor("h"), SPIKE)
    cost.loc[event] = np.array([1000.0, -200.0, 1000.0]) * (1 + rng.random((event.sum(), 3)))
    weight = pd.Series(TRUE)
    for name, (w, values) in (new or {}).items():
        cost[name], weight[name] = 0.0, w
        cost.loc[event, name] = values(rng, event.sum())
    day = pd.Series(clean.local_parts(ts.to_series(), "America/New_York")["local_date"].to_numpy(), index=ts)
    y = cost @ weight
    if shaky:
        y += cost["CABLE | 1 | BASE CASE"] * (day.dt.day.to_numpy() % 5 - 2) * 0.1
    y[event] += moved
    long = cost.rename_axis("stamp").reset_index().melt(id_vars="stamp", var_name="constraint", value_name="cost")
    panel = weights.build_panel(pd.DataFrame({"LONGIL": y, "WEST": 0.0}, index=ts), long[long["cost"] != 0], day)
    return causes.Fits("nyiso", panel, 5, {}, per_hour=12)


def test_a_weight_is_read_where_the_line_had_the_only_cost():
    fits = grid()
    used = [i for i, d in enumerate(fits.panel.days) if d.day != pd.Timestamp("2022-06-24")]
    known = direct.alone(*direct.rows(fits.panel, used, 0))
    assert {fits.panel.names[c]: round(w, 6) for c, w in known.items()} == TRUE


def test_every_line_gets_its_dollars_and_nothing_is_solved():
    out = direct.read(grid(), "LONGIL", SPIKE)
    assert out["settled"] and out["unknown"] == 0 and out["n"] == 24
    assert [x["line"] for x in out["lines"]] == ["CABLE | 1", "FEEDER | 2", "STUB | 3"] and all(x["read"] for x in out["lines"])
    assert sum(x["dollars"] for x in out["lines"]) == pytest.approx(out["charge"]) == pytest.approx(out["held"])
    assert out["lines"][0]["dollars"] == pytest.approx(2 * 0.9 * 1500, rel=0.1)


def test_taking_one_line_out_can_leave_the_next_one_alone():
    """The second line never has the only cost. The first one does, and once its dollars are gone the second can be read."""
    costs = pd.DataFrame({"interval": [0, 1, 2, 3, 3, 4, 4, 5, 5], "constraint": [7, 7, 7, 7, 9, 7, 9, 7, 9], "cost": [10.0, 20, 30, 10, 40, 10, 50, 10, 60]})
    charge = np.array([5.0, 10, 15, 5 + 8, 5 + 10, 5 + 12])
    assert direct.alone(costs, charge, np.array([1, 2, 3, 1, 2, 3])) == {7: 0.5, 9: pytest.approx(0.2)}


@pytest.mark.parametrize("cost,charge,day,why", [
    ([4.0, 4, 4], [2.0, 2, 2], [1, 2, 3], "a cost under five dollars"),
    ([10.0, 10, 10], [5.0, 5, 5], [1, 1, 2], "two days only"),
    ([10.0, 10, 10], [5.0, 6, 5], [1, 2, 3], "readings that disagree"),
])
def test_a_weight_needs_three_days_that_agree(cost, charge, day, why):
    costs = pd.DataFrame({"interval": [0, 1, 2], "constraint": 7, "cost": cost})
    assert direct.alone(costs, np.array(charge), np.array(day)) == {}, why


def test_the_events_own_days_are_never_read():
    """A charge on the event's day that no weight explains changes what is left over and no weight."""
    calm, moved = (direct.read(f, "LONGIL", SPIKE) for f in (grid(), grid(moved=5000.0)))
    assert [x["dollars"] for x in calm["lines"]] == pytest.approx([x["dollars"] for x in moved["lines"]])
    assert not moved["settled"] and "close" in moved["fails"]


def test_a_line_no_other_day_shows_is_solved_on_half_of_the_event_and_tried_on_the_rest():
    out = direct.read(grid({"NEW | 4 | BASE CASE": (0.8, lambda rng, n: 4000 * rng.random(n))}), "LONGIL", SPIKE)
    first = out["lines"][0]
    assert out["settled"] and out["unknown"] == 1 and first["line"] == "NEW | 4" and not first["read"]
    assert first["dollars"] == pytest.approx(2 * 0.8 * 2000, rel=0.25)


def test_two_new_lines_that_moved_together_settle_nothing():
    """Either one alone could carry the charge, so neither may be called the line that did."""
    same = np.random.default_rng(8).random(24) * 12000
    out = direct.read(grid({"NEW | 4 | BASE CASE": (0.5, lambda rng, n: same), "TWIN | 5 | BASE CASE": (0.3, lambda rng, n: same * 1.001)}), "LONGIL", SPIKE)
    assert not out["settled"] and out["fails"] == ["needed"]


def test_more_new_lines_than_the_event_can_tell_apart_settle_nothing():
    many = {f"NEW {k} | {k} | BASE CASE": (0.5, lambda rng, n: 900 * rng.random(n)) for k in range(10, 17)}          # 24 intervals for 7 weights
    out = direct.read(grid(many), "LONGIL", SPIKE)
    assert out["unknown"] == 7 and "enough" in out["fails"] and not out["settled"]


def test_a_line_whose_weight_changes_from_day_to_day_is_not_read():
    out = direct.read(grid(shaky=True), "LONGIL", SPIKE)
    assert not next(x for x in out["lines"] if x["line"] == "CABLE | 1")["read"]


def test_an_event_without_a_usable_interval_has_no_reading():
    assert direct.read(grid(), "LONGIL", pd.DatetimeIndex(["2023-01-05 21:00"], tz="UTC")) is None


def test_dispatch_runs_are_added_up_by_how_long_they_were_in_force():
    """Every second run is cut short after a minute, and the one after it starts early."""
    fits = grid()
    even = direct.read(fits, "LONGIL", SPIKE)
    for d in fits.panel.days:
        at, odd = d.stamps, np.arange(len(d.stamps)) % 2 == 1
        d.stamps = pd.DatetimeIndex(np.where(odd, (at - pd.Timedelta(minutes=4)).values, at.values), tz="UTC")
        d.until = np.append(d.stamps.values[1:], (at[-1:] + pd.Timedelta(minutes=5)).values)
    out = direct.read(fits, "LONGIL", SPIKE)
    d = fits.panel.days[fits.panel.where[pd.Timestamp("2022-06-24")]]
    inside, minutes = np.isin(d.stamps.floor("h"), SPIKE), (d.until - d.stamps.values) / np.timedelta64(1, "m")
    assert sorted(set(minutes[inside])) == [1.0, 9.0]
    assert out["charge"] == pytest.approx(float((d.Y[inside, 0] * minutes[inside]).sum()) / 60) and out["charge"] != pytest.approx(even["charge"], rel=1e-3)
    assert out["settled"] and sum(x["dollars"] for x in out["lines"]) == pytest.approx(out["charge"]) == pytest.approx(out["held"])
