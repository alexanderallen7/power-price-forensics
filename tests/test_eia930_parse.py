"""Form EIA-930 six-month files: hourly demand and the day-ahead demand forecast."""
from __future__ import annotations

import pandas as pd
import pytest

from ppf.ingest import eia930

HEADER = ('"Balancing Authority","Data Date","Hour Number","Local Time at End of Hour","UTC Time at End of Hour",'
          '"Demand Forecast (MW)","Demand (MW)","Net Generation (MW)","Region"')
ROWS = [
    'CISO,01/01/2021,1,01/01/2021 1:00:00 AM,01/01/2021 9:00:00 AM,21433,21464,10679,CAL',
    'CISO,01/01/2021,2,01/01/2021 2:00:00 AM,01/01/2021 10:00:00 AM,20637,20595,10525,CAL',
    'ERCO,01/01/2021,1,01/01/2021 1:00:00 AM,01/01/2021 7:00:00 AM,"40,120","39,876",38000,TEX',
    'ERCO,01/01/2021,2,01/01/2021 2:00:00 AM,01/01/2021 8:00:00 AM,,0,38000,TEX',
    'ERCO,01/01/2021,3,01/01/2021 3:00:00 AM,01/01/2021 9:00:00 AM,39000,-5,38000,TEX',
    'AECI,01/01/2021,1,01/01/2021 1:00:00 AM,01/01/2021 7:00:00 AM,2500,2480,2400,MIDW',
]


def parsed(rows=ROWS) -> pd.DataFrame:
    return eia930.parse("\n".join([HEADER] + rows) + "\n")


def test_each_row_is_stamped_with_the_start_of_its_hour():
    got = parsed()
    first = got[(got["ba"] == "CISO")].iloc[0]
    assert first["ts_utc"] == pd.Timestamp("2021-01-01 08:00", tz="UTC")
    assert first["demand_mw"] == 21464.0 and first["forecast_mw"] == 21433.0


def test_only_the_seven_markets_authorities_are_kept():
    assert set(parsed()["ba"]) == {"CISO", "ERCO"}
    assert set(eia930.AUTHORITY.values()) == {"NYIS", "ERCO", "PJM", "MISO", "SWPP", "CISO", "ISNE"}


def test_numbers_written_with_commas_are_read():
    got = parsed()
    row = got[(got["ba"] == "ERCO") & (got["ts_utc"] == pd.Timestamp("2021-01-01 06:00", tz="UTC"))].iloc[0]
    assert row["demand_mw"] == 39876.0 and row["forecast_mw"] == 40120.0


def test_blank_and_non_positive_values_are_missing():
    got = parsed().set_index(["ba", "ts_utc"])
    zero = got.loc[("ERCO", pd.Timestamp("2021-01-01 07:00", tz="UTC"))]
    assert pd.isna(zero["demand_mw"]) and pd.isna(zero["forecast_mw"])
    negative = got.loc[("ERCO", pd.Timestamp("2021-01-01 08:00", tz="UTC"))]
    assert pd.isna(negative["demand_mw"]) and negative["forecast_mw"] == 39000.0


def test_a_repeated_hour_keeps_its_last_row():
    again = 'CISO,01/01/2021,1,01/01/2021 1:00:00 AM,01/01/2021 9:00:00 AM,21433,21999,10679,CAL'
    got = parsed(ROWS + [again])
    rows = got[(got["ba"] == "CISO") & (got["ts_utc"] == pd.Timestamp("2021-01-01 08:00", tz="UTC"))]
    assert len(rows) == 1 and rows.iloc[0]["demand_mw"] == 21999.0


def test_a_file_without_the_expected_columns_is_refused():
    with pytest.raises(ValueError):
        eia930.parse('"Balancing Authority","Something"\nCISO,1\n')


def test_the_files_cover_every_half_year_asked_for():
    names = [s.raw for s in eia930.sources(2020, 2021, first_half=2)]
    assert names == ["eia930/EIA930_BALANCE_2020_Jul_Dec.csv", "eia930/EIA930_BALANCE_2021_Jan_Jun.csv",
                     "eia930/EIA930_BALANCE_2021_Jul_Dec.csv"]


def test_a_value_no_grid_has_ever_served_is_missing():
    rows = ['PJM,01/01/2021,1,01/01/2021 1:00:00 AM,01/01/2021 6:00:00 AM,90000,2147480000,1,MIDA',
            'PJM,01/01/2021,2,01/01/2021 2:00:00 AM,01/01/2021 7:00:00 AM,90000,165000,1,MIDA']
    got = parsed(rows)
    assert pd.isna(got["demand_mw"].iloc[0]) and got["forecast_mw"].iloc[0] == 90000.0
    assert got["demand_mw"].iloc[1] == 165000.0
    assert eia930.MOST_MW == 250_000
