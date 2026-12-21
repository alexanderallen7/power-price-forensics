"""The seven markets and the locations compared in Phase 2 (docs/plan.md, Q6).

Each location has the name its source uses, a short label, a kind (hub or zone) and a point for
the map. Zones sit at a main city in the zone. Hubs are groups of buses with no single place, so
their points were put by hand near the middle of the area each hub covers.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import config


@dataclass(frozen=True)
class Location:
    key: str      # name in the source files and in the store
    label: str
    kind: str     # "hub" or "zone"
    lat: float
    lon: float


@dataclass(frozen=True)
class Market:
    key: str
    name: str
    region: str
    tz: str
    clock: str
    reference: str
    locations: tuple[Location, ...]

    def location(self, key: str) -> Location:
        return next(loc for loc in self.locations if loc.key == key)

    @property
    def keys(self) -> list[str]:
        return [loc.key for loc in self.locations]


def _locs(kind: str, rows: list[tuple]) -> tuple[Location, ...]:
    return tuple(Location(key, label, kind, lat, lon) for key, label, lat, lon in rows)


_NYISO = tuple(Location(z, config.NYISO_ZONES[z][1], "zone", config.NYISO_ZONES[z][3], config.NYISO_ZONES[z][4])
               for z in config.NYISO_ZONE_ORDER)

_ERCOT = _locs("hub", [
    ("HB_NORTH", "North Hub", 32.35, -97.35),
    ("HB_HOUSTON", "Houston Hub", 29.45, -95.05),
    ("HB_SOUTH", "South Hub", 28.70, -98.20),
    ("HB_WEST", "West Hub", 31.46, -100.44),
    ("HB_PAN", "Panhandle Hub", 35.20, -101.83),
]) + _locs("zone", [
    ("LZ_NORTH", "North zone", 32.78, -96.80),
    ("LZ_HOUSTON", "Houston zone", 29.76, -95.37),
    ("LZ_SOUTH", "South zone", 27.80, -97.40),
    ("LZ_WEST", "West zone", 32.00, -102.08),
    ("LZ_AEN", "Austin Energy", 30.27, -97.74),
    ("LZ_CPS", "CPS Energy (San Antonio)", 29.42, -98.49),
    ("LZ_LCRA", "LCRA", 30.58, -98.27),
    ("LZ_RAYBN", "Rayburn", 32.93, -96.46),
])

_PJM = _locs("hub", [
    ("Western Hub", "Western Hub", 39.90, -78.00),
    ("Eastern Hub", "Eastern Hub", 38.90, -75.30),
    ("New Jersey Hub", "New Jersey Hub", 40.20, -74.60),
    ("Dominion Hub", "Dominion Hub", 37.90, -78.30),
    ("American Electric Power Co., Inc - Dayton", "AEP-Dayton Hub", 39.90, -83.80),
    ("AEP GEN HUB", "AEP Gen Hub", 38.90, -82.10),
    ("ATSI GEN HUB", "ATSI Gen Hub", 40.90, -80.80),
    ("Chicago Hub", "Chicago Hub", 41.90, -88.10),
    ("CHICAGO GEN HUB", "Chicago Gen Hub", 41.40, -88.30),
    ("North Illinois Hub", "Northern Illinois Hub", 42.10, -89.00),
    ("Ohio Hub", "Ohio Hub", 40.40, -82.60),
    ("WEST INT HUB", "West Interface Hub", 39.30, -80.30),
]) + _locs("zone", [
    ("Allegheny Power System", "Allegheny Power", 39.63, -79.96),
    ("American Electric Power Co., Inc", "AEP", 39.96, -83.00),
    ("American Transmission Systems, Inc", "ATSI", 41.08, -81.52),
    ("Atlantic Electric Company", "Atlantic City Electric", 39.36, -74.42),
    ("Baltimore Gas and Electric Company", "BGE", 39.29, -76.61),
    ("ComEd", "ComEd", 41.88, -87.63),
    ("Dayton Power and Light Company", "Dayton", 39.76, -84.19),
    ("Delmarva Power and Light", "Delmarva", 39.16, -75.52),
    ("Dominion Energy", "Dominion", 37.54, -77.44),
    ("Duke Energy Ohio/Kentucky", "Duke Ohio/Kentucky", 39.10, -84.51),
    ("Duquesne Light", "Duquesne", 40.44, -79.99),
    ("East Kentucky Power Coop", "East Kentucky", 37.99, -84.18),
    ("Jersey Central Power and Light Company", "Jersey Central", 40.80, -74.48),
    ("Metropolitan Edison Company", "Met-Ed", 40.34, -75.93),
    ("Ohio Valley Electric", "Ohio Valley Electric", 39.07, -83.01),
    ("PECO Energy", "PECO", 39.95, -75.17),
    ("PPL Electric Utilities", "PPL", 40.60, -75.47),
    ("Pennsylvania Electric", "Penelec", 40.52, -78.39),
    ("Potomac Electric Power", "Pepco", 38.91, -77.04),
    ("Public Service Electric and Gas Company", "PSE&G", 40.74, -74.17),
    ("Rockland Electric Company", "Rockland Electric", 41.09, -74.14),
])

_MISO = _locs("hub", [
    ("Indiana Hub", "Indiana Hub", 39.77, -86.16),
    ("Illinois Hub", "Illinois Hub", 39.80, -89.64),
    ("Michigan Hub", "Michigan Hub", 42.73, -84.56),
    ("Minnesota Hub", "Minnesota Hub", 44.98, -93.27),
    ("Arkansas Hub", "Arkansas Hub", 34.75, -92.29),
    ("Louisiana Hub", "Louisiana Hub", 30.45, -91.19),
    ("Mississippi Hub", "Mississippi Hub", 32.30, -90.18),
    ("Texas Hub", "Texas Hub", 30.08, -94.13),
])

_SPP = _locs("hub", [
    ("South Hub", "South Hub", 35.47, -97.52),
    ("North Hub", "North Hub", 40.81, -96.70),
])

_CAISO = _locs("hub", [
    ("SP-15", "SP-15", 34.05, -118.24),
    ("NP-15", "NP-15", 38.58, -121.49),
    ("ZP-26", "ZP-26", 35.28, -120.66),
])

_ISONE = _locs("hub", [
    ("Internal Hub", "Internal Hub", 42.27, -71.95),
]) + _locs("zone", [
    ("Connecticut", "Connecticut", 41.76, -72.67),
    ("Maine", "Maine", 43.66, -70.26),
    ("New Hampshire", "New Hampshire", 42.99, -71.46),
    ("Northeast Massachusetts", "Northeast Massachusetts", 42.36, -71.06),
    ("Rhode Island", "Rhode Island", 41.82, -71.41),
    ("Southeast Massachusetts", "Southeast Massachusetts", 41.64, -70.93),
    ("Vermont", "Vermont", 44.48, -73.21),
    ("Western/Central Massachusetts", "Western/Central Massachusetts", 42.10, -72.59),
])

MARKETS: dict[str, Market] = {m.key: m for m in [
    Market("nyiso", "NYISO", "New York", "America/New_York", "Eastern", "HUD VL", _NYISO),
    Market("ercot", "ERCOT", "Texas", "America/Chicago", "Central", "HB_NORTH", _ERCOT),
    Market("pjm", "PJM", "Mid-Atlantic and Ohio Valley", "America/New_York", "Eastern", "Western Hub", _PJM),
    Market("miso", "MISO", "Midwest and Gulf South", "Etc/GMT+5", "Eastern Standard", "Indiana Hub", _MISO),
    Market("spp", "SPP", "Great Plains", "America/Chicago", "Central", "South Hub", _SPP),
    Market("caiso", "CAISO", "California", "America/Los_Angeles", "Pacific", "SP-15", _CAISO),
    Market("isone", "ISO-NE", "New England", "America/New_York", "Eastern", "Internal Hub", _ISONE),
]}
ORDER = list(MARKETS)

# Averages a source publishes next to its locations. Kept in the store, left out of the study.
AGGREGATES = {"pjm": ("PJM Total",), "ercot": ("HB_BUSAVG", "HB_HUBAVG")}


def label(market: str, key: str) -> str:
    return MARKETS[market].location(key).label
