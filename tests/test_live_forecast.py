"""Live forecasts: made by the walk-forward code, made once, and blind to the day they forecast."""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

import synth
from ppf import features, live, model
from ppf.ingest import daily

FAST = {**model.PARAMS, "n_estimators": 30, "min_child_samples": 20, "n_jobs": 2}
FIRST = pd.Timestamp("2022-04-01")
NOW = pd.Timestamp("2022-05-31 15:30", tz="UTC")
ZONES = tuple(daily.LOCATIONS["spp"])


def planted(frame: pd.DataFrame, rng) -> np.ndarray:
    evening = frame["local_hour"].between(17, 21).to_numpy()
    sign = np.where(frame["zone"] == ZONES[0], 1.0, -1.0)
    return 12.0 * evening * sign + rng.normal(0, 6, len(frame))


def prices(days: int = 150) -> pd.DataFrame:
    frame = synth.hourly("spp", "2022-01-01", days, zones=ZONES, premium=planted)
    return frame[["zone", "ts_utc", "da", "rt"]]


def run(root, frame: pd.DataFrame, now=NOW, **kwargs) -> list[date]:
    live.write_history("prices", "spp", frame, root)
    return live.forecast("spp", root, now=now, first=FIRST, params=FAST, models_dir=root / "models",
                         log=lambda _: None, **kwargs)


@pytest.fixture(scope="module")
def stored(tmp_path_factory):
    root = tmp_path_factory.mktemp("live")
    frame = prices()
    made = run(root, frame)
    return root, frame, made


def test_live_forecasts_are_the_walk_forward_forecasts_for_the_same_prices(stored):
    root, frame, _ = stored
    hourly = live.hourly_table("spp", frame)
    table = model.add_targets(features.build("spp", hourly)[0], hourly)
    expected = model.walk_forward(table, features.PRICE_FEATURES, FAST, first=FIRST)
    got = live.read("forecasts", "spp", root)
    both = expected.merge(got, on=["zone", "ts_utc"], suffixes=("", "_live"), validate="1:1")
    assert len(both) == len(expected) == len(got)
    for col in live.FORECAST_COLUMNS:
        assert np.array_equal(both[col].to_numpy(), both[f"{col}_live"].to_numpy()), col


def test_every_day_from_the_first_live_day_is_forecast_once(stored):
    root, _, made = stored
    assert made[0] == date(2022, 4, 1) and made[-1] == date(2022, 5, 30)
    assert len(made) == 60
    got = live.read("forecasts", "spp", root)
    assert not got.duplicated(["zone", "ts_utc"]).any()
    assert live.local_days("spp", got["ts_utc"]).min() == FIRST


def test_each_forecast_carries_the_time_it_was_made(stored):
    root, _, _ = stored
    assert set(live.read("forecasts", "spp", root)["made_utc"]) == {NOW}


def test_a_stored_forecast_is_not_made_again_when_prices_change(stored, tmp_path):
    _, frame, _ = stored
    run(tmp_path, frame)
    before = live.read("forecasts", "spp", tmp_path)
    revised = frame.copy()
    revised["rt"] = revised["rt"] + 40.0                   # as if every preliminary price were replaced
    later = pd.Timestamp("2022-06-03 15:30", tz="UTC")
    assert run(tmp_path, revised, now=later) == []
    pd.testing.assert_frame_equal(live.read("forecasts", "spp", tmp_path), before)


def test_a_forecast_waits_for_the_previous_days_real_time_prices(tmp_path):
    frame = prices()
    stamps = frame["ts_utc"]
    last_two = stamps >= daily.day_start("spp", date(2022, 5, 29))
    frame.loc[last_two, "rt"] = np.nan                     # May 29 and 30 have day-ahead prices only
    made = run(tmp_path, frame)
    assert made[-1] == date(2022, 5, 29)                   # May 28 is in, so May 29 can be forecast
    assert date(2022, 5, 30) not in made                   # May 30 needs May 29's real-time prices


def test_prices_from_the_forecast_day_on_cannot_change_its_forecast(tmp_path):
    target = date(2022, 5, 20)
    frame = prices(140)
    frame = frame[frame["ts_utc"] < daily.day_start("spp", date(2022, 5, 21))].reset_index(drop=True)
    run(tmp_path / "a", frame)
    changed = frame.copy()
    late = changed["ts_utc"] >= daily.day_start("spp", target)
    rng = np.random.default_rng(3)
    changed.loc[late, "rt"] = rng.normal(900, 200, int(late.sum()))
    changed.loc[late, "da"] = rng.normal(400, 100, int(late.sum()))
    run(tmp_path / "b", changed)
    a = live.read("forecasts", "spp", tmp_path / "a")
    b = live.read("forecasts", "spp", tmp_path / "b")
    on_day = a["ts_utc"] >= daily.day_start("spp", target)
    assert on_day.sum() == 24 * len(ZONES)
    pd.testing.assert_frame_equal(a.loc[on_day, live.FORECAST_COLUMNS], b.loc[on_day, live.FORECAST_COLUMNS], check_exact=True)


def test_the_blocks_models_are_kept_and_used_again(stored, tmp_path, monkeypatch):
    _, frame, _ = stored
    short = frame[frame["ts_utc"] < daily.day_start("spp", date(2022, 5, 30))]
    run(tmp_path, short, now=pd.Timestamp("2022-05-30 15:30", tz="UTC"))
    kept = list((tmp_path / "models").glob("spp_2022-04-01_*.json.gz"))
    assert len(kept) == 1

    def refuse(*args, **kwargs):
        raise AssertionError("the block was fit a second time")

    monkeypatch.setattr(model, "fit_models", refuse)
    assert run(tmp_path, frame) == [date(2022, 5, 30)]


def test_no_day_before_the_first_live_day_is_forecast(tmp_path):
    frame = prices(120)
    made = live.forecast_days("spp", live.hourly_table("spp", frame), set(), first=pd.Timestamp("2022-04-20"),
                             today_=date(2022, 4, 30))
    assert made[0] == pd.Timestamp("2022-04-20")


def test_no_day_after_today_is_forecast(tmp_path):
    frame = prices(120)
    made = live.forecast_days("spp", live.hourly_table("spp", frame), set(), first=FIRST, today_=date(2022, 4, 10))
    assert made[-1] == pd.Timestamp("2022-04-10")


def test_first_live_day_is_the_day_after_the_four_market_window_ends():
    from ppf import extend
    assert live.MARKETS == extend.MARKETS == ["nyiso", "ercot", "spp", "caiso"]
    assert set(live.FIRST_DAY) == set(live.MARKETS)
    assert set(live.FIRST_DAY.values()) == {pd.Timestamp("2026-12-01")}


# --------------------------------------------------------------------------------------------- the cut-off check

def test_stored_forecasts_come_back_the_same_from_a_store_that_ends_where_the_day_begins(stored):
    from ppf import livebuild
    root, _, _ = stored
    days = [date(2022, 5, 10), date(2022, 5, 25)]
    got = livebuild.cutoff("spp", root, days=days, params=FAST, models_dir=root / "models", log=lambda _: None)
    assert got == {"days": 2, "n": 2 * 24 * len(ZONES), "n_identical": 2 * 24 * len(ZONES)}


def test_the_cut_off_check_counts_a_stored_forecast_that_differs(stored, tmp_path):
    import shutil
    from ppf import livebuild
    root, _, _ = stored
    copy = tmp_path / "live"
    shutil.copytree(root, copy)
    day = date(2022, 5, 25)
    rows = live.read("forecasts", "spp", copy)
    on_day = (rows["ts_utc"] >= daily.day_start("spp", day)) & (rows["ts_utc"] < daily.day_start("spp", date(2022, 5, 26)))
    changed = rows[on_day].copy()
    changed.loc[changed["zone"] == ZONES[0], "prem_mean"] += 0.5
    live.write_day("forecasts", "spp", day, changed, copy)
    got = livebuild.cutoff("spp", copy, days=[day], params=FAST, models_dir=copy / "models", log=lambda _: None)
    assert got["n"] == 24 * len(ZONES) and got["n_identical"] == 24


def test_the_cut_off_check_picks_days_from_the_latest_block_when_none_are_named(stored):
    from ppf import livebuild
    root, _, _ = stored
    got = livebuild.cutoff("spp", root, params=FAST, models_dir=root / "models", log=lambda _: None)
    assert got["days"] == livebuild.CUTOFF_DAYS and got["n"] == got["n_identical"] == livebuild.CUTOFF_DAYS * 24 * len(ZONES)


def test_forgetting_a_markets_models_leaves_the_other_markets_alone(tmp_path):
    models = tmp_path / "models"
    models.mkdir()
    for name in ("spp_2026-10-01_abcd1234.json.gz", "spp_2026-07-01_abcd1234.json.gz", "caiso_2026-10-01_abcd1234.json.gz"):
        (models / name).write_bytes(b"x")
    assert live.forget_models("spp", models) == 2
    assert sorted(p.name for p in models.iterdir()) == ["caiso_2026-10-01_abcd1234.json.gz"]
    assert live.forget_models("spp", models) == 0
