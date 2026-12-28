"""The two worked examples (ppf.causes_cases): the figures checked by hand before the rules were fixed, and what their charts draw."""
import json

import numpy as np
import pandas as pd
import pytest

from ppf import causes_cases as cc, config, results, weights


def test_one_intervals_lines_add_up_to_what_the_fit_predicts():
    true = pd.DataFrame({"X": [1.0, -0.25, 0.05]}, index=["cable | 1 | A", "cable | 1 | B", "feeder | 2 | A"])
    rng = np.random.default_rng(3)
    stamps = pd.date_range("2022-01-01", periods=60 * 24, freq="h", tz="UTC")
    cost = pd.DataFrame(rng.exponential(80, (len(stamps), 3)) * (rng.random((len(stamps), 3)) < 0.5), index=stamps, columns=true.index)
    long = cost.rename_axis("stamp").reset_index().melt(id_vars="stamp", var_name="constraint", value_name="cost")
    panel = weights.build_panel(cost @ true, long[long["cost"] != 0], pd.Series(stamps.tz_localize(None).normalize(), index=stamps))
    at = next(t for t in stamps[30 * 24:] if (cost.loc[t] != 0).all())
    table, total = cc.interval_lines("spp", panel, 1.0, "X", at, resamples=40)
    assert table["dollars"].sum() == pytest.approx(total["predicted"]) and total["lines"] == 2     # one line under two contingencies is one line
    assert total["predicted"] == pytest.approx(total["actual"], abs=0.5)
    assert table["known"].all() and (table["low"] <= table["dollars"] + 0.5).all()


def test_a_chart_step_without_a_value_is_empty_and_not_zero():
    grid = pd.date_range("2026-12-13T23:00Z", periods=3, freq="5min")
    assert cc.on_grid(pd.Series([1.234, 5.0], index=[grid[0], grid[2]]), grid) == [1.23, None, 5.0]


# --- what is committed ----------------------------------------------------------------------

@pytest.fixture(scope="module")
def text():
    res = results.Results.load()
    return lambda key: res.text(f"causes.{key}")


def drawn(name):
    return json.loads((config.SITE_SRC / "data" / "causes" / f"{name}.json").read_text(encoding="utf-8"))


def test_the_record_price_splits_the_way_the_operator_published_it(text):
    at = lambda name: text(f"nyiso.case.record.{name}")        # noqa: E731
    assert (at("price"), at("energy"), at("losses"), at("congestion")) == ("$7,337.77", "$1,914.92", "$275.81", "$5,147.04")
    assert (at("at"), at("until")) == ("5:45 p.m.", "5:55 p.m.")
    assert text("nyiso.case.reserve.before") == "$1,434.53" and text("nyiso.case.reserve.during") == "$2,865.00"
    assert text("nyiso.case.dayahead") == "$370.00"


def test_the_same_cost_moved_the_price_by_very_different_amounts(text):
    line = lambda name, what: text(f"nyiso.case.record.line.{name}.{what}")        # noqa: E731
    assert line("DUNWODIE_345_SHORE_RD_345_1", "cost") == line("STEWRTAV_138_VALLYSTR_138_2", "cost") == "$4,000"
    assert line("DUNWODIE_345_SHORE_RD_345_1", "dollars") == "$3,893" and line("STEWRTAV_138_VALLYSTR_138_2", "dollars") == "$88"


def test_the_spp_jump_was_the_energy_price_at_both_hubs(text):
    at = lambda name: text(f"spp.case.{name}")        # noqa: E731
    assert at("at") == "8:10 p.m." and at("north.energy") == at("south.energy") == "$1,498.73"
    assert at("north.price") == "$1,488.78" and at("south.price") == "$1,505.92"
    assert at("regulation.before") == "$11.99" and at("regulation.during") == "$625.77"
    assert at("lines.at_peak") == "$1,101.34"


@pytest.mark.parametrize("name,steps", [("longisland", 144), ("spp1213", 60)])
def test_every_series_of_a_replay_covers_every_step(name, steps):
    d = drawn(name)
    assert d["steps"] == steps and 0 <= d["peak"] < steps
    places = d.get("zones", d.get("hubs"))
    assert all(len(x["price"]) == steps for x in places)
    for key in ("shared", "congestion", "reserve", "dayahead", "energy", "regulation", "costliest", "wind"):
        assert key not in d or len(d[key]) == steps, key
    assert all(len(x["values"]) == steps for x in d.get("lines", []))


def test_the_replays_two_parts_are_the_price():
    d = drawn("longisland")
    price = next(z["price"] for z in d["zones"] if z["id"] == d["at"])
    assert all(p is None or abs(p - a - b) < 0.02 for p, a, b in zip(price, d["shared"], d["congestion"]))
    assert price[d["peak"]] == max(p for p in price if p is not None) == 7337.77
