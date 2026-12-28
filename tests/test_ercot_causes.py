"""ERCOT's short-lived reports: what is listed, what is saved, and what one finished day is cut down to."""
import io
import json
import zipfile
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ppf.ingest import daily, ercot_causes as ec, ercot_reports as er

FIX = Path(__file__).parent / "fixtures" / "ercot"
text = lambda name: (FIX / f"reports_{name}.csv").read_text(encoding="utf-8")
frame = lambda name: ec.frame(text(name))
utc = lambda s: pd.Timestamp(s, tz="UTC")
RUN = utc("2026-12-27 00:00:19")                # 6 p.m. Central on December 26


# --- one posting of each report -------------------------------------------------------------

def test_a_runs_price_is_read_at_the_hubs_and_load_zones_only():
    rows = ec.parse_prices(frame("lmp"))
    assert set(rows["zone"]) == set(daily.LOCATIONS["ercot"]) and len(rows) == 13
    assert (rows["run_utc"] == RUN).all()
    assert rows.set_index("zone").loc["LZ_SOUTH", "price"] == 16.08


def test_the_adder_report_carries_the_shared_price_of_the_same_run():
    row = ec.parse_adders(frame("adders")).iloc[0]
    assert row["run_utc"] == RUN and row["energy"] == 12.4318 and row["adder"] == 0.0
    assert row["energy"] == pytest.approx(float(frame("lambda")["CappedSystemLambda"].iloc[0]), abs=1e-4)


def test_the_reserve_price_is_the_highest_of_the_five_products():
    row = ec.parse_reserves(frame("reserves")).iloc[0]
    assert row["run_utc"] == RUN and row["reserve"] == 0.6


def test_only_lines_with_a_cost_are_kept():
    rows = ec.parse_lines(frame("limits"))
    assert len(frame("limits")) == 20 and len(rows) == 4
    one = rows[(rows["name"] == "LCSES_MR1L")].sort_values("run_utc").iloc[-1]
    assert one["run_utc"] == utc("2026-12-26 23:05:20") and one["cost"] == 113.89265
    assert (one["contingency"], one["from_station"], one["to_station"], one["to_kv"]) == ("SFBRTHS5", "LCSES", "LCSES", 138)
    assert rows.loc[rows["name"] == "WESTEX", "from_station"].eq("").all()      # a limit on several lines has no two ends


def test_the_repeated_hour_of_the_fall_clock_change_lands_on_its_own_hour():
    raw = frame("adders")
    both = pd.concat([raw.assign(SCEDTimestamp="11/01/2026 01:30:10", RepeatedHourFlag=f) for f in ("N", "Y")])
    assert list(ec.parse_adders(both)["run_utc"]) == [utc("2026-11-01 06:30:10"), utc("2026-11-01 07:30:10")]


def test_the_demand_forecast_is_the_model_in_use():
    rows = ec.parse_load_forecast(frame("load_forecast")).set_index("ts_utc")
    assert len(rows) == 3
    assert rows.loc[utc("2026-12-26 23:00"), "load_forecast"] == 50032.3003         # hour ending 18:00, model X
    assert ec.parse_load(frame("load")).set_index("ts_utc").loc[utc("2026-12-26 23:00"), "load"] == 50375.46


def test_wind_and_solar_give_what_ran_what_could_have_and_what_was_forecast():
    at = utc("2026-12-26 18:00")                # hour ending 13
    after, before = (ec.parse_renewables(frame(f"wind_{w}"), "wind").set_index("ts_utc") for w in ("after", "before"))
    assert after.loc[at, ["wind", "wind_could"]].tolist() == [21520.86, 27843.61]
    assert np.isnan(before.loc[at, "wind"]) and before.loc[at, "wind_forecast"] == 26629.2
    sun = ec.parse_renewables(frame("solar_after"), "solar").set_index("ts_utc")
    assert sun.loc[at, ["solar", "solar_could", "solar_forecast"]].tolist() == [14433.37, 21401.44, 20629.7]


def test_plants_out_are_added_up_over_the_four_zones():
    rows = ec.parse_outages(frame("outages")).set_index("ts_utc")
    row = rows.loc[utc("2026-12-26 23:00")]     # hour ending 18
    assert row["out"] == 3573 + 3655 + 1208 + 6560
    assert row["out_renewable"] == 1382 + 1505 + 2415 + 160 and row["out_new"] == 688 + 2182 + 1831 + 525


def test_hour_endings_survive_both_clock_changes():
    spring = ec.hour_starts(pd.Series(["03/08/2026"] * 4), pd.Series([1, 2, 3, 4]), None)
    assert spring[0] == utc("2026-03-08 06:00") and pd.isna(spring[2]) and spring[3] == utc("2026-03-08 08:00")
    fall = ec.hour_starts(pd.Series(["11/01/2026"] * 3), pd.Series(["01:00", "02:00", "02:00"]), pd.Series(["N", "N", "Y"]))
    assert list(fall) == [utc("2026-11-01 05:00"), utc("2026-11-01 06:00"), utc("2026-11-01 07:00")]


# --- which postings make up a day -----------------------------------------------------------

def posting(report: str, when: str, name: str | None = None) -> er.Document:
    day, clock = when.split()
    stem = f"cdr.000.0000.{day}.{clock.replace(':', '')}000.{name or report.upper()}_csv"
    return er.Document("1", f"{stem}.csv", day, pd.Timestamp(f"{day} {clock}"))


def test_the_list_gives_each_csv_with_the_moment_it_was_posted():
    item = lambda name, friendly: {"Document": {"DocID": 7, "ConstructedName": name, "FriendlyName": friendly}}
    payload = {"ListDocsByRptTypeRes": {"DocumentList": [
        item("cdr.00013221.0000000000000000.20261227.121518743.RTSCED_20261227_121516_csv.zip", "RTSCED_csv"),
        item("cdr.00013221.0000000000000000.20261227.121518743.RTSCED_20261227_121516_xml.zip", "RTSCED_xml")]}}
    (doc,) = er.documents(payload)
    assert doc.posted == pd.Timestamp("2026-12-27 12:15:18.743") and doc.day == "20261227" and doc.name.endswith("_csv.csv")


def test_a_day_takes_the_last_forecast_before_ten_the_morning_before_and_nothing_later():
    day = date(2026, 12, 26)
    listed = {r: [] for r in er.REPORTS}
    listed["wind"] = [posting("wind", w) for w in ("20261225 08:55:14", "20261225 09:55:13", "20261225 10:55:13", "20261227 08:55:13", "20261228 00:55:13")]
    listed["load_forecast"] = [posting("load_forecast", w) for w in ("20261225 09:30:00", "20261225 10:30:00")]
    listed["outages"] = [posting("outages", w) for w in ("20261226 09:00:48", "20261226 23:00:49", "20261227 00:00:49")]
    listed["load"] = [posting("load", w) for w in ("20261226 05:50:00", "20261227 05:50:00")]
    got = ec.hourly_postings(day, listed)
    assert got["wind_forecast"].posted == pd.Timestamp("2026-12-25 09:55:13")
    assert got["load_forecast"].posted == pd.Timestamp("2026-12-25 09:30")
    assert got["wind"].posted == pd.Timestamp("2026-12-27 08:55:13")
    assert got["outages"].posted == pd.Timestamp("2026-12-26 23:00:49")
    assert got["load"].posted == pd.Timestamp("2026-12-27 05:50")
    assert got["solar"] is None and got["solar_forecast"] is None


def test_line_limits_are_posted_an_hour_late_so_the_last_file_of_a_day_is_the_next_days_first():
    listed = {"limits": [posting("limits", w) for w in ("20261226 00:05:00", "20261226 01:05:00", "20261226 23:05:00", "20261227 00:05:00", "20261227 01:05:00")]}
    got = ec.run_postings(date(2026, 12, 26), listed["limits"], "limits")
    assert [d.posted.strftime("%d %H:%M") for d in got] == ["26 01:05", "26 23:05", "27 00:05"]


# --- a whole day ----------------------------------------------------------------------------

class Page:
    """The public page with a few postings on it."""

    def __init__(self, runs=("17:55:18", "18:00:19"), skip=()):
        self.texts, self.listed, self.asked = {}, {r: [] for r in er.REPORTS}, []
        self.skip = set(skip)
        for clock in runs:
            stamp = f"12/26/2026 {clock}"
            for report, source in (("lmp", "lmp"), ("adders", "adders"), ("reserves", "reserves")):
                self.put(report, f"20261226 {clock}", text(source).replace("12/26/2026 18:00:19", stamp))
        self.put("limits", "20261226 18:05:00", text("limits"))
        for report, when, source in (("wind", "20261225 09:55:13", "wind_before"), ("wind", "20261227 08:55:13", "wind_after"),
                                     ("solar", "20261225 09:55:13", "solar_before"), ("solar", "20261227 08:55:13", "solar_after"),
                                     ("load_forecast", "20261225 09:30:00", "load_forecast"), ("load", "20261227 05:50:00", "load"),
                                     ("outages", "20261226 23:00:49", "outages")):
            self.put(report, when, text(source))

    def put(self, report, when, content):
        doc = posting(report, when)
        self.listed[report].append(doc)
        self.texts[(report, doc.name)] = content.encode()

    def list(self, report):
        return sorted(self.listed[report], key=lambda d: d.posted)

    def read(self, report, doc):
        self.asked.append((report, doc.name))
        if report in self.skip:
            raise RuntimeError(f"404 for {doc.name}")
        return self.texts[(report, doc.name)]


def test_a_finished_day_is_cut_down_to_three_small_tables():
    got = ec.read_day(date(2026, 12, 26), Page())
    runs, lines, hours = got["runs"], got["lines"], got["hours"]
    assert list(runs.columns) == ["run_utc", "energy", "adder", "reserve"] + list(daily.LOCATIONS["ercot"])
    assert len(runs) == 2 and runs["run_utc"].is_monotonic_increasing
    assert runs["HB_NORTH"].tolist() == [9.17, 9.17] and runs["energy"].tolist() == [12.43, 12.43]
    assert len(lines) == 4 and set(lines["name"]) == {"WESTEX", "LCSES_MR1L"}
    at = hours.set_index("ts_utc").loc[utc("2026-12-26 18:00")]
    assert at["wind"] == 21520.86 and at["wind_forecast"] == 26629.2        # made the morning before, not since
    assert len(hours) == 24 and hours["ts_utc"].min() == utc("2026-12-26 06:00")


def test_hours_still_to_come_are_never_kept():
    """ERCOT's outage file lists the week ahead. The study stores a day only once it is over."""
    assert (frame("outages")["Date"] == "12/27/2026").any()
    hours = ec.read_day(date(2026, 12, 26), Page())["hours"]
    assert hours["ts_utc"].max() == utc("2026-12-27 05:00")
    assert hours["out"].notna().all()


def test_a_run_from_another_day_is_left_out():
    page = Page()
    page.put("adders", "20261226 00:00:02", text("adders").replace("12/26/2026 18:00:19", "12/25/2026 23:59:58"))
    page.put("lmp", "20261226 00:00:02", text("lmp").replace("12/26/2026 18:00:19", "12/25/2026 23:59:58"))
    assert len(ec.read_day(date(2026, 12, 26), page)["runs"]) == 2


def test_a_day_with_a_file_missing_waits_and_an_older_one_is_kept_as_it_is():
    with pytest.raises(daily.NotPosted):
        ec.read_day(date(2026, 12, 26), Page(skip=("reserves",)))
    got = ec.read_day(date(2026, 12, 26), Page(skip=("reserves",)), partial=True)
    assert len(got["runs"]) == 2 and got["runs"]["reserve"].isna().all()


def test_a_page_that_stops_serving_files_is_given_up_on_at_once():
    """Each failed file takes about twenty seconds of retries, and a day has close to a thousand."""
    page = Page(runs=[f"18:{m:02d}:19" for m in range(60)], skip=("lmp",))
    with pytest.raises(daily.NotPosted):
        ec.read_day(date(2026, 12, 26), page, partial=True, workers=1)
    assert sum(report == "lmp" for report, _ in page.asked) == ec.MAX_MISSING + 1


def test_a_day_no_longer_on_the_page_is_not_posted():
    with pytest.raises(daily.NotPosted):
        ec.read_day(date(2026, 12, 1), Page(), partial=True)


# --- the collector --------------------------------------------------------------------------

def test_files_are_saved_once_and_a_file_not_served_is_asked_for_again(tmp_path):
    stem = "cdr.00013221.0000000000000000.20261227.{}.RTSCED_csv"
    names = [stem.format(c) for c in ("121518743", "122018743")]
    listing = json.dumps({"ListDocsByRptTypeRes": {"DocumentList": [
        {"Document": {"DocID": i, "ConstructedName": f"{n}.zip", "FriendlyName": "RTSCED_csv"}} for i, n in enumerate(names)]}}).encode()
    down = {"doclookupId=1"}

    def fetch(url):
        if "IceDocList" in url:
            return listing
        if any(url.endswith(d) for d in down):
            raise RuntimeError(f"404 for {url}")
        i = int(url[-1])
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as z:
            z.writestr("run.csv", f"run\n{i}\n")
        return buffer.getvalue()

    quiet = lambda *_: None
    assert er.collect(["adders"], tmp_path, fetch, log=quiet) == {"adders": 1}
    down.clear()
    assert er.collect(["adders"], tmp_path, fetch, log=quiet) == {"adders": 1}
    assert er.collect(["adders"], tmp_path, fetch, log=quiet) == {"adders": 0}
    saved = er.SavedFiles(tmp_path)
    docs = saved.list("adders")
    assert [d.name for d in docs] == [f"{n}.csv" for n in names] and docs[0].posted == pd.Timestamp("2026-12-27 12:15:18.743")
    assert saved.read("adders", docs[1]) == b"run\n1\n"
