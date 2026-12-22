"""Download cache, checksums and the Parquet store."""
import hashlib
import json

import pandas as pd
import pytest

from ppf import store
from ppf.ingest import http, weather


class FakeFetch:
    def __init__(self, payloads):
        self.payloads = dict(payloads)
        self.calls = []

    def __call__(self, url):
        self.calls.append(url)
        return self.payloads[url]


def test_cached_file_is_not_downloaded_again(tmp_path):
    fetch = FakeFetch({"http://x/a.zip": b"abc"})
    cache = http.Cache(tmp_path, fetch=fetch)
    first = cache.get("http://x/a.zip", "nyiso/da/202101.zip")
    second = cache.get("http://x/a.zip", "nyiso/da/202101.zip")
    assert first == second == b"abc"
    assert fetch.calls == ["http://x/a.zip"]


def test_cache_survives_a_new_process(tmp_path):
    http.Cache(tmp_path, fetch=FakeFetch({"u": b"abc"})).get("u", "f.bin")
    fetch = FakeFetch({})
    assert http.Cache(tmp_path, fetch=fetch).get("u", "f.bin") == b"abc"
    assert fetch.calls == []


def test_manifest_records_size_and_sha256(tmp_path):
    cache = http.Cache(tmp_path, fetch=FakeFetch({"u": b"hello"}))
    cache.get("u", "f.bin")
    entry = json.loads((tmp_path / "manifest.json").read_text())["files"]["f.bin"]
    assert entry["bytes"] == 5
    assert entry["sha256"] == hashlib.sha256(b"hello").hexdigest()
    assert entry["url"] == "u"


def test_refresh_that_finds_changed_content_logs_a_revision(tmp_path):
    fetch = FakeFetch({"u": b"old"})
    cache = http.Cache(tmp_path, fetch=fetch)
    cache.get("u", "f.bin")
    fetch.payloads["u"] = b"new"
    assert cache.get("u", "f.bin", refresh=True) == b"new"
    revisions = json.loads((tmp_path / "manifest.json").read_text())["revisions"]
    assert len(revisions) == 1
    assert revisions[0]["path"] == "f.bin"
    assert revisions[0]["old_sha256"] == hashlib.sha256(b"old").hexdigest()
    assert revisions[0]["new_sha256"] == hashlib.sha256(b"new").hexdigest()


def test_refresh_with_identical_content_logs_nothing(tmp_path):
    cache = http.Cache(tmp_path, fetch=FakeFetch({"u": b"same"}))
    cache.get("u", "f.bin")
    cache.get("u", "f.bin", refresh=True)
    assert json.loads((tmp_path / "manifest.json").read_text())["revisions"] == []


def _frame():
    return pd.DataFrame({
        "ts_utc": pd.to_datetime(["2021-01-01 05:00", "2021-01-01 06:00"], utc=True),
        "zone": ["WEST", "WEST"],
        "lbmp": [20.5, 21.25],
    })


def test_partition_path_is_hive_style(tmp_path):
    p = store.partition_path("nyiso", "da", 2021, 3, lake=tmp_path)
    assert p.as_posix().endswith("nyiso/da/year=2021/month=03/part.parquet")


def test_written_partition_reads_back_identically_through_duckdb(tmp_path):
    store.write_partition("nyiso", "da", 2021, 1, _frame(), lake=tmp_path)
    back = store.read("nyiso", "da", lake=tmp_path)
    assert list(back["lbmp"]) == [20.5, 21.25]
    assert str(back["ts_utc"].dtype).startswith("datetime64") and "UTC" in str(back["ts_utc"].dtype)
    assert back["ts_utc"].iloc[0] == pd.Timestamp("2021-01-01 05:00", tz="UTC")


def test_same_rows_always_produce_the_same_parquet_bytes(tmp_path):
    a = store.write_partition("nyiso", "da", 2021, 1, _frame(), lake=tmp_path / "a")
    b = store.write_partition("nyiso", "da", 2021, 1, _frame(), lake=tmp_path / "b")
    assert a.read_bytes() == b.read_bytes()


def test_read_can_filter_and_select_with_sql(tmp_path):
    store.write_partition("nyiso", "da", 2021, 1, _frame(), lake=tmp_path)
    store.write_partition("nyiso", "da", 2021, 2, _frame().assign(lbmp=[99.0, 98.0]), lake=tmp_path)
    back = store.read("nyiso", "da", columns="zone, lbmp", where="lbmp > 50", lake=tmp_path)
    assert list(back.columns) == ["zone", "lbmp"]
    assert sorted(back["lbmp"]) == [98.0, 99.0]


def test_weather_payload_becomes_hourly_utc_rows_in_fahrenheit():
    payload = {
        "hourly_units": {"time": "iso8601", "temperature_2m": "°F"},
        "hourly": {"time": ["2022-12-23T00:00", "2022-12-23T01:00"], "temperature_2m": [50.1, None]},
    }
    df = weather.parse(payload, "N.Y.C.")
    assert list(df.columns) == ["ts_utc", "zone", "temp_f"]
    assert df["ts_utc"].iloc[0] == pd.Timestamp("2022-12-23 00:00", tz="UTC")
    assert df["temp_f"].iloc[0] == 50.1
    assert pd.isna(df["temp_f"].iloc[1])


def test_weather_parser_refuses_celsius():
    payload = {"hourly_units": {"temperature_2m": "°C"}, "hourly": {"time": [], "temperature_2m": []}}
    with pytest.raises(ValueError):
        weather.parse(payload, "N.Y.C.")


def test_weather_request_asks_for_utc_and_fahrenheit():
    url = weather.request_url(40.71, -74.01, "2021-01-01", "2021-12-31")
    assert "timezone=UTC" in url and "temperature_unit=fahrenheit" in url
    assert "latitude=40.71" in url and "longitude=-74.01" in url


def test_two_writers_on_one_folder_keep_both_entries(tmp_path):
    """Two downloads running at once (two processes in practice) share one manifest."""
    import threading

    first = http.Cache(tmp_path, fetch=lambda url: b"a")
    second = http.Cache(tmp_path, fetch=lambda url: b"b")
    other = threading.Thread(target=lambda: second.get("http://x/b", "b.csv"))
    plain_load = first._load

    def slow_load():
        manifest = plain_load()
        if not other.is_alive() and not (tmp_path / "b.csv").exists():
            other.start()          # the second writer arrives while the first is mid-update
            other.join(timeout=0.5)
        return manifest

    first._load = slow_load
    first.get("http://x/a", "a.csv")
    other.join(timeout=10)
    files = json.loads((tmp_path / "manifest.json").read_text())["files"]
    assert set(files) == {"a.csv", "b.csv"}


def test_a_lock_left_behind_by_a_dead_run_is_cleared(tmp_path):
    import os
    import time

    lock = tmp_path / "manifest.lock"
    lock.write_text("")
    old = time.time() - 3600
    os.utime(lock, (old, old))
    http.Cache(tmp_path, fetch=lambda url: b"a").get("http://x/a", "a.csv")
    assert not lock.exists()
    assert "a.csv" in json.loads((tmp_path / "manifest.json").read_text())["files"]


def test_manifest_is_replaced_whole_and_leaves_no_scratch_file(tmp_path):
    cache = http.Cache(tmp_path, fetch=lambda url: b"a")
    cache.get("http://x/a", "a.csv")
    cache.get("http://x/b", "b.csv")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.csv", "b.csv", "manifest.json"]


def test_a_weather_year_can_stop_before_december():
    from datetime import date
    assert weather.year_span(2021, 2020, 12) == ("2021-01-01", "2021-12-31")
    assert weather.year_span(2020, 2020, 12) == ("2020-12-01", "2020-12-31")
    assert weather.year_span(2026, 2026, 1, last=date(2026, 11, 30)) == ("2026-01-01", "2026-11-30")
