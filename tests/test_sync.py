"""Downloading source files and turning them into store partitions, without touching the network."""
import json
from pathlib import Path

import pandas as pd
import pytest

from ppf import store
from ppf.ingest import eia, ercot, http, sync

FIX = Path(__file__).parent / "fixtures"


class FakeFetch:
    def __init__(self, payloads):
        self.payloads = dict(payloads)
        self.calls = []

    def __call__(self, url):
        self.calls.append(url)
        return self.payloads[url]


def frame(n: int) -> pd.DataFrame:
    return pd.DataFrame({"ts_utc": pd.date_range("2022-01-01", periods=n, freq="h", tz="UTC"), "v": 1.0})


def source(url="u", raw="x/a.csv", parts=None):
    parts = parts or {("thing", 2022, 1): 3}
    return sync.Source(url=url, raw=raw, market="x",
                       parse=lambda content: {key: frame(n) for key, n in parts.items()})


def test_a_source_becomes_partitions_in_the_store(tmp_path):
    cache = http.Cache(tmp_path / "raw", fetch=FakeFetch({"u": b"abc"}))
    built = sync.run(cache, [source()], lake=tmp_path / "lake", log=lambda m: None)
    assert built == 1
    assert len(store.read("x", "thing", lake=tmp_path / "lake")) == 3


def test_second_run_downloads_nothing_and_rebuilds_nothing(tmp_path):
    fetch = FakeFetch({"u": b"abc"})
    cache = http.Cache(tmp_path / "raw", fetch=fetch)
    sync.run(cache, [source()], lake=tmp_path / "lake", log=lambda m: None)
    parsed = []
    again = sync.Source(url="u", raw="x/a.csv", market="x", parse=lambda c: parsed.append(1) or {})
    assert sync.run(cache, [again], lake=tmp_path / "lake", log=lambda m: None) == 0
    assert fetch.calls == ["u"] and parsed == []


def test_changed_source_file_is_parsed_again(tmp_path):
    fetch = FakeFetch({"u": b"abc"})
    cache = http.Cache(tmp_path / "raw", fetch=fetch)
    sync.run(cache, [source()], lake=tmp_path / "lake", log=lambda m: None)
    fetch.payloads["u"] = b"changed"
    cache.get("u", "x/a.csv", refresh=True)
    bigger = source(parts={("thing", 2022, 1): 5})
    assert sync.run(cache, [bigger], lake=tmp_path / "lake", log=lambda m: None) == 1
    assert len(store.read("x", "thing", lake=tmp_path / "lake")) == 5


def test_missing_partition_file_is_rebuilt(tmp_path):
    cache = http.Cache(tmp_path / "raw", fetch=FakeFetch({"u": b"abc"}))
    sync.run(cache, [source()], lake=tmp_path / "lake", log=lambda m: None)
    store.partition_path("x", "thing", 2022, 1, tmp_path / "lake").unlink()
    assert sync.run(cache, [source()], lake=tmp_path / "lake", log=lambda m: None) == 1


def test_address_can_be_looked_up_only_when_a_download_is_needed(tmp_path):
    asked = []

    def lookup():
        asked.append(1)
        return "u"

    cache = http.Cache(tmp_path / "raw", fetch=FakeFetch({"u": b"abc"}))
    sync.run(cache, [source(url=lookup)], lake=tmp_path / "lake", log=lambda m: None)
    sync.run(cache, [source(url=lookup)], lake=tmp_path / "lake", log=lambda m: None)
    assert asked == [1]


def test_manifest_keeps_the_entries_other_markets_wrote(tmp_path):
    lake = tmp_path / "lake"
    lake.mkdir()
    (lake / "manifest.json").write_text(json.dumps({"nyiso/da/year=2021/month=01/part.parquet": {"rows": 1}}))
    cache = http.Cache(tmp_path / "raw", fetch=FakeFetch({"u": b"abc"}))
    sync.run(cache, [source()], lake=lake, log=lambda m: None)
    manifest = json.loads((lake / "manifest.json").read_text())
    assert "nyiso/da/year=2021/month=01/part.parquet" in manifest
    assert manifest["x/thing/year=2022/month=01/part.parquet"]["rows"] == 3


def test_cache_can_fetch_one_file_with_a_different_fetcher(tmp_path):
    usual, other = FakeFetch({}), FakeFetch({"u": b"abc"})
    cache = http.Cache(tmp_path, fetch=usual)
    assert cache.get("u", "f.bin", fetch=other) == b"abc"
    assert usual.calls == [] and other.calls == ["u"]


def test_fetch_sends_the_project_name_unless_told_not_to(monkeypatch):
    seen = []

    class Reply:
        status_code = 200
        content = b"ok"

    def fake_get(url, timeout, headers):
        seen.append(headers)
        return Reply()

    monkeypatch.setattr(http.requests, "get", fake_get)
    http.fetch_url("http://x")
    http.fetch_url("http://x", user_agent=None)
    assert seen[0] == {"User-Agent": http.USER_AGENT}
    assert seen[1] == {}


# ---------------------------------------------------------------------------------------------
# The source lists for each market
# ---------------------------------------------------------------------------------------------

def test_eia_sources_cover_every_market_and_stop_where_eia_stopped():
    sources = eia.sources(2020, 2025)
    names = {s.raw.split("/")[-1] for s in sources}
    assert "pjm_lmp_da_hr_hubs_2021.csv" in names
    assert "spp_lmp_rt_5min_hubs_2025Q2.csv" in names
    assert "spp_lmp_rt_5min_hubs_2025Q3.csv" not in names
    assert "spp_lmp_rt_5min_hubs_2020Q4.csv" in names and "spp_lmp_rt_5min_hubs_2020Q3.csv" not in names
    assert "pjm_lmp_rt_5min_zones_2022Q4.csv" in names and "pjm_lmp_rt_5min_zones_2022Q3.csv" not in names
    assert {s.market for s in sources} == {"pjm", "miso", "spp", "caiso", "isone", "nyiso", "ercot"}
    assert all(s.raw.startswith("eia/") for s in sources)
    assert len(names) == len(sources)


def test_eia_source_parses_into_one_partition_per_file():
    src = next(s for s in eia.sources(2022, 2022) if s.raw.endswith("spp_lmp_da_hr_hubs_2022.csv"))
    parts = src.parse((FIX / "eia" / "spp_lmp_da_hr_hubs_2022.csv").read_bytes())
    assert list(parts) == [("eia_da_hr_hubs", 2022, 1)]
    quarterly = next(s for s in eia.sources(2022, 2022) if s.raw.endswith("spp_lmp_rt_5min_hubs_2022Q4.csv"))
    parts = quarterly.parse((FIX / "eia" / "spp_lmp_rt_5min_hubs_2022Q4.csv").read_bytes())
    assert list(parts) == [("eia_rt_5min_hubs", 2022, 10)]


def test_eia_load_source_uses_the_load_parser():
    src = next(s for s in eia.sources(2022, 2022) if s.raw.endswith("pjm_load_act_hr_2022.csv"))
    parts = src.parse((FIX / "eia" / "pjm_load_act_hr_2022.csv").read_bytes())
    (key, frame_), = parts.items()
    assert key == ("eia_load_act_hr", 2022, 1)
    assert "load_mw" in frame_.columns


def test_ercot_sources_read_only_december_of_the_warm_up_year():
    listing = {"da": {2020: "1", 2021: "2"}, "rt15": {2020: "3", 2021: "4"}}
    sources = ercot.sources(2020, 2021, warmup_year=2020, listing=lambda kind: listing[kind])
    assert [s.raw for s in sources] == ["ercot/da/2020.zip", "ercot/da/2021.zip",
                                        "ercot/rt15/2020.zip", "ercot/rt15/2021.zip"]
    assert sources[1].url() == ercot.download_url("2")
    full = sources[1].parse((FIX / "ercot" / "DAMLZHBSPP_2021.zip").read_bytes())
    assert sorted(full) == [("da", 2021, 3), ("da", 2021, 11)]
    warm = sources[0].parse((FIX / "ercot" / "DAMLZHBSPP_2021.zip").read_bytes())
    assert warm == {}  # the sample file has no December sheet
