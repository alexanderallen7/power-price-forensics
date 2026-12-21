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
