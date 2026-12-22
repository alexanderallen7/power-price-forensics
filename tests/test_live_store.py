"""The live store: what is written is what is read, and which days a run asks the operators for."""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from ppf import live
from ppf.ingest import daily

TODAY = date(2026, 12, 21)


def day_prices(market: str, day: date, da: float | None = 30.0, rt: float | None = 31.0, drop: int = 0) -> pd.DataFrame:
    """A full operating day of made-up prices at every location of a market."""
    start = daily.day_start(market, day)
    stamps = pd.date_range(start, periods=daily.expected_hours(market, day), freq="h")
    parts = []
    for i, zone in enumerate(daily.LOCATIONS[market]):
        frame = pd.DataFrame({"zone": zone, "ts_utc": stamps})
        frame["da"] = np.nan if da is None else da + i + np.arange(len(stamps)) / 7.0
        frame["rt"] = np.nan if rt is None else rt + i + np.arange(len(stamps)) / 3.0
        parts.append(frame)
    out = pd.concat(parts, ignore_index=True)
    return out.iloc[drop:].reset_index(drop=True)


def fill(root, market: str, first: date, last: date, **kwargs) -> None:
    day = first
    while day <= last:
        live.write_day("prices", market, day, day_prices(market, day, **kwargs), root)
        day += timedelta(days=1)


def test_a_day_written_is_read_back_to_the_last_digit(tmp_path):
    frame = day_prices("ercot", date(2026, 12, 20))
    frame.loc[3, "rt"] = 25.741666666666667            # the mean of four 15-minute prices
    live.write_day("prices", "ercot", date(2026, 12, 20), frame, tmp_path)
    back = live.read("prices", "ercot", tmp_path)
    hit = back[(back["zone"] == frame.loc[3, "zone"]) & (back["ts_utc"] == frame.loc[3, "ts_utc"])]
    assert hit["rt"].iloc[0] == 25.741666666666667
    assert str(back["ts_utc"].dtype) == "datetime64[ns, UTC]"
    pd.testing.assert_frame_equal(back, frame.sort_values(["zone", "ts_utc"]).reset_index(drop=True), check_like=True)


def test_day_files_sit_in_a_folder_per_market_and_year(tmp_path):
    path = live.write_day("prices", "ercot", date(2026, 12, 20), day_prices("ercot", date(2026, 12, 20)), tmp_path)
    assert path.relative_to(tmp_path).as_posix() == "prices/ercot/2026/2026-12-20.csv"


def test_a_later_day_file_replaces_the_same_hours(tmp_path):
    day = date(2026, 12, 20)
    live.write_day("prices", "ercot", day, day_prices("ercot", day, rt=10.0), tmp_path)
    live.write_day("prices", "ercot", day, day_prices("ercot", day, rt=50.0), tmp_path)
    back = live.read("prices", "ercot", tmp_path)
    assert len(back) == 24 * len(daily.LOCATIONS["ercot"])
    assert back["rt"].min() >= 50.0


def test_folding_days_into_the_history_file_changes_nothing_that_is_read(tmp_path):
    fill(tmp_path, "spp", date(2026, 12, 1), date(2026, 12, 20))
    before = live.read("prices", "spp", tmp_path)
    live.compact("prices", "spp", date(2026, 12, 10), tmp_path)
    left = sorted(p.name for p in (tmp_path / "prices" / "spp").rglob("*.csv"))
    assert left[0] == "2026-12-11.csv" and len(left) == 10
    assert (tmp_path / "history" / "spp_prices.parquet").exists()
    pd.testing.assert_frame_equal(live.read("prices", "spp", tmp_path), before)


def test_a_day_file_wins_over_the_history_file(tmp_path):
    day = date(2026, 12, 5)
    fill(tmp_path, "spp", day, day)
    live.compact("prices", "spp", day, tmp_path)
    live.write_day("prices", "spp", day, day_prices("spp", day, rt=77.0), tmp_path)
    assert live.read("prices", "spp", tmp_path)["rt"].min() >= 77.0


def test_reading_a_market_with_nothing_stored_gives_an_empty_table(tmp_path):
    back = live.read("prices", "caiso", tmp_path)
    assert back.empty and list(back.columns) == ["zone", "ts_utc", "da", "rt"]


# ---------------------------------------------------------------------------------------------
# Which days a run asks for
# ---------------------------------------------------------------------------------------------

def test_an_up_to_date_store_asks_only_for_what_is_new(tmp_path):
    fill(tmp_path, "ercot", TODAY - timedelta(days=20), TODAY - timedelta(days=2))
    fill(tmp_path, "ercot", TODAY - timedelta(days=1), TODAY - timedelta(days=1), rt=None)     # day-ahead only
    da, rt = live.wanted_days("ercot", live.read("prices", "ercot", tmp_path), TODAY)
    assert da == [TODAY]
    assert rt == [TODAY - timedelta(days=1)]


def test_a_missed_week_is_asked_for_in_full(tmp_path):
    fill(tmp_path, "ercot", TODAY - timedelta(days=40), TODAY - timedelta(days=8))
    da, rt = live.wanted_days("ercot", live.read("prices", "ercot", tmp_path), TODAY)
    assert rt == [TODAY - timedelta(days=n) for n in range(7, 0, -1)]
    assert da == [TODAY - timedelta(days=n) for n in range(7, -1, -1)]


def test_a_gap_longer_than_the_look_back_is_still_made_up(tmp_path):
    fill(tmp_path, "ercot", TODAY - timedelta(days=60), TODAY - timedelta(days=31))
    _, rt = live.wanted_days("ercot", live.read("prices", "ercot", tmp_path), TODAY)
    assert rt[0] == TODAY - timedelta(days=30) and len(rt) == 30


def test_a_day_with_a_hole_is_asked_for_again(tmp_path):
    fill(tmp_path, "spp", TODAY - timedelta(days=30), TODAY - timedelta(days=1))
    holed = TODAY - timedelta(days=3)
    live.write_day("prices", "spp", holed, day_prices("spp", holed, drop=2), tmp_path)
    da, rt = live.wanted_days("spp", live.read("prices", "spp", tmp_path), TODAY)
    assert rt == [holed]
    assert da == [holed, TODAY]


def test_a_start_day_can_be_forced(tmp_path):
    da, rt = live.wanted_days("caiso", live.read("prices", "caiso", tmp_path), TODAY, since=date(2026, 12, 15))
    assert rt[0] == date(2026, 12, 15) and rt[-1] == TODAY - timedelta(days=1)
    assert da[-1] == TODAY


def test_today_is_the_date_on_the_market_clock():
    late_evening_pacific = pd.Timestamp("2026-12-21 05:30", tz="UTC")       # 9:30 p.m. on the 20th in California
    assert live.today("caiso", late_evening_pacific) == date(2026, 12, 20)
    assert live.today("nyiso", late_evening_pacific) == date(2026, 12, 21)


# ---------------------------------------------------------------------------------------------
# One run of the update, with the network replaced
# ---------------------------------------------------------------------------------------------

class Fake:
    """Stands in for the operators. `posted` maps (market, kind, day) to a version name."""

    def __init__(self, posted: dict, broken: tuple[str, ...] = ()):
        self.posted, self.broken, self.asked = posted, broken, []

    def __call__(self, market, kind, days, files, settled_before):
        if market in self.broken:
            raise RuntimeError("503 for https://example.invalid/")
        for day in days:
            self.asked.append((market, kind, day))
            version = self.posted.get((market, kind, day))
            if version is None:
                continue
            base = 30.0
            frame = day_prices(market, day, da=base, rt=base)
            col = "da" if kind == "da" else "rt"
            yield day, frame[["zone", "ts_utc", col]].rename(columns={col: "price"}), version


def run(root, fake, now="2026-12-21 15:30", markets=("ercot",)):
    logs = []
    live.update(root, files=None, now=pd.Timestamp(now, tz="UTC"), markets=list(markets), fetch=fake, log=logs.append)
    return logs


def test_a_run_stores_what_was_posted_and_notes_the_version(tmp_path):
    y = TODAY - timedelta(days=1)
    fill(tmp_path, "ercot", TODAY - timedelta(days=5), TODAY - timedelta(days=2))
    fill(tmp_path, "ercot", y, y, rt=None)
    run(tmp_path, Fake({("ercot", "rt", y): "first", ("ercot", "da", TODAY): "first"}))
    back = live.read("prices", "ercot", tmp_path)
    yesterday = back[(back["ts_utc"] >= daily.day_start("ercot", y)) & (back["ts_utc"] < daily.day_start("ercot", TODAY))]
    assert len(yesterday) == 24 * len(daily.LOCATIONS["ercot"])
    assert yesterday["rt"].notna().all() and yesterday["rt"].min() >= 30.0
    assert yesterday["da"].notna().all()                    # the day-ahead prices already stored are kept
    assert live.read_status(tmp_path)["ercot"]["days"][y.isoformat()]["rt"] == "first"


def test_a_day_that_is_not_posted_leaves_the_store_as_it_was(tmp_path):
    fill(tmp_path, "ercot", TODAY - timedelta(days=5), TODAY - timedelta(days=2))
    before = live.read("prices", "ercot", tmp_path)
    run(tmp_path, Fake({}))
    pd.testing.assert_frame_equal(live.read("prices", "ercot", tmp_path), before)


def test_one_operator_failing_does_not_stop_the_others(tmp_path):
    y = TODAY - timedelta(days=1)
    for market in ("ercot", "spp"):
        fill(tmp_path, market, TODAY - timedelta(days=5), TODAY - timedelta(days=2))
    logs = run(tmp_path, Fake({("spp", "rt", y): "first", ("spp", "da", y): "first"}, broken=("ercot",)), markets=("ercot", "spp"))
    status = live.read_status(tmp_path)
    assert "503" in status["ercot"]["error"]
    assert status["spp"]["error"] is None
    assert live.read("prices", "spp", tmp_path)["ts_utc"].max() >= daily.day_start("spp", y)
    assert any("ercot" in line and "503" in line for line in logs)


def test_every_operator_failing_is_an_error(tmp_path):
    fill(tmp_path, "ercot", TODAY - timedelta(days=5), TODAY - timedelta(days=2))
    with pytest.raises(live.UpdateFailed):
        run(tmp_path, Fake({}, broken=("ercot",)))


def test_notes_another_run_wrote_meanwhile_are_kept(tmp_path):
    y = TODAY - timedelta(days=1)
    fill(tmp_path, "ercot", TODAY - timedelta(days=5), TODAY - timedelta(days=2))
    inner = Fake({("ercot", "rt", y): "first", ("ercot", "da", TODAY): "first"})

    def fetch(market, kind, days, files, settled_before):
        # a second run finishes ISO-NE while this one is still downloading MISO
        live.write_status({**live.read_status(tmp_path), "spp": {"days": {y.isoformat(): {"rt": "intervals"}}}}, tmp_path)
        yield from inner(market, kind, days, files, settled_before)

    live.update(tmp_path, files=None, now=pd.Timestamp("2026-12-21 15:30", tz="UTC"), markets=["ercot"], fetch=fetch,
                log=lambda _: None)
    status = live.read_status(tmp_path)
    assert status["ercot"]["days"][y.isoformat()]["rt"] == "first"
    assert status["spp"]["days"][y.isoformat()]["rt"] == "intervals"


def test_each_markets_notes_are_saved_with_its_days_even_if_the_run_dies_later(tmp_path):
    y = TODAY - timedelta(days=1)
    for market in ("ercot", "spp"):
        fill(tmp_path, market, TODAY - timedelta(days=5), TODAY - timedelta(days=2))
    fake = Fake({("ercot", "rt", y): "first", ("ercot", "da", TODAY): "first", ("spp", "rt", y): "first"})

    def log(message):
        if "spp" in message:
            raise RuntimeError("the run died here")

    with pytest.raises(RuntimeError):
        live.update(tmp_path, files=None, now=pd.Timestamp("2026-12-21 15:30", tz="UTC"), markets=["ercot", "spp"],
                    fetch=fake, log=log)
    assert live.read_status(tmp_path)["ercot"]["days"][y.isoformat()]["rt"] == "first"


def test_the_status_file_is_short_one_line_per_day_and_two_weeks_deep(tmp_path):
    first = TODAY - timedelta(days=30)
    posted = {("ercot", "rt", first + timedelta(days=n)): "intervals" for n in range(30)}
    live.update(tmp_path, files=None, now=pd.Timestamp("2026-12-21 15:30", tz="UTC"), markets=["ercot"], fetch=Fake(posted),
                log=lambda _: None, since=first)
    status = live.read_status(tmp_path)
    assert min(status["ercot"]["days"]) == (TODAY - timedelta(days=live.STATUS_DAYS)).isoformat()
    text = live.status_path(tmp_path).read_text(encoding="utf-8")
    assert f'"{(TODAY - timedelta(days=1)).isoformat()}": {{"rt": "intervals"}}' in text
    assert len(text.splitlines()) <= live.STATUS_DAYS + 10
    assert live.STATUS_DAYS == 14


# --------------------------------------------------------------------------------------------- housekeeping

def test_a_market_that_no_longer_updates_is_taken_out_whole(tmp_path):
    for market in ("ercot", "gone"):
        (tmp_path / "prices" / market / "2026").mkdir(parents=True)
        (tmp_path / "prices" / market / "2026" / "2026-12-01.csv").write_text("zone,ts_utc,da,rt\n")
        (tmp_path / "history").mkdir(exist_ok=True)
        (tmp_path / "history" / f"{market}_prices.parquet").write_bytes(b"x")
        (tmp_path / "history" / f"{market}_forecasts.parquet").write_bytes(b"x")
    live.write_status({"ercot": {"days": {}}, "gone": {"days": {}}}, tmp_path)
    assert live.stored_markets(tmp_path) == {"ercot", "gone"}
    live.remove_market("gone", tmp_path)
    assert live.stored_markets(tmp_path) == {"ercot"}
    assert not (tmp_path / "prices" / "gone").exists()
    assert not list((tmp_path / "history").glob("gone_*"))
    assert set(live.read_status(tmp_path)) == {"ercot"}
    assert (tmp_path / "history" / "ercot_prices.parquet").exists()


def test_one_table_of_a_market_can_be_emptied_and_everything_else_is_kept(tmp_path):
    fill(tmp_path, "spp", date(2026, 11, 26), date(2026, 12, 3))
    fill(tmp_path, "ercot", date(2026, 12, 1), date(2026, 12, 3))
    live.compact("prices", "spp", date(2026, 11, 29), tmp_path)             # some days in the history file, some as day files
    stored = live.read("prices", "spp", tmp_path).rename(columns={"da": "prem_mean"})[["zone", "ts_utc", "prem_mean"]]
    for day, rows in stored.groupby(live.local_days("spp", stored["ts_utc"])):
        live.write_day("forecasts", "spp", day.date(), rows, tmp_path)
    live.compact("forecasts", "spp", date(2026, 11, 29), tmp_path)
    assert len(live.read("forecasts", "spp", tmp_path))
    live.clear("forecasts", "spp", tmp_path)
    assert live.read("forecasts", "spp", tmp_path).empty
    assert live.day_files("forecasts", "spp", tmp_path) == []
    assert not live.history_path("forecasts", "spp", tmp_path).exists()
    assert len(live.read("prices", "spp", tmp_path)) == len(stored)
    assert len(live.read("prices", "ercot", tmp_path))
