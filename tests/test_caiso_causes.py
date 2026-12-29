"""California ISO's files on line costs, price parts and what else was going on, on real samples."""
import io
import zipfile
from datetime import date
from pathlib import Path

import openpyxl
import pandas as pd
import pytest

from ppf import causes_data
from ppf.ingest import caiso_causes as cc
from ppf.ingest import daily, eia930

FIX = Path(__file__).parent / "fixtures" / "caiso"
utc = lambda s: pd.Timestamp(s, tz="UTC")


def answer(name: str, inside: str = "rows.csv") -> bytes:
    """A trimmed sample the way OASIS sends it: one file in a zip."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(inside, (FIX / f"{name}.csv").read_bytes())
    return out.getvalue()


def workbook(name: str, change=None) -> bytes:
    """A trimmed list of plants on outage as the workbook the ISO posts."""
    rows = pd.read_csv(FIX / f"{name}.csv", header=None, dtype=str, skip_blank_lines=False)
    if change is not None:
        rows = change(rows)
    book = openpyxl.Workbook()
    for row in rows.itertuples(index=False):
        book.active.append([None if pd.isna(c) else c for c in row])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


# --- line costs -----------------------------------------------------------------------------

def test_a_cost_keeps_its_sign_and_the_start_of_its_interval_and_a_zero_is_left_out():
    rows = cc.parse_lines(answer("nomograms_2021"))
    assert len(rows) == 7 and (rows["cost"] != 0).all()
    first = rows.iloc[0]
    assert first["ts_utc"] == utc("2021-01-01 19:10") and first["cost"] == 46.19718
    assert first["line"] == "30765_LOSBANOS_230_30790_PANOCHE _230_BR_2 _1" and first["contingency"] == "PG1 LOSBNS 500-230 BK1"
    assert rows.loc[rows["line"].str.startswith("OMS"), "cost"].tolist() == [-161.3938, -245.56816]


def test_runs_of_blanks_in_a_name_do_not_make_two_lines():
    names = set(cc.parse_lines(answer("nomograms_2021"))["line"])
    assert "30055_GATES1 _500_30060_MIDWAY _500_BR_1 _3" in names and not any("  " in n for n in names)


def test_the_same_line_guarded_against_two_failures_is_two_constraints():
    rows = cc.parse_lines(answer("nomograms_2021"))
    gates = rows[rows["line"].str.startswith("30055_GATES1")]
    assert sorted(gates["contingency"]) == ["Base Case", "PG1 LOSBNS-MIDWAY 500 2"]


def test_a_limit_with_a_direction_carries_it_in_its_name():
    rows = cc.parse_lines(answer("flowgates_2021"))
    assert set(rows["line"]) == {"MALIN500_ISL import", "PALOVRDE_ITC import", "NORTHGILA500_ITC export", "FOL_LAK import", "EAST_WYO_EXP export"}


@pytest.mark.parametrize("line,tie", [
    ("MALIN500_ISL import", True), ("PALOVRDE_ITC import", True), ("NORTHGILA500_ITC export", True), ("SMUD_NET_ITC import", True),
    ("FOL_LAK import", False), ("EAST_WYO_EXP export", False), ("TOTAL_WYOMING_EXPORT export", False), ("ME-JF 138 import", False),
    ("OMS 8797559_EC-SB_OOS_CP3", False), ("30765_LOSBANOS_230_30790_PANOCHE _230_BR_2 _1", False)])
def test_limits_on_schedules_over_a_tie_are_told_apart(line, tie):
    assert cc.is_tie_limit(line) is tie


@pytest.mark.parametrize("line,outage", [("OMS 8797559_EC-SB_OOS_CP3", True), ("OMS_11281965_SUNCREST BK81_NG", True), ("RM_TM21_NG", False),
                                         ("30055_GATES1 _500_30060_MIDWAY _500_BR_1 _3", False)])
def test_limits_set_for_an_outage_are_known_by_name(line, outage):
    assert cc.set_for_outage(line) is outage


# --- prices ---------------------------------------------------------------------------------

def test_a_price_is_its_four_parts_and_only_congestion_and_losses_differ_between_hubs():
    rows = cc.parse_prices(answer("prices_2026"))
    assert sorted(rows["zone"]) == ["NP-15", "SP-15", "ZP-26"] and (rows["ts_utc"] == utc("2026-08-17 07:25")).all()
    assert (rows["energy"] + rows["losses"] + rows["congestion"] + rows["greenhouse"]).to_numpy() == pytest.approx(rows["price"].to_numpy(), abs=1e-4)
    assert rows["energy"].nunique() == 1 and rows["greenhouse"].unique().tolist() == [6.7161]
    assert rows.set_index("zone").loc["SP-15", "congestion"] == 8.27633


# --- what else was going on -----------------------------------------------------------------

def test_reserves_held_are_read_by_interval():
    rows = cc.parse_reserves(answer("reserves_2021"))
    assert len(rows) == 6 and rows.iloc[0].tolist() == [utc("2021-01-01 09:00"), 12.10]


def test_demand_and_its_forecast_are_for_the_whole_iso_and_not_its_neighbors():
    actual = cc.parse_demand(answer("demand_2020")).set_index("ts_utc")["mw"]
    ahead = cc.parse_demand(answer("demand_ahead_2020")).set_index("ts_utc")["mw"]
    assert len(actual) == len(ahead) == 2
    assert (actual[utc("2020-10-06 01:00")], ahead[utc("2020-10-06 01:00")]) == (35609, 36507.01)


def test_wind_and_solar_are_added_over_the_three_hubs():
    rows = cc.parse_renewables(answer("renewables_2023")).set_index("ts_utc")
    assert rows.loc[utc("2023-09-01 19:00"), "mw"] == pytest.approx(1444.07479 + 671.41742 + 6938.64491 + 1241.98819 + 1844.07386)
    assert rows["parts"].tolist() == [5, 5]


def renewables(rows: list[tuple[str, str, float]]) -> bytes:
    head = "INTERVALSTARTTIME_GMT,TRADING_HUB,RENEWABLE_TYPE,MW\n"
    return zipped(head + "".join(f"2026-12-05T20:00:00-00:00,{hub},{fuel},{mw}\n" for hub, fuel, mw in rows))


def test_an_hour_of_wind_and_solar_is_whole_with_or_without_the_row_added_in_2024():
    """Wind at ZP-26 has had a row since February 2024. It counts when it is there, and an hour is not less whole without it."""
    five = [("NP15", "Solar", 400), ("NP15", "Wind", 100), ("SP15", "Solar", 3000), ("SP15", "Wind", 900), ("ZP26", "Solar", 500)]
    before, after = cc.parse_renewables(renewables(five)).iloc[0], cc.parse_renewables(renewables([*five, ("ZP26", "Wind", 25)])).iloc[0]
    assert (before["mw"], before["parts"]) == (4900, cc.PAIRS) and (after["mw"], after["parts"]) == (4925, cc.PAIRS)
    short = cc.parse_renewables(renewables([*five[:3], five[4], ("ZP26", "Wind", 25)])).iloc[0]
    assert short["parts"] < cc.PAIRS                    # the new row does not stand in for the south's wind


def test_a_neighbors_wind_and_solar_are_left_out():
    five = [("NP15", "Solar", 400), ("NP15", "Wind", 100), ("SP15", "Solar", 3000), ("SP15", "Wind", 900), ("ZP26", "Solar", 500)]
    got = cc.parse_renewables(renewables([*five, ("AVA_", "Solar", 70)])).iloc[0]
    assert (got["mw"], got["parts"]) == (4900, cc.PAIRS)


def test_a_plants_outages_are_added_up_on_the_isos_clock():
    """At 9:30 a.m. the geysers plant has 10 and 3.99 MW out and the solar plant 1. By 2:30 p.m. one of them is over."""
    rows = cc.parse_plants(workbook("plants_2021"), date(2021, 7, 1)).set_index("ts_utc")["out"]
    assert len(rows) == 24 and rows.index[0] == utc("2021-07-01 07:00")
    assert rows[utc("2021-07-01 16:00")] == pytest.approx(14.99) and rows[utc("2021-07-01 21:00")] == pytest.approx(11)


def test_an_hour_shows_what_was_out_halfway_through_it():
    """The solar plant's outage is moved to 10:15 to 11:20 a.m., so it is in the hour from 10 and not in the one from 11."""
    def moved(rows):
        rows.loc[rows[4] == "ADERA_1_SOLAR1", [7, 8]] = ["2021-07-01 10:15:00", "2021-07-01 11:20:00"]
        return rows
    rows = cc.parse_plants(workbook("plants_2021", moved), date(2021, 7, 1)).set_index("ts_utc")["out"]
    assert [round(rows[utc(f"2021-07-01 {h}:00")], 2) for h in (16, 17, 18)] == [13.99, 14.99, 13.99]


def test_the_newer_workbook_reads_the_same_way():
    rows = cc.parse_plants(workbook("plants_2026"), date(2026, 12, 13)).set_index("ts_utc")["out"]
    assert rows[utc("2026-12-13 08:00")] == pytest.approx(33.99) and rows[utc("2026-12-13 21:00")] == pytest.approx(33.99)
    assert rows[utc("2026-12-14 07:00")] == pytest.approx(33.99)


def test_a_plant_never_counts_for_more_than_its_size():
    """The two outages at the geysers plant would add up to 100.99 MW, and the plant is 22 MW."""
    def more(rows):
        rows.loc[(rows[1] == "20882793") & (rows[9] == "13"), 9] = "100"
        return rows
    rows = cc.parse_plants(workbook("plants_2026", more), date(2026, 12, 13)).set_index("ts_utc")["out"]
    assert rows[utc("2026-12-13 21:00")] == pytest.approx(20 + 22)


def test_plants_in_neighboring_areas_are_left_out():
    def moved(rows):
        rows.loc[rows[4] == "ADERA_1_SOLAR1", 16] = "NEVP"
        return rows
    rows = cc.parse_plants(workbook("plants_2021", moved), date(2021, 7, 1)).set_index("ts_utc")["out"]
    assert rows[utc("2021-07-01 16:00")] == pytest.approx(13.99)


@pytest.mark.parametrize("day,hours", [(date(2026, 3, 8), 23), (date(2026, 11, 1), 25)])
def test_a_day_the_clocks_change_has_its_own_number_of_hours(day, hours):
    rows = cc.parse_plants(workbook("plants_2021"), day)
    assert len(rows) == hours and rows["ts_utc"].is_unique


# --- the ISO's emergency notices ------------------------------------------------------------

def test_the_notices_are_the_ones_the_isos_history_lists():
    """The ISO's own summary counts 8 Flex Alerts and 4 warnings in 2021, 24 days of transmission emergencies in 2024 and one EEA 3."""
    n = cc.notices()
    year = n["ts_utc"].dt.tz_convert(cc.TZ).dt.year
    assert int(((n["kind"] == "Flex Alert") & (year == 2021)).sum()) == 8 and int(((n["kind"] == "Warning") & (year == 2021)).sum()) == 4
    local = [pd.date_range(a.tz_convert(cc.TZ).normalize(), b.tz_convert(cc.TZ).normalize()) for a, b, k, y in zip(n["ts_utc"], n["end_utc"], n["kind"], year)
             if k == "transmission emergency" and y == 2024]
    assert len({d for days in local for d in days}) == 24
    three = n[n["kind"] == "EEA 3"].iloc[0]
    assert (three["ts_utc"], three["end_utc"]) == (utc("2022-09-07 00:17"), utc("2022-09-07 03:00")) and three["zones"] == ("NP-15", "ZP-26", "SP-15")


def test_every_notice_ends_after_it_starts_and_none_only_puts_off_maintenance():
    n = cc.notices()
    assert (n["end_utc"] > n["ts_utc"]).all() and n["ts_utc"].min() >= utc("2020-10-01")
    assert set(n["kind"]) <= {"Flex Alert", "transmission emergency", "EEA Watch", "EEA 1", "EEA 2", "EEA 3", "Alert", "Warning", "Stage 2 emergency"}
    assert set(n["zones"]) == {("NP-15", "ZP-26", "SP-15"), ("NP-15", "ZP-26"), ("SP-15",)}


# --- the ISO's own table of causes ----------------------------------------------------------

def test_an_hour_ending_is_the_hour_that_began_one_earlier():
    """The report says hours ending 14 to 23 on September 6, 2022, which are the hours that began at 1 p.m. to 10 p.m."""
    row = cc.root_causes().set_index("day").loc[pd.Timestamp("2022-09-06")]
    assert row["hours"][0] == utc("2022-09-06 20:00") and row["hours"][-1] == utc("2022-09-07 05:00") and len(row["hours"]) == 10
    assert row["reasons"] == ["load_changes", "plant_outages"] and row["limits"] == []


def test_a_day_the_report_gives_no_cause_for_is_there_without_hours():
    row = cc.root_causes().set_index("day").loc[pd.Timestamp("2022-05-17")]
    assert row["hours"] == [] and row["reasons"] == [] and row["report"].startswith("weeklymarketperformancereport")


def test_the_table_uses_only_known_reasons_and_names_a_limit_where_it_gives_one_as_a_reason():
    rows = cc.root_causes()
    assert set(rows["reasons"].explode().dropna()) == set(cc.REASONS)
    assert (rows["reasons"].map(lambda r: "line_limits" in r) == (rows["limits"].map(len) > 0)).all()


# --- fetching -------------------------------------------------------------------------------

def test_a_month_is_asked_for_from_pacific_midnight_to_pacific_midnight():
    march = cc.month_url("nomograms", date(2026, 3, 1), date(2026, 3, 31))
    assert "queryname=PRC_RTM_NOMOGRAM" in march and "startdatetime=20260301T08:00-0000&enddatetime=20260401T07:00-0000" in march


def test_a_month_that_is_not_over_is_kept_under_its_last_day():
    assert cc.month_days(2026, 12, date(2026, 12, 27)) == (date(2026, 12, 1), date(2026, 12, 27), date(2026, 12, 27))
    assert cc.month_path("demand", 2026, 12, date(2026, 12, 27)) == "caiso/demand/202612_through27.zip"
    assert cc.month_days(2026, 11, date(2026, 12, 27))[2] is None and cc.month_path("demand", 2026, 11) == "caiso/demand/202611.zip"


NOW = date(2026, 12, 27)


@pytest.mark.parametrize("year, before, after", [(2024, 8, 10), (2025, 7, 9), (2026, 6, 8)])
def test_the_wind_and_solar_forecast_is_asked_for_around_the_one_day_oasis_lacks(year, before, after):
    """It has no such forecast for the day before the spring clock change, and any request that takes it in comes back empty."""
    folder = f"caiso/renewables_ahead/{year}03"
    assert cc.month_files("renewables_ahead", year, 3, NOW) == [
        (f"{folder}_01to{before:02d}.zip", date(year, 3, 1), date(year, 3, before)),
        (f"{folder}_{after:02d}to31.zip", date(year, 3, after), date(year, 3, 31))]


@pytest.mark.parametrize("series, month", [("renewables", 3), ("demand_ahead", 3), ("renewables_ahead", 4), ("renewables_ahead", 11)])
def test_every_other_month_is_one_file(series, month):
    first, last, _ = cc.month_days(2025, month, NOW)
    assert cc.month_files(series, 2025, month, NOW) == [(f"caiso/{series}/2025{month:02d}.zip", first, last)]
    assert cc.month_files(series, 2026, 12, NOW) == [(f"caiso/{series}/202612_through27.zip", date(2026, 12, 1), NOW)]


class Cache:
    """Holds what was fetched, as the real one does on disk."""
    def __init__(self, *held):
        self.held, self.asked = set(held), []

    def has(self, rel):
        return rel in self.held

    def get(self, url, rel, fetch=None):
        self.asked.append(rel)
        self.held.add(rel)


def test_only_months_the_service_keeps_and_the_cache_lacks_are_asked_for():
    cache = Cache("caiso/demand/202308.zip")
    missing = cc.ingest(cache, [(2023, 8), (2023, 9)], date(2026, 12, 27), ("demand", "renewables"), log=lambda *_: None)
    assert cache.asked == ["caiso/demand/202309.zip", "caiso/renewables/202309.zip"] and missing == []


def test_both_parts_of_a_split_month_are_asked_for():
    cache = Cache()
    cc.ingest(cache, [(2025, 3)], NOW, ("renewables", "renewables_ahead"), log=lambda *_: None)
    assert cache.asked == ["caiso/renewables/202503.zip", "caiso/renewables_ahead/202503_01to07.zip", "caiso/renewables_ahead/202503_09to31.zip"]


def test_plant_lists_are_asked_for_only_from_the_day_they_begin():
    cache = Cache()
    cc.ingest_plants(cache, [date(2021, 6, 17), date(2021, 6, 18), date(2021, 6, 18)], log=lambda *_: None)
    assert cache.asked == ["caiso/plants/2021/20210618.xlsx"]


def test_a_plant_list_posted_under_one_of_the_isos_other_names_is_found():
    """For some weeks of 2024 the ISO wrote the day in the file's name another way."""
    asked = []

    class Site(Cache):
        def get(self, url, rel, fetch=None):
            asked.append(url.rsplit("report-", 1)[1])
            if "mar" not in url:
                raise RuntimeError(f"404 for {url}")
            super().get(url, rel)
    cache = Site()
    missing = cc.ingest_plants(cache, [date(2024, 3, 5), date(2024, 4, 1)], workers=1, log=lambda *_: None)
    assert cache.asked == ["caiso/plants/2024/20240305.xlsx"] and asked[:2] == ["20240305.xlsx", "mar-05-2024.xlsx"]
    assert len(missing) == 1 and missing[0].startswith("caiso/plants/2024/20240401.xlsx: 404")


def test_every_try_waits_first_and_a_dropped_connection_is_tried_again():
    waits, tries, zipped = [], [], answer("demand_2020")        # made once: a zip holds the time it was made

    def get(url, retries):
        tries.append(url)
        if len(tries) < 3:
            raise ConnectionError("reset")
        return zipped
    assert cc.pull("https://example.test", get=get, sleep=waits.append) == zipped
    assert len(tries) == 3 and waits == [daily.OASIS_PAUSE] * 3


def test_a_note_in_place_of_data_is_not_an_answer_and_is_not_asked_for_again():
    tries = []

    def get(url, retries):
        tries.append(url)
        return answer("demand_2020", inside="INVALID_REQUEST.xml")
    with pytest.raises(daily.NotPosted):
        cc.pull("https://example.test", get=get, sleep=lambda _: None)
    assert len(tries) == 1


# --- the tables behind the fit --------------------------------------------------------------

HUBS = ["NP-15", "SP-15", "ZP-26"]


def five(stamps, congestion=0.0, energy=40.0, greenhouse=0.0, zones=HUBS):
    """Made-up 5-minute prices: one row per hub and stamp."""
    rows = [{"zone": z, "ts_utc": t, "energy": energy, "losses": -1.0, "congestion": congestion, "greenhouse": greenhouse} for t in stamps for z in zones]
    return pd.DataFrame(rows).assign(price=lambda d: d["energy"] + d["losses"] + d["congestion"] + d["greenhouse"])


def test_an_hour_comes_from_eias_copy_unless_it_holds_less_than_half_of_it():
    hour = pd.date_range("2024-01-01 08:00", periods=12, freq="5min", tz="UTC")
    eia = pd.concat([five(hour[:6], energy=30), five(hour[:5] + pd.Timedelta(hours=1), energy=30)])
    oasis = pd.concat([five(hour, energy=50), five(hour + pd.Timedelta(hours=1), energy=50)])
    out = causes_data.caiso_hours(eia, oasis).set_index(["zone", "ts_utc"])["price"]
    assert out[("SP-15", hour[0])] == 29 and out[("SP-15", hour[0] + pd.Timedelta(hours=1))] == 49


def test_what_every_hub_pays_includes_greenhouse_costs():
    hour = pd.date_range("2026-08-01 08:00", periods=12, freq="5min", tz="UTC")
    row = causes_data.caiso_hours(five(hour).head(0), five(hour, congestion=5, greenhouse=7)).iloc[0]
    assert row["shared"] == 46 and row["energy"] == 47 and row["shared"] + row["congestion"] == row["price"]


def test_an_interval_counts_only_when_its_prices_and_its_costs_are_both_there():
    t = pd.date_range("2024-01-01 08:00", periods=5, freq="5min", tz="UTC")
    prices = pd.concat([five(t[:1], 12.0), five(t[1:2], 0.004), five(t[2:3], 12.0), five(t[3:4], 12.0, zones=HUBS[:2]), five(t[4:5], 12.0)])
    lines = pd.DataFrame({"ts_utc": [t[0], t[3], t[4], t[4]], "line": ["A", "A", "A", "MALIN500_ISL import"], "contingency": "Base Case", "cost": [10.0, 10.0, 20.0, -5.0]})
    congestion, costs, ties, paired = causes_data.pair_caiso(prices, lines)
    assert paired["how"].tolist() == ["exact", "nothing binding", "no costs listed", "no price", "exact"]
    assert congestion.index.tolist() == [t[0], t[1], t[4]] and list(congestion.columns) == HUBS
    assert costs["constraint"].unique().tolist() == ["A | Base Case"] and costs["cost"].tolist() == [10.0, 20.0]
    assert ties[["line", "cost"]].values.tolist() == [["MALIN500_ISL import", -5.0]]


def test_a_tie_limit_alone_does_not_account_for_congestion_at_a_hub():
    t = pd.date_range("2024-01-01 08:00", periods=2, freq="5min", tz="UTC")
    lines = pd.DataFrame({"ts_utc": t, "line": "MALIN500_ISL import", "contingency": "Base Case", "cost": -5.0})
    _, costs, _, paired = causes_data.pair_caiso(pd.concat([five(t[:1], 3.0), five(t[1:], 0.0)]), lines)
    assert paired["how"].tolist() == ["no costs listed", "nothing binding"] and costs.empty


# --- what else was going on, hour by hour ---------------------------------------------------

def zipped(text: str) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("rows.csv", text)
    return out.getvalue()


def month_of_files(raw: Path) -> None:
    """Two hours of September 5, 2023 in every file the checks read. The forecast of wind lacks a hub in the second."""
    hours = ["2023-09-05T19:00:00-00:00", "2023-09-05T20:00:00-00:00"]
    fives = [t.isoformat().replace("+00:00", "-00:00") for t in pd.date_range("2023-09-05 19:00", periods=24, freq="5min", tz="UTC")]
    pairs = [("NP15", "Solar"), ("NP15", "Wind"), ("SP15", "Solar"), ("SP15", "Wind"), ("ZP26", "Solar")]
    head = "INTERVALSTARTTIME_GMT,"
    files = {
        "reserves": head + "MW\n" + "".join(f"{t},{6 if n < 12 else 9}\n" for n, t in enumerate(fives)),
        "demand": head + "TAC_AREA_NAME,MW\n" + "".join(f"{t},CA ISO-TAC,42000\n{t},AZPS,5000\n" for t in hours),
        "demand_ahead": head + "TAC_AREA_NAME,MW\n" + "".join(f"{t},CA ISO-TAC,40000\n" for t in hours),
        "renewables": head + "TRADING_HUB,RENEWABLE_TYPE,MW\n" + "".join(f"{t},{h},{f},1000\n" for t in hours for h, f in pairs),
        "renewables_ahead": head + "TRADING_HUB,RENEWABLE_TYPE,MW\n" + "".join(f"{t},{h},{f},1200\n" for t in hours for h, f in pairs if (t, h) != (hours[1], "ZP26")),
    }
    for series, text in files.items():
        path = raw / cc.month_path(series, 2023, 9)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(zipped(text))
    path = raw / cc.plants_path(date(2021, 7, 1))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(workbook("plants_2021"))
    path = raw / "eia930" / eia930.file_name(2023, 2)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("Balancing Authority,UTC Time at End of Hour,Total Interchange (MW)\n"
                    'CISO,9/5/2023 8:00:00 PM,"-4,000"\nERCO,9/5/2023 8:00:00 PM,300\nCISO,9/5/2023 9:00:00 PM,\n', encoding="utf-8")


def test_the_hourly_inputs_of_the_checks(tmp_path, monkeypatch):
    monkeypatch.setattr(causes_data.config, "RAW", tmp_path)
    monkeypatch.setattr(causes_data, "months", lambda: [(2023, 9)])
    month_of_files(tmp_path)
    out = causes_data.caiso_conditions(workers=1).set_index("ts_utc")
    first, second = out.loc[utc("2023-09-05 19:00")], out.loc[utc("2023-09-05 20:00")]
    assert (first["held"], second["held"]) == (6, 9)
    assert first["imports"] == 4000 and pd.isna(second["imports"])      # the federal figure, which counts power out as positive
    assert first["demand_miss"] == pytest.approx(5) and first["renewable_miss"] == -1000
    assert pd.isna(second["renewables_forecast"]) and pd.isna(second["renewable_miss"]) and second["renewables"] == 5000
    assert pd.isna(first["plants_out"]) and out.loc[utc("2021-07-02 01:00"), "plants_out"] > 0       # each file has its own days


def test_a_month_that_should_be_there_and_is_not_stops_the_build(tmp_path, monkeypatch):
    monkeypatch.setattr(causes_data.config, "RAW", tmp_path)
    monkeypatch.setattr(causes_data, "months", lambda: [(2023, 9), (2023, 10)])
    month_of_files(tmp_path)
    with pytest.raises(FileNotFoundError):
        causes_data.caiso_conditions(workers=1)
