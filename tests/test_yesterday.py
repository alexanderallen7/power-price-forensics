"""The numbers on the "Yesterday on the grid" page (docs/plan.md, Q12)."""
from __future__ import annotations

import json
from datetime import date

import numpy as np
import pandas as pd
import pytest

import synth
from ppf import live, yesterday
from ppf.ingest import daily
from ppf.results import Results

ZONES = ("South Hub", "North Hub")          # SPP, whose reference location is South Hub
LAST = pd.Timestamp("2022-03-01")           # the last day of 60 that start on January 1
NOW = pd.Timestamp("2022-03-02 15:30", tz="UTC")


def prices(days: int = 60, **kwargs) -> pd.DataFrame:
    frame = synth.hourly("spp", "2022-01-01", days, zones=ZONES, **kwargs)[["zone", "ts_utc", "da", "rt"]]
    return frame.sort_values(["zone", "ts_utc"], kind="stable").reset_index(drop=True)     # row for row with table()


def table(frame: pd.DataFrame) -> pd.DataFrame:
    return yesterday.table("spp", frame)


def on(tab: pd.DataFrame, day, zone: str | None = None) -> pd.Series:
    mask = tab["local_date"] == pd.Timestamp(day)
    return mask if zone is None else mask & (tab["zone"] == zone)


def forecasts(tab: pd.DataFrame, first, prem=0.0, low=-50.0, high=50.0, p_up=0.5,
              made=pd.Timestamp("2022-03-02 15:30", tz="UTC")) -> pd.DataFrame:
    rows = tab[tab["local_date"] >= pd.Timestamp(first)]
    return pd.DataFrame({"zone": rows["zone"], "ts_utc": rows["ts_utc"], "prem_mean": prem, "prem_q05": low,
                         "prem_q50": prem, "prem_q95": high, "p_up": p_up, "made_utc": made}).reset_index(drop=True)


# --------------------------------------------------------------------------------------------- which day

def test_yesterday_is_the_latest_day_with_both_prices_at_the_reference():
    frame = prices()
    assert yesterday.latest_day("spp", table(frame)) == LAST
    tab = table(frame)
    frame.loc[on(tab, LAST).to_numpy(), "rt"] = np.nan             # the last day has day-ahead prices only
    assert yesterday.latest_day("spp", table(frame)) == LAST - pd.Timedelta(days=1)


def test_only_the_reference_location_decides_the_day():
    frame = prices()
    tab = table(frame)
    frame.loc[on(tab, LAST, "North Hub").to_numpy(), "rt"] = np.nan
    assert yesterday.latest_day("spp", table(frame)) == LAST


@pytest.mark.parametrize("missing, expected", [(1, LAST), (2, LAST - pd.Timedelta(days=1))])
def test_a_day_needs_23_hours_of_both_prices(missing, expected):
    frame = prices()
    tab = table(frame)
    rows = np.flatnonzero(on(tab, LAST, "South Hub").to_numpy())[:missing]
    frame.loc[rows, "rt"] = np.nan
    assert yesterday.latest_day("spp", table(frame)) == expected


def test_no_day_at_all_is_reported_as_none():
    frame = prices()
    frame["rt"] = np.nan
    assert yesterday.latest_day("spp", table(frame)) is None


# --------------------------------------------------------------------------------------------- the day's prices

def test_average_prices_are_the_reference_locations():
    tab = table(prices())
    got = yesterday.day_summary("spp", tab, LAST)
    ref = tab[on(tab, LAST, "South Hub")]
    assert got["avg_rt"] == pytest.approx(ref["rt"].mean())
    assert got["avg_da"] == pytest.approx(ref["da"].mean())
    assert got["avg_rt"] != pytest.approx(tab[on(tab, LAST)]["rt"].mean())


def test_a_spike_anywhere_in_the_market_is_counted_and_the_highest_is_reported():
    frame = prices()
    tab = table(frame)
    north = np.flatnonzero(on(tab, LAST, "North Hub").to_numpy())
    frame.loc[north[18], "rt"] = 900.0
    frame.loc[north[19], "rt"] = 450.0
    got = yesterday.day_summary("spp", table(frame), LAST)
    assert got["n_spikes"] == 2 and got["top_is_spike"]
    assert got["top_price"] == 900.0 and got["top_zone"] == "North Hub" and got["top_hour"] == 18


def test_a_day_without_a_spike_reports_its_high_and_does_not_call_it_a_spike():
    frame = prices()
    tab = table(frame)
    south = np.flatnonzero(on(tab, LAST, "South Hub").to_numpy())
    frame.loc[south[7], "rt"] = 150.0                      # high for these prices, below the $200 floor
    got = yesterday.day_summary("spp", table(frame), LAST)
    assert got["n_spikes"] == 0 and not got["top_is_spike"]
    assert got["top_price"] == 150.0 and got["top_zone"] == "South Hub" and got["top_hour"] == 7


def test_the_spike_level_rises_with_the_locations_own_recent_prices():
    frame = prices()
    frame[["da", "rt"]] = frame[["da", "rt"]] + 70.0       # median near $100, so the level is near $300
    tab = table(frame)
    south = np.flatnonzero(on(tab, LAST, "South Hub").to_numpy())
    frame.loc[south[5], "rt"] = 250.0
    assert yesterday.day_summary("spp", table(frame), LAST)["n_spikes"] == 0
    frame.loc[south[5], "rt"] = 400.0
    assert yesterday.day_summary("spp", table(frame), LAST)["n_spikes"] == 1


def test_prices_after_the_day_do_not_change_its_spike_count():
    frame = prices(70)
    tab = table(frame)
    day = pd.Timestamp("2022-03-01")
    south = np.flatnonzero(on(tab, day, "South Hub").to_numpy())
    frame.loc[south[5], "rt"] = 260.0
    before = yesterday.day_summary("spp", table(frame), day)
    frame.loc[(tab["local_date"] > day).to_numpy(), "rt"] = 5000.0
    assert yesterday.day_summary("spp", table(frame), day) == before


# --------------------------------------------------------------------------------------------- forecast against outcome

def small() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Sixty days in which real-time is day-ahead plus $4 at South Hub and minus $2 at North Hub."""
    frame = prices()
    frame["da"] = frame["da"].round()                      # whole dollars, so every gap below is exact
    frame["rt"] = frame["da"] + np.where(frame["zone"] == "South Hub", 4.0, -2.0)
    tab = table(frame)
    return tab, forecasts(tab, "2022-02-20", prem=1.0, low=-3.0, high=3.0, p_up=0.9)


def test_the_days_errors_are_taken_over_every_location():
    tab, fc = small()
    got = yesterday.day_scores(yesterday.scored("spp", tab, fc), LAST)
    assert got["n_hours"] == 48
    assert got["mae_da"] == pytest.approx(3.0)             # |4| and |-2|
    assert got["mae_model"] == pytest.approx(3.0)          # |4 - 1| and |-2 - 1|
    assert got["change"] == pytest.approx(0.0)


def test_the_direction_call_is_scored_hour_by_hour():
    tab, fc = small()
    got = yesterday.day_scores(yesterday.scored("spp", tab, fc), LAST)
    assert got["direction"] == pytest.approx(0.5)          # "up" everywhere, and it was up at one of two hubs
    fc.loc[fc["zone"] == "North Hub", "p_up"] = 0.49
    assert yesterday.day_scores(yesterday.scored("spp", tab, fc), LAST)["direction"] == pytest.approx(1.0)


def test_a_probability_of_exactly_one_half_is_a_call_of_up():
    tab, fc = small()
    fc["p_up"] = 0.5
    assert yesterday.day_scores(yesterday.scored("spp", tab, fc), LAST)["direction"] == pytest.approx(0.5)


def test_hours_without_an_outcome_or_a_forecast_are_not_scored():
    tab, fc = small()
    tab = tab.copy()
    drop = np.flatnonzero(on(tab, LAST, "North Hub").to_numpy())[:6]
    tab.loc[drop, "rt"] = np.nan
    tab["prem"] = tab["rt"] - tab["da"]
    rows = yesterday.scored("spp", tab, fc)
    assert yesterday.day_scores(rows, LAST)["n_hours"] == 42
    assert rows["local_date"].min() == pd.Timestamp("2022-02-20")


def test_a_day_with_no_forecast_has_no_scores():
    tab, fc = small()
    assert yesterday.day_scores(yesterday.scored("spp", tab, fc), pd.Timestamp("2022-02-01")) is None


# --------------------------------------------------------------------------------------------- running tally

def test_the_tally_covers_every_scored_day():
    tab, fc = small()
    got = yesterday.tally(yesterday.scored("spp", tab, fc))
    assert got["n_days"] == 10 and got["n_hours"] == 480
    assert got["first"] == pd.Timestamp("2022-02-20") and got["last"] == LAST
    assert got["mae_da"] == pytest.approx(3.0) and got["mae_model"] == pytest.approx(3.0)
    assert got["days_lower"] == 0                          # a tie is not a day the model won


def test_days_the_model_was_closer_are_counted():
    tab, fc = small()
    late = fc["ts_utc"] >= daily.day_start("spp", date(2022, 2, 26))
    fc.loc[late & (fc["zone"] == "South Hub"), "prem_mean"] = 4.0
    fc.loc[late & (fc["zone"] == "North Hub"), "prem_mean"] = -2.0
    got = yesterday.tally(yesterday.scored("spp", tab, fc))
    assert got["days_lower"] == 4                          # February 26, 27, 28 and March 1
    assert got["mae_model"] == pytest.approx(3.0 * 6 / 10)
    assert got["change"] == pytest.approx(-0.4)


def test_coverage_is_the_share_of_outcomes_inside_the_range():
    tab, fc = small()                                      # range is -3 to 3: holds -2, misses 4
    assert yesterday.tally(yesterday.scored("spp", tab, fc))["cover90"] == pytest.approx(0.5)


def test_brier_skill_is_positive_for_a_forecaster_that_knows_and_negative_for_one_that_is_wrong():
    frame = prices(400)
    tab = table(frame)
    fc = forecasts(tab, "2023-01-10")
    truth = (tab.loc[tab["local_date"] >= pd.Timestamp("2023-01-10"), "prem"] > 0).to_numpy()
    fc["p_up"] = np.where(truth, 0.9, 0.1)
    assert yesterday.tally(yesterday.scored("spp", tab, fc))["bss"] > 0.5
    fc["p_up"] = np.where(truth, 0.1, 0.9)
    assert yesterday.tally(yesterday.scored("spp", tab, fc))["bss"] < -0.5


def test_forecasts_made_after_their_day_are_counted_apart():
    tab, fc = small()
    fc["made_utc"] = pd.Timestamp("2022-03-02 15:30", tz="UTC")                      # one pass, after the fact
    early = fc["ts_utc"] >= daily.day_start("spp", date(2022, 2, 28))
    stamps = fc.loc[early, "ts_utc"].dt.tz_convert("America/Chicago").dt.normalize() + pd.Timedelta(hours=10)
    fc.loc[early, "made_utc"] = stamps.dt.tz_convert("UTC")                          # made at 10 a.m. on the day
    got = yesterday.tally(yesterday.scored("spp", tab, fc))
    assert got["n_days"] == 10 and got["n_on_the_day"] == 2


def test_the_tripwire_stops_a_tally_that_looks_too_good():
    good = {"n_days": 30, "change": -0.11}
    with pytest.raises(yesterday.Tripwire):
        yesterday.check_tripwire("spp", good)
    yesterday.check_tripwire("spp", {"n_days": 29, "change": -0.5})                    # too few days to say
    yesterday.check_tripwire("spp", {"n_days": 400, "change": -0.10})
    yesterday.check_tripwire("spp", {"n_days": 400, "change": 0.3})


# --------------------------------------------------------------------------------------------- the chart

def test_the_chart_is_the_reference_location_hour_by_hour():
    tab, fc = small()
    got = yesterday.chart("spp", tab, fc, LAST)
    ref = tab[on(tab, LAST, "South Hub")]
    assert got["hours"] == list(range(24))
    assert got["da"] == [round(v, 2) for v in ref["da"]]
    assert got["rt"] == [round(v, 2) for v in ref["rt"]]
    assert got["pred"] == [round(v + 1.0, 2) for v in ref["da"]]
    assert got["lo"] == [round(v - 3.0, 2) for v in ref["da"]] and got["hi"] == [round(v + 3.0, 2) for v in ref["da"]]


def test_a_missing_hour_stays_missing_in_the_chart():
    tab, fc = small()
    tab = tab.copy()
    tab.loc[np.flatnonzero(on(tab, LAST, "South Hub").to_numpy())[3], "rt"] = np.nan
    assert yesterday.chart("spp", tab, fc, LAST)["rt"][3] is None


# --------------------------------------------------------------------------------------------- the whole run

@pytest.fixture()
def store(tmp_path):
    frame = prices()
    frame["rt"] = frame["da"] + np.where(frame["zone"] == "South Hub", 4.0, -2.0)
    live.write_history("prices", "spp", frame, tmp_path)
    live.write_history("forecasts", "spp", forecasts(table(frame), "2022-02-20", prem=1.0, low=-3.0, high=3.0, p_up=0.9),
                       tmp_path)
    return tmp_path


def run(root, markets=("spp", "caiso"), **kwargs):
    res = Results(root / "live.json")
    out = yesterday.run(res, root=root, out=root / "site", now=NOW, markets=list(markets), log=lambda _: None, **kwargs)
    return res, out


def test_a_run_registers_each_markets_numbers(store):
    res, _ = run(store)
    assert res.text("live.spp.day") == "March 1, 2022"
    assert res.value("live.spp.day_mae_da") == pytest.approx(3.0)
    assert res.text("live.spp.day_mae_da") == "$3.00"
    assert res.value("live.spp.tally_days") == 10
    assert res.text("live.spp.day_direction") == "50.0%"
    assert res.value("live.markets_updated") == 1


def test_a_market_with_nothing_stored_gets_no_numbers_and_is_listed_as_not_updated(store):
    res, out = run(store)
    assert not [k for k in res.entries if k.startswith("live.caiso.")]
    assert [m["key"] for m in out["markets"]] == ["spp"]
    assert "caiso" in [m["key"] for m in out["not_updated"]] and "pjm" in [m["key"] for m in out["not_updated"]]


def test_the_three_markets_that_stop_with_the_public_copy_are_listed_with_the_day_their_data_ends(store):
    _, out = run(store)
    reasons = {m["key"]: m["reason"] for m in out["not_updated"]}
    for market in ("pjm", "miso", "isone"):
        assert "data ends June 22, 2025" in reasons[market]


def test_a_run_writes_the_pages_data(store):
    _, out = run(store)
    saved = json.loads((store / "site" / "yesterday.json").read_text(encoding="utf-8"))
    assert saved == json.loads(json.dumps(out))
    assert saved["updated_utc"] == "2022-03-02T15:30:00Z"
    assert len(saved["markets"][0]["chart"]["rt"]) == 24


def test_the_same_store_gives_the_same_numbers(store):
    first, out1 = run(store)
    second, out2 = run(store)
    assert first.entries == second.entries and out1 == out2


def test_a_tally_that_looks_too_good_stops_the_run(tmp_path):
    frame = prices(120)
    frame["rt"] = frame["da"] + np.where(frame["zone"] == "South Hub", 4.0, -2.0)
    tab = table(frame)
    fc = forecasts(tab, "2022-02-20")
    fc["prem_mean"] = np.where(fc["zone"] == "South Hub", 4.0, -2.0)                 # a forecast that knows the answer
    live.write_history("prices", "spp", frame, tmp_path)
    live.write_history("forecasts", "spp", fc, tmp_path)
    with pytest.raises(yesterday.Tripwire):
        run(tmp_path)


def test_the_run_names_the_highest_price_across_the_markets(tmp_path):
    for market, bump in (("spp", 0.0), ("caiso", 400.0)):
        frame = synth.hourly(market, "2022-01-01", 60, zones=tuple(daily.LOCATIONS[market]))[["zone", "ts_utc", "da", "rt"]]
        frame = frame.sort_values(["zone", "ts_utc"], kind="stable").reset_index(drop=True)
        last = np.flatnonzero((yesterday.table(market, frame)["local_date"] == LAST).to_numpy())
        frame.loc[last[5], "rt"] = 150.0 + bump               # $150 in SPP, $550 in CAISO
        live.write_history("prices", market, frame, tmp_path)
    res, out = run(tmp_path)
    assert res.value("live.summary.top_price") == 550.0 and res.text("live.summary.top_market") == "CAISO"
    assert res.value("live.summary.spike_markets") == 1       # $150 is under the floor, $550 is a spike
    assert out["summary"] == {"top_market": "caiso", "top_is_spike": True, "spike_markets": 1}


def test_each_market_carries_what_is_known_about_its_highest_hour(tmp_path):
    for market in ("spp", "caiso", "ercot"):
        frame = synth.hourly(market, "2022-01-01", 60, zones=tuple(daily.LOCATIONS[market]))[["zone", "ts_utc", "da", "rt"]]
        frame = frame.sort_values(["zone", "ts_utc"], kind="stable").reset_index(drop=True)
        frame.loc[np.flatnonzero((yesterday.table(market, frame)["local_date"] == LAST).to_numpy())[5], "rt"] = 900.0
        live.write_history("prices", market, frame, tmp_path)
    split = {"kind": "market-wide", "shared_above": 860.0, "congestion_above": 2.0, "congestion": 2.5, "reserves": True, "named": False,
             "lines": [], "fails": [], "top_fail": None}
    res, out = run(tmp_path, markets=("spp", "caiso", "ercot"), why={"spp": {"day": "2022-03-01", "status": "explained", **split}})
    found = {m["key"]: m["why"] for m in out["markets"]}
    assert found["spp"]["status"] == "explained" and res.text("live.spp.why.shared") == "$860"
    assert found["caiso"] == found["ercot"] == {"status": "no files"}                             # there was a spike, and nothing to explain it with
    _, out = run(tmp_path, why={"spp": {"day": "2022-02-28", "status": "explained", **split}})     # an answer about another day
    assert {m["key"]: m["why"] for m in out["markets"]}["spp"] == {"status": "no files"}


def test_a_day_without_a_spike_is_quiet_in_every_market(store):
    _, out = run(store)
    assert out["markets"][0]["why"] == {"status": "quiet"}


def test_the_studys_result_is_carried_next_to_the_tally(store):
    study = Results(store / "study.json")
    study.add("model.spp.mae_change", 0.132, "13.2%", source="ppf.benchmark.run")           # the seven-market window
    study.add("main.model.spp.mae_change", 0.118, "11.8%", source="ppf.benchmark.run_main")  # the window the tally follows
    _, out = run(store, study=study)
    assert out["markets"][0]["study_change"] == 0.118
    _, plain = run(store)
    assert plain["markets"][0]["study_change"] is None


def test_the_tally_says_how_many_calendar_days_it_spans_so_missing_days_show():
    tab, fc = small()
    gone = (fc["ts_utc"] >= daily.day_start("spp", date(2022, 2, 23))) & (fc["ts_utc"] < daily.day_start("spp", date(2022, 2, 26)))
    got = yesterday.tally(yesterday.scored("spp", tab, fc[~gone]))
    assert got["n_days"] == 7 and got["span_days"] == 10          # three days in the middle were never forecast


def test_the_pages_data_carries_changes_unrounded_so_a_chart_label_matches_the_table(tmp_path):
    """A change rounded to four places can print one way in the browser and another in the registry."""
    frame = prices()
    rng = np.random.default_rng(5)
    frame["rt"] = frame["da"] + rng.normal(1.0, 4.0, len(frame))
    live.write_history("prices", "spp", frame, tmp_path)
    live.write_history("forecasts", "spp", forecasts(table(frame), "2022-02-20", prem=1.37, low=-3.0, high=3.0, p_up=0.9), tmp_path)
    res, out = run(tmp_path)
    market = out["markets"][0]
    assert market["change"] == res.value("live.spp.tally_change")
    assert market["change"] != round(market["change"], 4)
    for month in market["months"]:
        assert month["change"] != round(month["change"], 4)
    total = sum(m["mae_da"] * m["n_days"] for m in market["months"])        # cents are still rounded for the tooltip
    assert total == pytest.approx(res.value("live.spp.tally_mae_da") * res.value("live.spp.tally_days"), abs=0.2)
