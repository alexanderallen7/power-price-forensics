"""The market and location lists match what docs/plan.md fixed for Q6."""
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from ppf import markets

COUNTS = {  # market: (hubs, zones), as written in the plan
    "nyiso": (0, 11), "ercot": (5, 8), "pjm": (12, 21), "miso": (8, 0),
    "spp": (2, 0), "caiso": (3, 0), "isone": (1, 8),
}
REFERENCE = {"nyiso": "Hudson Valley", "ercot": "North Hub", "pjm": "Western Hub", "miso": "Indiana Hub",
             "spp": "South Hub", "caiso": "SP-15", "isone": "Internal Hub"}


def test_seven_markets():
    assert set(markets.MARKETS) == set(COUNTS)
    assert markets.ORDER[0] == "nyiso"


@pytest.mark.parametrize("key", list(COUNTS))
def test_location_counts_match_the_plan(key):
    m = markets.MARKETS[key]
    hubs = sum(loc.kind == "hub" for loc in m.locations)
    zones = sum(loc.kind == "zone" for loc in m.locations)
    assert (hubs, zones) == COUNTS[key]
    assert len(set(m.keys)) == len(m.keys)
    assert len({loc.label for loc in m.locations}) == len(m.locations)


@pytest.mark.parametrize("key", list(COUNTS))
def test_reference_location_is_one_of_the_markets_locations(key):
    m = markets.MARKETS[key]
    assert m.reference in m.keys
    assert markets.label(key, m.reference) == REFERENCE[key]


def test_published_averages_are_not_locations():
    for key, names in markets.AGGREGATES.items():
        assert not set(names) & set(markets.MARKETS[key].keys)


def test_every_point_is_inside_the_lower_48_states():
    for m in markets.MARKETS.values():
        for loc in m.locations:
            assert 25 < loc.lat < 49.5, loc
            assert -125 < loc.lon < -66, loc


def test_miso_clock_has_no_daylight_time_and_others_do():
    summer, winter = pd.Timestamp("2022-07-01 12:00"), pd.Timestamp("2022-01-01 12:00")
    for key, m in markets.MARKETS.items():
        zone = ZoneInfo(m.tz)
        shift = summer.tz_localize(zone).utcoffset() != winter.tz_localize(zone).utcoffset()
        assert shift == (key != "miso"), key
    assert pd.Timestamp("2022-07-01 12:00", tz=markets.MARKETS["miso"].tz).utcoffset() == pd.Timedelta(hours=-5)
