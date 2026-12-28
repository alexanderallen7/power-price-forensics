"""NYISO's files on line limits, outages, reserves, flows and operator logs, on trimmed real days."""
from datetime import date

import pandas as pd
import pytest

from ppf import config
from ppf.ingest import nyiso_causes as nc


def text(fixtures_dir, name):
    return (fixtures_dir / name).read_text(encoding="utf-8")


def utc(stamp):
    return pd.Timestamp(stamp, tz=config.NYISO_TZ).tz_convert("UTC")


def test_line_costs_keep_nyiso_sign_and_name_the_contingency(fixtures_dir):
    rows = nc.parse_lines(text(fixtures_dir, "lines_20250624_evening.csv"))
    assert list(rows.columns) == ["run_utc", "line", "ptid", "contingency", "cost"]
    run = rows[rows["run_utc"] == utc("2025-06-24 17:58")]
    cable = run[run["line"].str.startswith("DUNWODIE 345 SHORE_RD 345")]
    assert cable["cost"].tolist() == [4000.0]
    assert (run.loc[run["line"].str.startswith("LAKSUCSS"), "cost"] < 0).all()
    assert not rows.duplicated(["run_utc", "line", "ptid", "contingency"]).any()


def test_line_costs_in_the_repeated_hour_use_the_zone_in_the_file(fixtures_dir):
    rows = nc.parse_lines(text(fixtures_dir, "lines_20251102_clock.csv"))
    stamps = sorted(set(rows["run_utc"]))
    # 1:00 comes twice that night: 05:00 UTC in daylight time and 06:00 UTC in standard time
    assert pd.Timestamp("2025-11-02 05:00", tz="UTC") in stamps
    assert pd.Timestamp("2025-11-02 06:00", tz="UTC") in stamps


def test_an_unknown_time_zone_is_refused():
    with pytest.raises(ValueError, match="PST"):
        nc.parse_lines("Time Stamp,Time Zone,Limiting Facility,Facility PTID,Contingency,Constraint Cost($)\n"
                       "06/24/2025 17:40:00,PST,A LINE,1, BASE CASE,5.0\n")


def test_an_empty_line_file_gives_no_rows():
    rows = nc.parse_lines("Time Stamp,Time Zone,Limiting Facility,Facility PTID,Contingency,Constraint Cost($)\n")
    assert rows.empty and "cost" in rows


def test_each_outage_is_kept_once_with_the_moment_it_began(fixtures_dir):
    rows = nc.parse_line_outages(text(fixtures_dir, "line_outages_20250624.csv"))
    astoria = rows[rows["equipment"].str.contains("24124")]
    assert set(astoria["equipment"]) == {"ASTORIAW-ASTORIAG_138_24124L", "ASTORIAW-ASTORIAG_138_24124M"}
    assert (astoria["out_utc"] == utc("2025-06-24 17:41")).all()
    assert (astoria["kv"] == 138).all()
    assert not rows.duplicated(["ptid", "equipment", "out_utc"]).any()


@pytest.mark.parametrize("name,kv", [("ASTORIAW-ASTORIAG_138_24124M", 138), ("E.SAYRE_-NWAVERLY_115_956", 115),
                                     ("HOPATCON-LACKAWAN_500_5063", 500), ("CHAT_DC_GC1", None)])
def test_voltage_is_read_from_the_equipment_name(name, kv):
    assert nc.voltage(name) == kv


@pytest.mark.parametrize("name,kv", [
    ("GINNA___-STA_204__115_912", 115),                 # Rochester's stations have numbers for names
    ("NIAGARA_-STA_255__345_NH2", 345),
    ("STA_255__345_115_1TRANS", 345),                   # a transformer takes its higher side
    ("HUDSONP__230_345_BK_1", 345),
    ("BRENTWOD-PILGRIM__69__765", 69),                  # line number 765 at 69 kV
    ("NRTHPORT_138N_138E_PAR 1", 138),                  # so does a phase shifter
    ("SCH-NE-NYISO_LIMIT_800", None),                   # a limit on trading, in megawatts
    ("EDIC_____345KV_CAP_CAP_1", None),                 # capacitors and reactors carry no power through
    ("COOPERS__345KV_REA_R1", None),
    ("NYISO_EMS", None),
])
def test_only_lines_and_transformers_have_a_voltage(name, kv):
    assert nc.voltage(name) == kv



def test_the_event_log_has_the_reserve_pickup_and_the_emergency(fixtures_dir):
    rows = nc.parse_events_log(text(fixtures_dir, "events_log_20250624.csv"))
    said = rows.set_index("ts_utc")["message"].str.lower()
    assert "reserve pick" in said[utc("2025-06-24 17:43:15")]
    assert "major emergency" in said[utc("2025-06-24 18:14:31")]


def test_notices_are_read_whole_whichever_way_they_are_quoted(fixtures_dir):
    rows = nc.parse_messages(text(fixtures_dir, "messages_20250624.csv"))
    said = rows["message"]
    assert said.iloc[0] == "Consolidated Edison of NY has Declared Today a Min Oil Burn Day."
    called = rows[said.str.startswith("SCR resources have been activated")]
    assert called["ts_utc"].tolist() == [utc("2025-06-24 09:07")]
    long = said[said.str.contains("reserving HB 19,20")]
    assert long.str.endswith("Day-Ahead Market are correct.").all() and len(long) == 1
    assert not said.str.contains('"').any()


def test_reserve_price_is_the_highest_of_any_product_and_zone(fixtures_dir):
    rows = nc.parse_reserve_prices(text(fixtures_dir, "reserve_prices_20250624.csv"))
    raw = pd.read_csv(fixtures_dir / "reserve_prices_20250624.csv")
    late = raw[raw["Time Stamp"].str.contains("17:50")]
    assert rows["run_utc"].tolist() == [utc("2025-06-24 17:50"), utc("2025-06-24 17:55")]
    assert rows["price"].iloc[0] == late[nc.RESERVES].to_numpy().max()


def test_imports_count_each_tie_once_and_split_the_repeated_hour(fixtures_dir):
    rows = nc.parse_flows(text(fixtures_dir, "flows_20251102_clock.csv"))
    raw = pd.read_csv(fixtures_dir / "flows_20251102_clock.csv")
    first = raw[raw["Timestamp"].str.contains("00:55") & (raw["Interface Name"] != "SCH - HQ_IMPORT_EXPORT")]
    assert rows["imports"].iloc[0] == pytest.approx(first["Flow (MWH)"].sum())
    # 00:55, two passes through 1:00 and 1:55, then 2:00
    assert len(rows) == 6 and rows["ts_utc"].is_unique


def test_a_month_under_way_never_takes_the_whole_months_name():
    assert nc.raw_path("lines", 2026, 11) == "nyiso/constraints/202611.zip"
    assert nc.raw_path("lines", 2026, 12, date(2026, 12, 27)) == "nyiso/constraints/202612_through27.zip"
