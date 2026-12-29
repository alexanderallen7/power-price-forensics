"""Paths, market metadata and the thresholds fixed in docs/plan.md."""
from __future__ import annotations

import os
from datetime import date
from pathlib import Path

ROOT = Path(os.environ.get("PPF_ROOT", Path(__file__).resolve().parents[2]))
DATA = Path(os.environ.get("PPF_DATA", ROOT / "data"))
RAW = DATA / "raw"
LAKE = DATA / "lake"
QUALITY = DATA / "quality"
DERIVED = DATA / "derived"
RESULTS_JSON = ROOT / "results" / "results.json"
LIVE_JSON = ROOT / "results" / "live.json"      # numbers the daily job recomputes
RESULTS_MD = ROOT / "RESULTS.md"
SITE_SRC = ROOT / "site"
SITE_OUT = ROOT / "_site"
FIGURES = ROOT / "docs" / "figures"
NOTES = ROOT / "notes"

# Study window. December 2020 is warm-up for trailing baselines and is never reported.
START = date(2021, 1, 1)
END = date(2025, 12, 31)
WARMUP_START = date(2020, 12, 1)

# Spike rule S1 / H1 (docs/plan.md, Q1).
SPIKE_FLOOR = 200.0
SPIKE_MULT = 3.0
BASELINE_DAYS = 30
BASELINE_MIN_DAYS = 15
EVENT_GAP_MIN = 15
SEVERITY_TIERS = (500.0, 1000.0)
R2_PERCENTILE = 99.0

# Data quality (docs/plan.md, Q5).
MISSING_FLAG = 12
EXTREME_PRICE = 1000.0
ENERGY_TOLERANCE = 0.03
HOURLY_RECON_TOLERANCE = 1.0

# Convergence (docs/plan.md, Q4).
HAC_LAGS = 7
FDR_ALPHA = 0.05
DA_ELEVATED_PCTL = 90.0

NYISO_TZ = "America/New_York"

# name in NYISO files -> letter, label, load center used for weather (city, lat, lon)
NYISO_ZONES = {
    "WEST": ("A", "West", "Buffalo", 42.89, -78.88),
    "GENESE": ("B", "Genesee", "Rochester", 43.16, -77.61),
    "CENTRL": ("C", "Central", "Syracuse", 43.05, -76.15),
    "NORTH": ("D", "North", "Plattsburgh", 44.70, -73.45),
    "MHK VL": ("E", "Mohawk Valley", "Utica", 43.10, -75.23),
    "CAPITL": ("F", "Capital", "Albany", 42.65, -73.76),
    "HUD VL": ("G", "Hudson Valley", "Poughkeepsie", 41.70, -73.92),
    "MILLWD": ("H", "Millwood", "Mount Kisco", 41.20, -73.73),
    "DUNWOD": ("I", "Dunwoodie", "Yonkers", 40.93, -73.90),
    "N.Y.C.": ("J", "New York City", "New York City", 40.71, -74.01),
    "LONGIL": ("K", "Long Island", "Hicksville", 40.77, -73.53),
}
NYISO_ZONE_ORDER = sorted(NYISO_ZONES, key=lambda z: NYISO_ZONES[z][0])
NYISO_PROXIES = ("H Q", "NPX", "O H", "PJM")
NYISO_FUELS = (
    "Dual Fuel", "Hydro", "Natural Gas", "Nuclear",
    "Other Fossil Fuels", "Other Renewables", "Wind",
)


def zone_label(zone: str) -> str:
    return NYISO_ZONES[zone][1]


def zone_letter(zone: str) -> str:
    return NYISO_ZONES[zone][0]
