"""SPP's files on line limits, reserves, forecasts, outages and flows, on real samples."""
import io
import zipfile
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ppf import causes_data
from ppf.ingest import spp_causes as sc

FIX = Path(__file__).parent / "fixtures" / "spp"
frame = lambda name: sc._frame((FIX / name).read_text(encoding="utf-8"))
text = lambda name: (FIX / name).read_text(encoding="utf-8")
utc = lambda s: pd.Timestamp(s, tz="UTC")


# --- line costs -----------------------------------------------------------------------------

def test_a_cost_is_kept_at_the_start_of_its_interval_and_a_line_with_room_is_not():
    rows = sc.parse_lines(frame("lines_20261213_hour.csv"))
    first = rows[(rows["name"] == "TP1272_33688")].iloc[0]
    assert first["ts_utc"] == utc("2026-12-14 01:55") and first["cost"] == -790.5065
    assert first["facility"] == "LN ARENDS - FOSTRACB" and first["contingency"] == "WAUE:SPLT_RT SIOUXCY2:345:2:13"
    assert (rows.loc[rows["name"] != "", "cost"] != 0).all()


def test_an_interval_with_nothing_at_its_limit_still_shows_as_covered():
    raw = frame("lines_20261213_hour.csv")
    quiet = raw[raw["State"] == "ACTIVATED"].head(1).assign(GMTIntervalEnd="12/14/2026 05:00:00")
    rows = sc.parse_lines(pd.concat([raw, quiet]))
    assert (rows.loc[rows["name"] == "", "ts_utc"] == utc("2026-12-14 04:55")).any()
    assert not ((rows["name"] != "") & (rows["ts_utc"] == utc("2026-12-14 04:55"))).any()


def test_repeated_rows_count_once_even_with_the_lines_ends_swapped():
    rows = sc.parse_lines(frame("lines_2024_repeats.csv"))
    named = rows[rows["name"] != ""]
    assert len(frame("lines_2024_repeats.csv")) == 8 and len(named) == 4
    assert named.loc[named["name"] == "RAUFTCBVRGRI", "facility"].unique().tolist() == ["LN FT_CAL - RAUN"]
    assert named.loc[named["ts_utc"] == utc("2024-01-02 00:15"), "cost"].tolist() == [-1386.9651]


def test_what_a_line_cost_is_added_up_by_whether_it_was_at_its_limit_or_over_it():
    """SPP marks each row. The two repeated rows count once here too, and only the eastern grid does."""
    rows = sc.by_state(frame("lines_2024_repeats.csv"))
    assert rows[["state", "kind", "cost"]].values.tolist() == [["BINDING", "FG", 203.3786], ["BREACHED", "FG", 1386.9651],
                                                                ["BREACHED", "M2M", 274.31], ["BREACHED", "M2M", 431.23]]
    assert "ECKEYUNYUWRA" not in set(sc.by_state(frame("lines_two_grids.csv"))["name"])
    hour = sc.by_state(frame("lines_20261213_hour.csv"))
    assert set(hour["state"]) == {"BINDING", "BREACHED"} and len(hour) == (sc.parse_lines(frame("lines_20261213_hour.csv"))["name"] != "").sum()


def test_only_the_eastern_grid_is_read():
    rows = sc.parse_lines(frame("lines_two_grids.csv"))
    assert "ECKEYUNYUWRA" not in set(rows["name"]) and len(rows[rows["name"] != ""]) == 4


def test_an_hours_cost_is_the_mean_of_twelve_intervals_with_missing_ones_as_zero():
    ends = pd.date_range("2024-01-02 00:05", periods=12, freq="5min").strftime("%m/%d/%Y %H:%M:%S")
    raw = pd.DataFrame({"GMTIntervalEnd": list(ends) + [ends[0], ends[1]], "Constraint Name": ["IDLE"] * 12 + ["A", "A"],
                        "Shadow Price": [0.0] * 12 + [-120.0, -60.0], "Monitored Facility": "LN X - Y", "Contingent Facility": "BASE"})
    h = sc.hourly_lines(sc.parse_lines(raw)).set_index("name")
    assert h.loc["A", "cost"] == -15.0
    assert h.loc["", "n"] == 12
    gap = sc.hourly_lines(sc.parse_lines(raw[raw["GMTIntervalEnd"] != ends[5]])).set_index("name")
    assert gap.loc["", "n"] == 11


@pytest.mark.parametrize("name,clean", [("LN  FT_CAL - RAUN ", "LN FT_CAL - RAUN"), ("LN RAUN - FT_CAL", "LN FT_CAL - RAUN"),
                                        ("Multi-Element Constraint", "Multi-Element Constraint")])
def test_one_spelling_for_a_line(name, clean):
    assert sc.facility(name) == clean


# --- prices and reserves --------------------------------------------------------------------

def test_monthly_prices_come_with_parts_and_energy_is_what_is_left():
    parts = sc.parse_parts_month(text("parts_month_202112.csv"))
    assert set(parts["zone"]) <= {"North Hub", "South Hub"}
    north = parts[parts["zone"] == "North Hub"].dropna()
    assert north["ts_utc"].min() == utc("2021-12-01 06:00")         # Central midnight, hour ending 7 on the GMT clock
    assert len(north) == 18
    assert north["energy"].iloc[0] == pytest.approx(13.7814 + 6.7054 + 1.4382)
    south = parts[parts["zone"] == "South Hub"].dropna()
    assert np.allclose(north["energy"], south["energy"], atol=0.01)      # one energy price for the whole grid


def test_highest_product_price_leaves_out_mileage():
    price = sc.parse_reserves(frame("reserves_2024.csv"))
    assert price["price"].iloc[0] == 25.2711 and price["ts_utc"].iloc[0] == utc("2024-01-01 06:00")
    old = pd.DataFrame({"GMTIntervalEnd": ["01/01/2021 06:05:00"], "Reserve Zone": [1], "RegUPService": [9.9289],
                        "RegDNService": [11.499], "RegUpMile": [19.28], "RegDNMile": [20.53], "Spin": [1.0], "Supp": [0.0]})
    assert sc.parse_reserves(old)["price"].iloc[0] == 11.499


def test_reserve_prices_of_the_western_grid_are_left_out():
    raw = frame("reserves_two_grids.csv")
    raw.loc[raw["BAA"] == "SWPW", "RegUPService"] = 999.0
    assert sc.parse_reserves(raw)["price"].max() < 999


# --- forecasts, outages, flows --------------------------------------------------------------

def test_a_later_posting_replaces_the_hour_that_was_under_way():
    """The file made just after 9:00 holds 25,872 for the hour ending at 10:00. The next day's says 26,504."""
    first, later = (sc.parse_load(text(f"load_202305{d}.csv")).set_index("ts_utc")["actual"] for d in (27, 28))
    at = utc("2023-05-27 14:00")
    assert (first[at], later[at]) == (25872, 26504)


def test_forecast_rows_carry_no_actual_for_hours_to_come():
    rows = sc.parse_load(text("load_20230527.csv")).set_index("ts_utc")
    assert rows.loc[utc("2023-05-27 16:00"), "forecast"] == 29476
    assert np.isnan(rows.loc[utc("2023-05-27 16:00"), "actual"])


def test_wind_and_solar_forecasts_are_added_and_blank_hours_stay_blank():
    rows = sc.parse_renewables(text("renewables_20230527.csv")).set_index("ts_utc")["forecast"]
    assert rows[utc("2023-05-27 18:00")] == pytest.approx(12336.890 + 202.540)
    assert np.isnan(rows[utc("2023-06-03 15:00")])


def test_outages_ignore_the_clock_change_the_file_ignores():
    fall = sc.parse_outages(text("outages_20231104.csv")).set_index("ts_utc")["out"]
    assert fall[utc("2023-11-05 04:00")] == 23974.310           # hour ending 12:00 a.m. Central daylight time
    assert not fall.index.duplicated().any()
    spring = sc.parse_outages(text("outages_20230311.csv"))
    assert spring["ts_utc"].is_unique and len(spring) == 28     # 29 rows, less the 2:00 a.m. that never happened


def test_generation_mix_hours_line_up_whichever_end_a_year_stamps():
    for year in (2020, 2023):
        hours = sc.parse_mix(text(f"mix_{year}.csv"))
        assert hours["ts_utc"].iloc[0] == utc(f"{year}-01-01 06:00")
    raw = frame("mix_2023.csv").iloc[:12]
    wind = raw[["Wind Market", "Wind Self", "Solar Market", "Solar Self"]].sum(axis=1).mean()
    assert sc.parse_mix(text("mix_2023.csv"))["renewables"].iloc[0] == pytest.approx(wind)


def test_a_purchase_from_a_neighbor_is_a_positive_import():
    rows = sc.parse_ties(text("ties_202104.csv"))
    raw = frame("ties_202104.csv")
    first = raw[raw["GMTTIME"].str[:13] == raw["GMTTIME"].iloc[0][:13]]["SPP_NSI"].mean()
    assert rows["imports"].iloc[0] == pytest.approx(-first)


def test_repriced_hours_come_from_the_file_names():
    names = ["RTBM-LMP-SL-202611102300-R1-RC3.csv", "RTBM-LMP-SL-202611102305-R1-RC3.csv", "SPP Repricing.pdf",
             "DA-LMP-SL-202611100100-R1-RC1.csv", "RTBM-LMP-SL-202511020130-R1-RC1.csv"]
    hours = sc.repriced(names)
    assert utc("2026-11-11 04:00") in hours and utc("2026-11-11 05:00") in hours     # 11:00 p.m. closes one hour, 11:05 opens the next
    assert utc("2025-11-02 06:00") in hours and utc("2025-11-02 07:00") in hours     # 1:30 a.m. happened twice
    assert len(hours) == 4


# --- what is asked for ----------------------------------------------------------------------

def test_the_file_list_follows_spps_own_names():
    inside, alone = sc.wanted(date(2026, 12, 27))
    assert inside[("lines", 2022)] == {"spp/lines/RTBM-BC-YEARLY-2022.csv.zip": "2022/RTBM-BC-YEARLY-2022.zip"}
    assert inside[("lines", 2023)] == {"spp/lines/RTBM-BC-YEARLY-2023.csv.zip": "2023/RTBM-BC-YEARLY-2023.csv.zip"}
    kept = {rel for _, rel in alone}
    assert {"spp/ties/TieFlows_Mar2026.csv", "spp/ties/TieFlows_SPP_Mar2026.csv", "spp/ties/TieFlows_SPP_Apr2026.csv",
            "spp/ties/TieFlows_SPP_Dec2026_through27.csv", "spp/mix/GenMix_2026_through1227.csv"} <= kept
    assert "spp/ties/TieFlows_SPP_Feb2026.csv" not in kept
    assert not any("SWPW" in rel for rel in kept)


# --- the western grid, and other changes of layout --------------------------------------------

def test_forecasts_and_outages_of_the_western_grid_are_left_out():
    load = sc.parse_load(text("load_two_grids.csv"))
    assert load["forecast"].tolist() == [53200, 53373, 38391, 36819]
    assert load["actual"].dropna().tolist() == [37762, 36417]
    green = sc.parse_renewables(text("renewables_two_grids.csv"))
    assert green["forecast"].round(2).tolist() == [7275.37, 6597.02]
    assert sc.parse_outages(text("outages_two_grids.csv"))["out"].tolist() == [8820.947, 8929.447]


def test_blank_rows_at_the_end_of_a_year_are_not_an_hour_of_no_wind():
    head = "GMT MKT Interval,Coal Market,Wind Market,Wind Self,Solar Market,Solar Self\n"
    full = "".join(f"2025-12-31T{h:02d}:{m:02d}:00Z,5,100,1,10,0\n" for h in (6, 7) for m in range(5, 60, 5))
    got = sc.parse_mix(head + full + "2026-01-01T05:55:00Z,,,,,\n2026-01-01T06:00:00Z,,,,,\n")
    assert got["ts_utc"].tolist() == [utc("2025-12-31 06:00"), utc("2025-12-31 07:00")]
    assert got["renewables"].tolist() == [111, 111]


def test_the_csv_is_found_behind_a_folder_entry():
    held = io.BytesIO()
    with zipfile.ZipFile(held, "w") as z:
        z.writestr("RTBM-BC-YEARLY-2022/", "")
        z.writestr("RTBM-BC-YEARLY-2022/RTBM-BC-YEARLY-2022.csv", "a,b\n1,2\n")
    assert sc.text_of(held.getvalue()) == "a,b\n1,2\n"


def test_line_costs_are_read_from_files_that_leave_out_the_seconds():
    raw = frame("lines_20261213_hour.csv").head(3)
    short = raw.assign(GMTIntervalEnd="12/14/2026 2:00")
    assert sc.parse_lines(short)["ts_utc"].unique().tolist() == [utc("2026-12-14 01:55")]


@pytest.mark.parametrize("name,day", [("2023/11/Capacity-Gen-Outage-20231104.csv", date(2023, 11, 4)),
                                      ("2023/05/27/OP-MTLF-202305270900.csv", date(2023, 5, 27)), ("20260818.csv", date(2026, 8, 18))])
def test_the_day_of_a_file_comes_from_its_own_name(name, day):
    assert causes_data._stamp(name) == day


def test_reserve_prices_are_read_under_capital_headers():
    raw = frame("reserves_2024.csv")
    loud = raw.rename(columns=str.upper).rename(columns={"RESERVE ZONE": "RESERVE_ZONE"})
    pd.testing.assert_frame_equal(sc.parse_reserves(loud), sc.parse_reserves(raw))


def test_a_blank_grid_column_means_there_was_only_one_grid():
    raw = frame("reserves_2024.csv")
    pd.testing.assert_frame_equal(sc.parse_reserves(raw.assign(BAA=np.nan)), sc.parse_reserves(raw))
