"""The JSON the site draws from: file naming, number packing and the map shape decoder."""
import json

import numpy as np
import pandas as pd
import pytest

from ppf import config, sitedata


def test_energy_file_never_shares_a_name_with_a_zone_file():
    letters = [config.zone_letter(z) for z in config.NYISO_ZONE_ORDER]
    zone_names = {sitedata.zone_detail_name(z, 2025, 6) for z in letters}
    assert sitedata.energy_detail_name(2025, 6) not in zone_names
    assert len(zone_names) == len(letters)


def test_detail_names_carry_year_and_month():
    assert sitedata.energy_detail_name(2022, 12) == "energy_2022-12.json"
    assert sitedata.zone_detail_name("K", 2022, 3) == "K_2022-03.json"


def test_clean_rounds_scales_and_marks_missing_as_null():
    assert sitedata.clean([1.26, np.nan, -3.5], decimals=1) == [1.3, None, -3.5]
    assert sitedata.clean([12.34, 0.04], scale=10) == [123, 0]


def test_clean_output_is_valid_json_without_nan():
    text = json.dumps(sitedata.clean([np.nan, 2.0]), allow_nan=False)
    assert text == "[null, 2]"


def test_records_converts_numpy_types_and_missing_values():
    df = pd.DataFrame({"zone": ["A"], "n": np.array([3], dtype="int64"), "rate": [0.123456], "gap": [np.nan],
                       "flag": np.array([True]), "when": [pd.Timestamp("2022-12-24")]})
    row = sitedata.records(df)[0]
    assert row == {"zone": "A", "n": 3, "rate": 0.1235, "gap": None, "flag": True, "when": "2022-12-24T00:00:00"}
    json.dumps(row, allow_nan=False)


@pytest.fixture
def topo():
    # Two unit squares side by side that share one edge (arc 1), delta-encoded as TopoJSON does.
    return {
        "transform": {"scale": [0.5, 0.5], "translate": [10.0, 40.0]},
        "arcs": [
            [[2, 0], [-2, 0], [0, 2], [2, 0]],      # left square, three outer sides: (11,40)>(10,40)>(10,41)>(11,41)
            [[2, 2], [0, -2]],                      # shared edge: (11,41)>(11,40)
            [[2, 0], [2, 0], [0, 2], [-2, 0]],      # right square, three outer sides: (11,40)>(12,40)>(12,41)>(11,41)
        ],
        "objects": {"states": {"geometries": [
            {"type": "Polygon", "id": "36", "arcs": [[0, 1]]},
            {"type": "Polygon", "id": "42", "arcs": [[2, 1]]},
            {"type": "Polygon", "id": "99", "arcs": [[0, 1]]},
        ]}},
    }


def test_topojson_decoder_rebuilds_closed_rings_in_degrees(topo):
    feats = sitedata.topo_to_features(topo, "states", {"36": "New York", "42": "Pennsylvania"}, min_step=0)
    ny = next(f for f in feats if f["properties"]["name"] == "New York")
    ring = ny["geometry"]["coordinates"][0][0]
    assert ring[0] == ring[-1]
    assert {tuple(p) for p in ring} == {(11.0, 40.0), (10.0, 40.0), (10.0, 41.0), (11.0, 41.0)}


def test_topojson_decoder_keeps_only_requested_shapes_sorted_by_name(topo):
    feats = sitedata.topo_to_features(topo, "states", {"36": "New York", "42": "Pennsylvania"}, min_step=0)
    assert [f["properties"]["name"] for f in feats] == ["New York", "Pennsylvania"]


def test_topojson_decoder_reverses_arcs_given_as_negative_indices(topo):
    topo["objects"]["states"]["geometries"][1]["arcs"] = [[2, ~1]]
    topo["arcs"][1] = [[2, 0], [0, 2]]              # shared edge now stored upward: (11,40)>(11,41)
    feats = sitedata.topo_to_features(topo, "states", {"42": "Pennsylvania"}, min_step=0)
    ring = feats[0]["geometry"]["coordinates"][0][0]
    assert ring[0] == ring[-1] == [11.0, 40.0]


def test_zone_meta_lists_eleven_zones_west_to_southeast():
    meta = sitedata.zone_meta()
    assert [z["id"] for z in meta] == list("ABCDEFGHIJK")
    assert all(40 < z["lat"] < 45.5 and -80 < z["lon"] < -71.5 for z in meta)


def test_dump_writes_compact_json_with_no_carriage_returns(tmp_path):
    sitedata.dump(tmp_path / "a" / "x.json", {"text": "line one\nline two", "n": [1, 2.5, None]})
    raw = (tmp_path / "a" / "x.json").read_bytes()
    assert raw == b'{"text":"line one\\nline two","n":[1,2.5,null]}'


# ---------------------------------------------------------------------------------------------
# Phase 2: state outlines, the seven-market file and the case study files
# ---------------------------------------------------------------------------------------------

def named(topo):
    names = {"36": "New York", "42": "Pennsylvania", "99": "Nowhere"}
    for geom in topo["objects"]["states"]["geometries"]:
        geom["properties"] = {"name": names[geom["id"]]}
    topo["objects"]["states"]["geometries"].append({"type": "Polygon", "id": "02", "arcs": [[0, 1]],
                                                    "properties": {"name": "Alaska"}})
    return topo


def test_state_shapes_take_names_from_the_atlas_and_skip_alaska_by_default(topo):
    feats = sitedata.state_shapes(named(topo), min_step=0)
    assert [f["properties"]["name"] for f in feats] == ["New York", "Nowhere", "Pennsylvania"]


def test_state_shapes_can_be_limited_to_named_states(topo):
    feats = sitedata.state_shapes(named(topo), ids=["42"], min_step=0)
    assert [f["properties"]["name"] for f in feats] == ["Pennsylvania"]


def test_case_file_gets_its_color_bins_and_whole_dollar_detail(tmp_path, monkeypatch):
    derived = tmp_path / "derived"
    derived.mkdir()
    monkeypatch.setattr(config, "DERIVED", derived)
    payload = {"key": "uri", "title": "Winter Storm Uri", "start": "2021-02-10", "end": "2021-02-20", "cap": 8900.0,
               "markets": [{"key": "ercot", "fine": {"minutes": 15, "series": {"HB_NORTH": [18.514, None, 9001.49]}}}],
               "temps": {"hours": [], "cities": []}}
    (derived / "case_uri.json").write_text(json.dumps(payload), encoding="utf-8")
    sitedata.cases(tmp_path / "out", keys=["uri"], shapes={"uri": []})
    out = json.loads((tmp_path / "out" / "cases" / "uri.json").read_text(encoding="utf-8"))
    assert out["bins"] == sitedata.CASE_BINS["uri"] and out["shapes"] == []
    assert out["markets"][0]["fine"]["series"]["HB_NORTH"] == [19, None, 9001]


def test_every_case_has_bins_and_a_list_of_states():
    from ppf import cases
    assert set(sitedata.CASE_BINS) == set(sitedata.CASE_STATES) == set(cases.CASES)
    for bins in sitedata.CASE_BINS.values():
        assert bins == sorted(bins) and len(bins) == 5


# --- the model and trading pages ------------------------------------------------------------------

def test_quarterly_weights_each_month_by_its_hours():
    months = pd.DataFrame({
        "key": ["pjm"] * 4 + ["spp"],
        "month": pd.to_datetime(["2022-01-01", "2022-02-01", "2022-03-01", "2022-04-01", "2022-05-01"]),
        "n": [10, 30, 60, 5, 7], "mae_da": [1.0, 2.0, 3.0, 9.0, 4.0], "mae_model": [2.0, 2.0, 2.0, 8.0, 5.0],
        "mae_median": [1.0, 1.0, 1.0, 1.0, 1.0]})
    q = sitedata.quarterly(months)
    assert list(q["key"]) == ["pjm", "pjm", "spp"]
    assert list(q["quarter"]) == ["2022 Q1", "2022 Q2", "2022 Q2"]
    first = q.iloc[0]
    assert first["n"] == 100
    assert first["mae_da"] == pytest.approx((10 * 1 + 30 * 2 + 60 * 3) / 100)
    assert first["change"] == pytest.approx(2.0 / first["mae_da"] - 1)
    assert q.iloc[2]["change"] == pytest.approx(0.25)


def test_histogram_counts_every_run_once_on_even_steps():
    h = sitedata.histogram([-5.0, -1.0, 0.0, 2.0, 2.0, 9.0], bins=7)
    assert sum(h["count"]) == 6
    assert len(h["count"]) == 7 and len(h["edges"]) == 8
    assert h["edges"][0] <= -5 and h["edges"][-1] >= 9
    steps = np.diff(h["edges"])
    assert np.allclose(steps, steps[0])


def trading_tables():
    days = pd.date_range("2022-01-01", periods=5, freq="D")
    daily = pd.DataFrame({"local_date": days, "profit": [0.0, 10.4, -3.2, 0.0, 5.0], "trades": [0, 3, 2, 0, 1]})
    daily["cum"] = daily["profit"].cumsum()
    daily["bankroll"] = 100_000 + daily["cum"]
    daily["lo"], daily["mid"], daily["hi"] = daily["cum"] - 20, daily["cum"] - 5, daily["cum"] + 9
    daily["cum_pjm"], daily["cum_spp"] = daily["cum"] * 0.75, daily["cum"] * 0.25
    daily["flat_cum"] = daily["cum"] / 10
    daily["flat_lo"], daily["flat_mid"], daily["flat_hi"] = daily["flat_cum"] - 3, daily["flat_cum"] - 1, daily["flat_cum"] + 2
    by_market = pd.DataFrame({"market": ["spp", "pjm"], "profit": [3.05, 9.15], "trades": [2, 4], "mwh": [20.0, 51.5],
                              "hit_rate": [0.5, 0.75], "profit_per_mwh": [0.15, 0.18], "sharpe": [0.4, np.nan],
                              "drawdown": [3.2, 0.0], "days": [5, 5], "shuffle_percentile": [0.6, 0.9]})
    return {"daily": daily, "markets": by_market,
            "years": pd.DataFrame({"year": [2022], "profit": [12.2], "trades": [6], "days": [5]}),
            "shuffles": pd.DataFrame({"profit": [-40.0, -3.0, 2.0, 15.0], "flat": [-4.0, -1.0, 0.5, 2.0]}),
            "flat": by_market.assign(always_short_per_mwh=[0.4, -0.2]),
            "costs": pd.DataFrame({"cost": [0.5, 2.5], "profit": [20.0, -1.0], "trades": [9, 2], "sharpe": [1.0, -0.2],
                                   "hit_rate": [0.6, 0.5], "mwh": [80.0, 12.0], "profit_per_mwh": [0.25, -0.08]})}


def test_trading_payload_holds_the_path_the_band_and_the_shuffles():
    payload = sitedata.trading_payload(trading_tables(), profit=12.2, bankroll=100_000.0)
    json.dumps(payload, allow_nan=False)
    assert payload["days"] == ["2022-01-01", "2022-01-02", "2022-01-03", "2022-01-04", "2022-01-05"]
    assert payload["cum"] == [0, 10, 7, 7, 12]                       # whole dollars
    assert payload["band"]["lo"][0] == -20 and payload["band"]["hi"][-1] == 21
    assert set(payload["by_market"]) == {"pjm", "spp"} and payload["by_market"]["spp"][-1] == 3
    assert payload["profit"] == 12.2 and payload["bankroll"] == 100_000.0
    assert sum(payload["shuffles"]["count"]) == 4
    assert [m["market"] for m in payload["markets"]] == ["spp", "pjm"]
    assert payload["markets"][1]["sharpe"] is None                   # missing values become null
    assert payload["costs"][0]["cost"] == 0.5
    flat = payload["flat"]
    assert flat["cum"] == [0, 1, 1, 1, 1] and flat["band"]["hi"][-1] == 3
    assert sum(flat["shuffles"]["count"]) == 4
    assert flat["markets"][0]["always_short_per_mwh"] == 0.4
    assert "flat_cum" not in payload["by_market"]


def model_tables():
    scores = pd.DataFrame({"key": ["pjm", "nyiso", "nyiso_prices"], "n_hours": [100, 80, 80], "n_days": [5, 4, 4],
                           "mae_da": [10.0, 8.0, 8.0], "mae_model": [10.5, 7.9, 8.1], "mae_median": [9.9, 7.8, 7.9],
                           "mae_change": [0.05, -0.0125, 0.0125], "dm_mean": [-0.5, 0.1, -0.1], "dm_se": [0.4, 0.2, 0.2], "dm_p": [0.2, 0.6, 0.7],
                           "first": pd.to_datetime(["2022-01-01"] * 3), "last": pd.to_datetime(["2022-01-05"] * 3)})
    events = pd.DataFrame({"key": ["pjm", "nyiso", "nyiso_prices"], "event": ["up"] * 3, "bss": [0.01, 0.02, 0.0],
                           "lo": [-0.01, 0.01, -0.01], "hi": [0.03, 0.03, 0.01], "rate": [0.4, 0.45, 0.45],
                           "brier_model": [0.24, 0.23, 0.24], "brier_base": [0.243, 0.235, 0.24],
                           "logloss_model": [0.67, 0.66, 0.68], "logloss_base": [0.68, 0.67, 0.68]})
    reliability = pd.DataFrame({"key": ["pjm", "pjm"], "event": ["up", "up"], "bin": [1, 2], "n": [50, 50],
                                "mean_p": [0.3, 0.5], "share": [0.31, 0.52]})
    by_month = pd.DataFrame({"key": ["pjm"], "month": pd.to_datetime(["2022-01-01"]), "n": [100], "mae_da": [10.0],
                             "mae_model": [10.5], "mae_median": [9.9]})
    by_hour = pd.DataFrame({"key": ["pjm"] * 2, "hour": [0, 1], "prem": [-1.0, 0.5], "predicted": [-0.5, 0.2],
                            "mae_da": [9.0, 11.0], "mae_model": [9.5, 11.5]})
    verdicts = pd.DataFrame({"key": ["pjm", "nyiso"], "rule1": [False, False], "rule2": [False, True],
                             "adds": [False, False], "tripwire": [False, False]})
    return {"scores": scores, "events": events, "reliability": reliability, "by_month": by_month, "by_hour": by_hour,
            "verdicts": verdicts}


def test_model_payload_joins_scores_to_verdicts_and_keeps_the_comparison_model_apart():
    payload = sitedata.model_payload(model_tables(), order=["nyiso", "pjm"], names={"nyiso": "NYISO", "pjm": "PJM"})
    json.dumps(payload, allow_nan=False)
    assert [m["key"] for m in payload["markets"]] == ["nyiso", "pjm"]
    assert payload["markets"][0]["name"] == "NYISO" and payload["markets"][0]["rule2"] is True
    assert payload["markets"][1]["dm_se"] is not None
    assert [m["key"] for m in payload["other"]] == ["nyiso_prices"]
    assert payload["quarters"] == ["2022 Q1"]
    assert payload["by_quarter"][0]["change"] == pytest.approx(0.05)
    assert payload["events"][0]["event"] == "up"
    assert payload["reliability"][0]["mean_p"] == 0.3
    assert payload["by_hour"][1]["hour"] == 1


def test_trading_payload_carries_the_second_run_when_it_was_stored():
    tables = trading_tables()
    daily = tables["daily"]
    daily["run2_cum"] = daily["cum"] / 4
    daily["run2_bankroll"] = 100_000 + daily["run2_cum"]
    daily["run2_lo"], daily["run2_mid"], daily["run2_hi"] = daily["run2_cum"] - 8, daily["run2_cum"] - 2, daily["run2_cum"] + 4
    tables["shuffles"]["run2"] = [-9.0, -2.0, 1.0, 6.0]
    tables["run2"] = tables["markets"].assign(profit=[1.0, 2.0])
    payload = sitedata.trading_payload(tables, profit=12.2, bankroll=100_000.0)
    json.dumps(payload, allow_nan=False)
    second = payload["run2"]
    assert second["cum"] == [0, 3, 2, 2, 3]
    assert second["bankroll"][0] == 100_000 and payload["bankroll_path"][1] == 100_010
    assert second["band"]["lo"][0] == -8 and second["band"]["hi"][-1] == 7
    assert sum(second["shuffles"]["count"]) == 4
    assert [m["profit"] for m in second["markets"]] == [1.0, 2.0]


def test_trading_payload_has_no_second_run_before_one_is_stored():
    assert "run2" not in sitedata.trading_payload(trading_tables(), profit=12.2, bankroll=100_000.0)


def test_explore_payload_lists_each_market_with_both_models_against_the_day_ahead_price():
    versus = pd.DataFrame({"market": ["pjm", "nyiso"], "window": ["seven", "main"], "n_hours": [100, 80],
                           "mae_headline": [10.5, 7.9], "mae_explore": [10.4, 8.0], "change": [-0.0095, 0.0127],
                           "dm_p": [0.2, 0.6], "better": [False, False], "worse": [False, False], "mae_da": [10.0, 8.0],
                           "change_vs_da": [0.04, 0.0], "headline_change_vs_da": [0.05, -0.0125]})
    rows = sitedata.explore_payload(versus, order=["nyiso", "pjm"], names={"nyiso": "NYISO", "pjm": "PJM"})
    json.dumps(rows, allow_nan=False)
    assert [r["market"] for r in rows] == ["nyiso", "pjm"]
    assert rows[1]["name"] == "PJM" and rows[1]["window"] == "seven" and rows[1]["change_vs_da"] == 0.04
    assert rows[0]["headline_change_vs_da"] == pytest.approx(-0.0125) and rows[0]["better"] is False


def test_the_four_market_file_holds_only_the_markets_in_that_window(tmp_path, monkeypatch):
    from ppf import compare, extend, store
    from ppf.results import Results
    from test_compare import planted_markets
    derived = tmp_path / "derived"
    monkeypatch.setattr(config, "DERIVED", derived)
    panel = planted_markets()
    res = Results(derived / "results.json")
    compare.comparison(res, panel, extend.MARKETS, "main.q6", "t_main", log=lambda *_: None)
    res.add("main.window.start", "2021-01-01", "January 1, 2021", "s")
    res.add("main.window.end", "2021-02-28", "February 28, 2021", "s")
    store.write_table("t_main_coverage", pd.DataFrame([{"market": "spp", "price": "da", "missing_share": 0.01}]))
    sitedata.markets_main(tmp_path / "out", res=res)
    data = json.loads((tmp_path / "out" / "markets" / "main.json").read_text(encoding="utf-8"))
    assert [m["key"] for m in data["markets"]] == extend.MARKETS
    assert {row["market"] for row in data["market"]} == set(extend.MARKETS)
    assert {loc["m"] for loc in data["locations"]} == set(extend.MARKETS)
    assert data["window"] == {"start": "2021-01-01", "end": "2021-02-28"} and "shapes" not in data
    assert {row["market"] for row in data["tests"]} == set(extend.MARKETS)
