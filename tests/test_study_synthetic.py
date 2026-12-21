"""The New York study run on a small made-up grid where the right answers are known in advance."""
import json

import numpy as np
import pandas as pd
import pytest

from ppf import clean, config, nyiso_study
from ppf.results import Results

ZONES = nyiso_study.ZONES
TZ = config.NYISO_TZ


def planted_grid() -> pd.DataFrame:
    """Eleven zones at a flat $31 from December 2020 through February 2021, with four planted events.

    1. A statewide event: energy at $500 in every zone for six intervals on January 15 from 6 p.m.
    2. Long Island congestion of $600 for three intervals on February 10 from 5 p.m.
    3. Long Island congestion of $300 for one interval on February 12 at 8 a.m.
    4. A statewide event on December 20, 2020, which is before the study window and must not count.
    """
    stamps = pd.date_range("2020-12-01 05:00", "2021-03-01 05:00", freq="5min", tz="UTC", inclusive="left")
    frame = pd.DataFrame({
        "ts_utc": pd.DatetimeIndex(np.tile(stamps.values, len(ZONES))).tz_localize("UTC"),
        "zone": np.repeat(ZONES, len(stamps)),
        "energy": 30.0, "losses": 1.0, "congestion": 0.0,
    })
    local = frame["ts_utc"].dt.tz_convert(TZ).dt.tz_localize(None)

    def at(start: str, intervals: int) -> pd.Series:
        first = pd.Timestamp(start)
        return (local >= first) & (local < first + pd.Timedelta(minutes=5 * intervals))

    long_island = frame["zone"] == "LONGIL"
    frame.loc[at("2021-01-15 18:00", 6), "energy"] = 500.0
    frame.loc[long_island & at("2021-02-10 17:00", 3), "congestion"] = 600.0
    frame.loc[long_island & at("2021-02-12 08:00", 1), "congestion"] = 300.0
    frame.loc[at("2020-12-20 18:00", 6), "energy"] = 500.0
    frame["lbmp"] = frame["energy"] + frame["losses"] + frame["congestion"]
    frame = pd.concat([frame, clean.local_parts(frame["ts_utc"], TZ)], axis=1)
    frame["zone"] = pd.Categorical(frame["zone"], categories=ZONES)
    return frame


@pytest.fixture(scope="module")
def study(tmp_path_factory):
    """Run Q1 and Q2 once on the planted grid, writing derived tables to a temporary folder."""
    derived = tmp_path_factory.mktemp("derived")
    patch = pytest.MonkeyPatch()
    patch.setattr(config, "DERIVED", derived)
    try:
        res = Results(derived / "results.json")
        tables: dict = {}
        nyiso_study.q1(planted_grid(), res, tables)
        spikes = pd.read_parquet(derived / "nyiso_spikes.parquet")
        spikes["zone"] = pd.Categorical(spikes["zone"], categories=ZONES)
        nyiso_study.q2(spikes, res, tables)
    finally:
        patch.undo()
    return res, tables, spikes


def test_every_planted_spike_interval_is_counted_and_nothing_else(study):
    res, _, _ = study
    assert res.value("nyiso.q1.spike_intervals") == 6 * 11 + 3 + 1
    assert res.value("nyiso.q1.zone.K.spikes") == 10
    assert res.value("nyiso.q1.zone.A.spikes") == 6


def test_spikes_before_the_study_window_are_left_out(study):
    res, _, spikes = study
    assert spikes["local_date"].min() >= pd.Timestamp(config.START)
    assert res.text("nyiso.q1.year.2021.share") == "100%"


def test_intervals_join_into_the_planted_events(study):
    res, tables, _ = study
    assert res.value("nyiso.q1.events") == 11 + 2
    assert res.value("nyiso.q1.event_median_min") == 30
    assert sorted(tables["events"].query("zone == 'LONGIL'")["minutes"]) == [5, 15, 30]


def test_the_highest_price_is_reported_with_its_zone_day_and_congestion(study):
    res, _, _ = study
    assert res.text("nyiso.q1.max_price") == "$631.00"
    assert res.text("nyiso.q1.max_price_zone") == "Long Island"
    assert res.text("nyiso.q1.max_price_when") == "February 10, 2021"
    assert res.text("nyiso.q1.max_price_congestion") == "$600.00"


def test_severity_counts_use_the_published_tiers(study):
    res, _, _ = study
    assert res.value("nyiso.q1.ge500") == 66 + 3          # $501 statewide and $631 on Long Island
    assert res.value("nyiso.q1.ge1000") == 0


def test_statewide_and_local_spikes_are_told_apart(study):
    res, _, spikes = study
    assert set(spikes.loc[spikes["zone"] != "LONGIL", "cls"]) == {"system"}
    assert res.text("nyiso.q2.share_system") == "94%"
    assert res.text("nyiso.q2.zone.K.share_congestion") == "40%"
    assert res.text("nyiso.q2.upstate_share_system") == "100%"


def test_breadth_and_co_spiking_match_the_planted_pattern(study):
    res, _, _ = study
    assert res.text("nyiso.q2.breadth_all") == "60%"            # 6 of the 10 spike intervals involve every zone
    assert res.text("nyiso.q2.breadth_one") == "40%"
    assert res.text("nyiso.q2.li_alone_share") == "40%"
    assert res.text("nyiso.q2.cospike.K_given_J") == "100%"     # when the city spikes, Long Island always does
    assert res.text("nyiso.q2.cospike.J_given_K") == "60%"


def test_timing_shares_follow_the_planted_hours(study):
    res, _, _ = study
    assert res.text("nyiso.q1.winter_share") == "100%"
    assert res.text("nyiso.q1.evening_share") == "99%"          # all but the one 8 a.m. interval
    assert res.text("nyiso.q1.peak_hour") == "6 p.m."


def test_running_the_study_twice_registers_identical_numbers(study, tmp_path, monkeypatch):
    first, _, _ = study
    monkeypatch.setattr(config, "DERIVED", tmp_path)
    again = Results(tmp_path / "results.json")
    nyiso_study.q1(planted_grid(), again, {})
    q1_keys = [k for k in first.entries if k.startswith("nyiso.q1.")]
    assert json.dumps({k: first.entries[k] for k in q1_keys}, sort_keys=True) == json.dumps(again.entries, sort_keys=True)
