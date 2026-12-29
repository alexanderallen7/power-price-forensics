"""ERCOT's open files by year: the price every location shares, what ERCOT adds to it, and the price of reserves."""
import csv
import io
import zipfile
from pathlib import Path

import openpyxl
import pandas as pd
import pytest

from ppf.ingest import ercot_years as ey

FIX = Path(__file__).parent / "fixtures" / "ercot"
utc = lambda s: pd.Timestamp(s, tz="UTC")


def workbook(name: str, sheet: str, info: bool = False) -> bytes:
    """A trimmed sample as the zipped workbook ERCOT posts, with the rows it puts above the header."""
    book = openpyxl.Workbook()
    book.remove(book.active)
    if info:
        book.create_sheet("Report Info").append(["This report updates every week for the previous week"])
    page = book.create_sheet(sheet)
    with open(FIX / f"years_{name}.csv", encoding="utf-8", newline="") as f:
        for n, row in enumerate(csv.reader(f)):
            page.append([_typed(v) if n > 8 else (v or None) for v in row])
    inner, out = io.BytesIO(), io.BytesIO()
    book.save(inner)
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("book.xlsx", inner.getvalue())
    return out.getvalue()


def _typed(text: str):
    if text[:2] == "20" and text[4:5] == "-":
        return pd.Timestamp(text).to_pydatetime()
    try:
        return float(text)
    except ValueError:
        return text or None


# --- which files ----------------------------------------------------------------------------

def test_the_two_forms_of_2025_are_two_files():
    names = ey.names("system")
    assert names[0] == "RTM_ORDC_REL_DPLY_PRC_ADDR_RSRV_2020" and names[-1] == "HIST_RT_SCED_PRC_ADDR_2026"
    assert "RTM_ORDC_REL_DPLY_PRC_ADDR_RSRV_2025" in names and "HIST_RT_SCED_PRC_ADDR_2025" in names and len(names) == 8
    assert ey.names("reserve_prices") == ["HIST_15Min_RTM_MCPC_2025", "HIST_15Min_RTM_MCPC_2026"]


def test_a_file_is_found_in_the_list_by_its_whole_name():
    listed = {"ListDocsByRptTypeRes": {"DocumentList": [
        {"Document": {"FriendlyName": "HIST_RT_SCED_PRC_ADDR_2025", "DocID": 11}},
        {"Document": {"FriendlyName": "RTM_ORDC_REL_DPLY_PRC_ADDR_RSRV_2025", "DocID": 12}}]}}
    assert ey.documents(listed) == {"HIST_RT_SCED_PRC_ADDR_2025": "11", "RTM_ORDC_REL_DPLY_PRC_ADDR_RSRV_2025": "12"}


# --- the price every location shares ---------------------------------------------------------

def test_the_shared_price_of_each_run_with_the_repeated_hour_in_order():
    rows = ey.parse_system(workbook("system_2020", "Nov"))
    fall = rows[rows["run_utc"] > utc("2020-11-01")]
    assert fall["run_utc"].tolist() == [utc(s) for s in (
        "2020-11-01 05:50:15", "2020-11-01 05:55:16", "2020-11-01 06:00:19", "2020-11-01 06:05:16",
        "2020-11-01 07:00:20", "2020-11-01 07:05:18", "2020-11-01 08:00:18", "2020-11-01 08:05:14")]
    assert fall["energy"].iloc[0] == 20.5543 and fall["energy"].iloc[4] == 21.8702


def test_customers_called_on_are_the_load_resources_and_the_emergency_service_together():
    rows = ey.parse_system(workbook("system_2020", "Sep"))
    step = rows[rows["run_utc"] < utc("2020-10-01")]
    assert step["run_utc"].iloc[0] == utc("2020-09-01 20:25:16") and step["called_mw"].iloc[0] == 0.04
    assert (rows.loc[rows["run_utc"] > utc("2020-10-01"), "called_mw"] == 0).all()


def test_the_new_form_reads_the_same_and_its_page_about_the_report_is_passed_over():
    rows = ey.parse_system(workbook("system_2026", "Dec", info=True))
    assert len(rows) == 12 and rows["run_utc"].iloc[0] == utc("2026-12-24 23:00:19") and rows["energy"].iloc[0] == 24.3281
    assert rows["run_utc"].iloc[5] == utc("2026-12-24 23:25:18")         # 17:25:17.999 in the file


def test_a_file_in_another_shape_is_refused():
    with pytest.raises(ValueError, match="System Lamda"):
        ey.parse_system(workbook("adders_2026", "Dec"))


# --- what ERCOT adds -------------------------------------------------------------------------

def test_two_amounts_were_added_before_december_5_2025():
    rows = ey.parse_adders(workbook("adders_2020", "Jul")).set_index("ts_utc")
    assert rows.loc[utc("2020-07-30 21:00"), ["reserve", "reliability"]].tolist() == [0.05, 4.14]
    assert rows.loc[utc("2020-07-30 21:45"), ["reserve", "reliability"]].tolist() == [0.01, 8.02]


def test_the_repeated_hour_has_its_own_quarters():
    rows = ey.parse_adders(workbook("adders_2020", "Nov"))
    fall = rows[rows["ts_utc"] >= utc("2020-11-01")]["ts_utc"]
    assert fall.is_unique and len(fall) == 16 and fall.min() == utc("2020-11-01 05:00") and fall.max() == utc("2020-11-01 08:45")


def test_one_amount_is_added_since_then():
    rows = ey.parse_adders(workbook("adders_2026", "Dec", info=True))
    assert rows["ts_utc"].tolist() == [utc("2026-12-24 23:00") + pd.Timedelta(minutes=15 * n) for n in range(4)]
    assert (rows["reserve"] == 0).all() and (rows["reliability"] == 0).all()


def test_the_price_of_reserves_is_the_highest_of_the_five_products():
    rows = ey.parse_reserve_prices(workbook("reserve_prices_2026", "Dec", info=True))
    assert rows["price"].tolist() == [1.25, 0.92, 0.68, 0.67] and rows["ts_utc"].iloc[0] == utc("2026-12-24 23:00")


# --- runs to quarter hours -------------------------------------------------------------------

def test_a_run_counts_for_as_long_as_it_was_in_force():
    runs = pd.DataFrame({"run_utc": [utc("2021-01-01 00:00:00"), utc("2021-01-01 00:20:00"), utc("2021-01-01 00:25:00"), utc("2021-01-01 00:45:00")],
                         "energy": [10.0, 40.0, 100.0, 7.0]})
    out = ey.quarter_hours(runs).set_index("ts_utc")["energy"]
    assert out.index.tolist() == [utc("2021-01-01 00:00"), utc("2021-01-01 00:15"), utc("2021-01-01 00:30")]
    assert out.iloc[0] == 10.0                                           # the first run is still in force
    assert out.iloc[1] == pytest.approx((5 * 10 + 5 * 40 + 5 * 100) / 15)
    assert out.iloc[2] == 100.0


def test_a_quarter_hour_cut_off_by_the_first_or_last_run_is_left_out():
    runs = pd.DataFrame({"run_utc": [utc("2021-01-01 00:00:16"), utc("2021-01-01 00:15:14"), utc("2021-01-01 00:40:00")], "energy": [1.0, 2.0, 3.0]})
    assert ey.quarter_hours(runs)["ts_utc"].tolist() == [utc("2021-01-01 00:15")]


def test_every_column_is_averaged_and_a_run_without_a_figure_does_not_count():
    runs = pd.DataFrame({"run_utc": [utc("2021-01-01 00:00"), utc("2021-01-01 00:05"), utc("2021-01-01 00:15")],
                         "energy": [10.0, 40.0, 7.0], "reserve": [6.0, None, 1.0]})
    out = ey.quarter_hours(runs)
    assert len(out) == 1 and out["energy"].iloc[0] == pytest.approx(30.0) and out["reserve"].iloc[0] == 6.0


def test_a_missing_day_is_a_hole_and_not_one_long_run():
    """Runs come every five minutes. The longest real gap in the yearly files is 63 minutes."""
    runs = pd.DataFrame({"run_utc": [utc("2021-01-01 00:00"), utc("2021-01-01 00:15"), utc("2021-01-02 00:00"), utc("2021-01-02 00:15")],
                         "energy": [10.0, 40.0, 7.0, 8.0]})
    assert ey.quarter_hours(runs)["ts_utc"].tolist() == [utc("2021-01-01 00:00"), utc("2021-01-02 00:00")]
    slow = runs.assign(run_utc=[utc("2021-01-01 00:00"), utc("2021-01-01 01:03"), utc("2021-01-01 01:15"), utc("2021-01-01 01:20")])
    assert len(ey.quarter_hours(slow)) == 5
