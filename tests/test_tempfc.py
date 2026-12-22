"""Open-Meteo's archive of past GFS forecasts: 2 m temperature as forecast 48 hours ahead."""
from __future__ import annotations

import pandas as pd
import pytest

from ppf import markets
from ppf.ingest import tempfc

PAYLOAD = {
    "hourly_units": {"time": "iso8601", "temperature_2m_previous_day2": "°F"},
    "hourly": {"time": ["2021-03-25T00:00", "2021-03-25T01:00", "2021-03-25T02:00"],
               "temperature_2m_previous_day2": [None, 41.5, 40.9]},
}


def test_a_reply_becomes_one_row_per_hour_with_missing_values_kept_out():
    got = tempfc.parse(PAYLOAD, "nyiso", "New York City")
    assert list(got.columns) == ["market", "city", "ts_utc", "temp_f"]
    assert len(got) == 2 and got["temp_f"].tolist() == [41.5, 40.9]
    assert got["ts_utc"].iloc[0] == pd.Timestamp("2021-03-25 01:00", tz="UTC")


def test_a_reply_in_another_unit_is_refused():
    bad = {**PAYLOAD, "hourly_units": {"temperature_2m_previous_day2": "°C"}}
    with pytest.raises(ValueError):
        tempfc.parse(bad, "nyiso", "New York City")


def test_the_request_names_the_model_and_the_two_day_old_forecast():
    url = tempfc.request_url(40.71, -74.01, "2022-01-01", "2022-12-31")
    assert "temperature_2m_previous_day2" in url and "models=gfs_global" in url
    assert "start_date=2022-01-01" in url and "end_date=2022-12-31" in url and "timezone=GMT" in url


def test_a_value_is_public_six_hours_after_the_newest_run_at_least_two_days_older():
    stamps = pd.DatetimeIndex(["2022-07-10 03:00", "2022-07-10 06:00", "2022-07-10 11:59"], tz="UTC")
    got = tempfc.public_at(stamps)
    # 03:00 two days back is 03:00 on the 8th: the run that started at 00:00, out by 06:00
    assert got[0] == pd.Timestamp("2022-07-08 06:00", tz="UTC")
    assert got[1] == pd.Timestamp("2022-07-08 12:00", tz="UTC")
    assert got[2] == pd.Timestamp("2022-07-08 12:00", tz="UTC")


def test_every_market_has_three_cities():
    assert set(tempfc.CITIES) == set(markets.ORDER)
    assert all(len(cities) == 3 for cities in tempfc.CITIES.values())


def test_the_years_asked_for_start_where_the_archive_does():
    spans = tempfc.spans(pd.Timestamp("2021-01-01").date(), pd.Timestamp("2022-11-30").date())
    assert spans == [("2021-03-25", "2021-12-31"), ("2022-01-01", "2022-11-30")]
