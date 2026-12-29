"""Texas's prices split into what every location pays and the rest, and the hourly inputs of its checks."""
import hashlib
import json

import numpy as np
import pandas as pd
import pytest

from ppf import causes_data, checks
from ppf.ingest import eia930

utc = lambda s: pd.Timestamp(s, tz="UTC")
quarters = lambda s, n: pd.date_range(utc(s), periods=n, freq="15min").as_unit("ns")


# --- the split -------------------------------------------------------------------------------

def test_the_shared_price_is_the_system_price_and_both_amounts_ercot_adds():
    system = pd.DataFrame({"run_utc": quarters("2021-01-01 00:00", 3), "energy": [20.0, 30.0, 0.0]})
    adders = pd.DataFrame({"ts_utc": quarters("2021-01-01 00:00", 2), "reserve": [1.5, 0.0], "reliability": [0.5, 100.0]})
    got = causes_data.ercot_shared(system, adders)
    assert got["shared"].tolist() == [22.0, 130.0]


def test_a_quarter_hour_without_its_adders_is_left_out():
    system = pd.DataFrame({"run_utc": quarters("2021-01-01 00:00", 3), "energy": [20.0, 30.0, 0.0]})
    adders = pd.DataFrame({"ts_utc": quarters("2021-01-01 00:15", 1), "reserve": [0.0], "reliability": [0.0]})
    assert causes_data.ercot_shared(system, adders)["ts_utc"].tolist() == [utc("2021-01-01 00:15")]


def prices(zone: str, start: str, values) -> pd.DataFrame:
    return pd.DataFrame({"zone": zone, "ts_utc": quarters(start, len(values)), "price": values})


def test_an_hour_is_the_mean_of_its_quarters_and_what_is_not_shared_is_local():
    shared = pd.DataFrame({"ts_utc": quarters("2021-01-01 00:00", 4), "shared": [10.0, 20.0, 30.0, 40.0]})
    got = causes_data.ercot_hours(prices("LZ_WEST", "2021-01-01 00:00", [110.0, 20.0, 30.0, 36.0]), shared)
    row = got.iloc[0]
    assert len(got) == 1 and row["price"] == 49.0 and row["shared"] == 25.0 and row["congestion"] == 24.0
    assert row["energy"] == row["shared"] and row["losses"] == 0
    assert got.columns.tolist() == ["zone", "ts_utc", "price", "energy", "losses", "shared", "congestion"]


def test_an_hour_needs_two_of_its_four_quarters_with_both_figures():
    shared = pd.DataFrame({"ts_utc": quarters("2021-01-01 00:30", 3), "shared": [30.0, 40.0, 50.0]})
    got = causes_data.ercot_hours(prices("HB_WEST", "2021-01-01 00:00", [500.0, 500.0, 30.0, 40.0, 50.0, 50.0]), shared)
    assert got["ts_utc"].tolist() == [utc("2021-01-01 00:00")]           # 01:00 has only one quarter with both
    assert got.iloc[0]["price"] == 35.0 and got.iloc[0]["congestion"] == 0      # the two quarters without a shared price do not count


# --- the checks ------------------------------------------------------------------------------

def test_a_call_on_customers_counts_from_100_megawatts():
    system = pd.DataFrame({"run_utc": quarters("2021-06-14 20:00", 3), "energy": 50.0, "called_mw": [12.2, 99.9, 100.0]})
    steps = causes_data.ercot_steps(system)
    assert steps["ts_utc"].tolist() == [utc("2021-06-14 20:30")] and steps["kind"].tolist() == ["demand response"]
    assert steps["end_utc"].tolist() == [utc("2021-06-14 20:35")]                      # no later run says when it ended


def test_one_call_is_one_entry_until_the_run_that_ends_it():
    """Each dispatch run has its own row. Runs with no more than an hour between them are the same call."""
    system = pd.DataFrame({"run_utc": quarters("2021-06-14 20:00", 14), "energy": 50.0,
                           "called_mw": [0, 300, 250, 0, 0, 900, 0, 0, 0, 0, 0, 0, 150, 0]})
    steps = causes_data.ercot_steps(system.sample(frac=1, random_state=0))
    assert list(zip(steps["ts_utc"], steps["end_utc"], steps["message"])) == [
        (utc("2021-06-14 20:15"), utc("2021-06-14 21:30"), "900 MW at most"), (utc("2021-06-14 23:00"), utc("2021-06-14 23:15"), "150 MW at most")]


def test_the_price_of_reserves_changes_what_it_is_on_december_5_2025():
    adders = pd.DataFrame({"ts_utc": quarters("2025-12-05 05:00", 8), "reserve": [2.0, 4.0, 2.0, 4.0, 0, 0, 0, 0], "reliability": 1.0})
    bought = pd.DataFrame({"ts_utc": quarters("2025-12-05 06:00", 4), "price": [10.0, 20.0, 30.0, 40.0]})
    got = causes_data.ercot_reserve(adders, bought)
    assert got.to_dict() == {utc("2025-12-05 05:00"): 3.0, utc("2025-12-05 06:00"): 25.0}       # midnight in Texas is 06:00 UTC


def test_what_ercot_added_is_kept_by_hour_and_its_charge_for_reserves_ends_on_december_5_2025():
    adders = pd.DataFrame({"ts_utc": quarters("2025-12-05 05:00", 8), "reserve": [2.0, 4.0, 2.0, 4.0, 0, 0, 0, 0], "reliability": [1.0] * 4 + [8.0, 0, 0, 0]})
    got = causes_data.ercot_added(adders).set_index("ts_utc")
    assert got["reliability"].tolist() == [1.0, 2.0] and got["reserve"].iloc[0] == 3.0
    assert np.isnan(got["reserve"].iloc[1])                              # there is no such charge any more, which is not a charge of zero


def test_a_level_is_never_set_against_days_on_the_other_side_of_a_change():
    hours = pd.date_range("2025-11-01", "2026-02-01", freq="h", tz="America/Chicago").tz_convert("UTC").as_unit("ns")
    changed = pd.Timestamp("2025-12-05")
    before = hours < changed.tz_localize("America/Chicago").tz_convert("UTC")
    table = pd.DataFrame({"ts_utc": hours, "reserve": np.where(before, 1.0, 50.0)})
    plain, split = checks.Conditions("ercot", table), checks.Conditions("ercot", table, changed={"reserve": changed})
    soon, later = utc("2025-12-06 18:00"), utc("2025-12-30 18:00")
    assert plain.seen("reserves", soon) is True                          # set against the old figure, everything looks high
    assert split.seen("reserves", soon) is None                          # one day of the new one is too little to say
    assert split.seen("reserves", later) is False
    assert split.seen("reserves", utc("2025-12-03 18:00")) is False      # and the last days of the old one look back as before


def test_federal_interchange_is_power_out_so_imports_are_its_opposite():
    text = ("Balancing Authority,UTC Time at End of Hour,Total Interchange (MW)\n"
            'ERCO,07/01/2021 1:00:00 AM,"-1,062"\nERCO,07/01/2021 2:00:00 AM,0\nERCO,07/01/2021 3:00:00 AM,\nCISO,07/01/2021 1:00:00 AM,-7000\n')
    got = eia930.parse_imports(text, "ERCO")
    assert got.to_dict() == {utc("2021-07-01 00:00"): 1062.0, utc("2021-07-01 01:00"): 0.0}


def test_texas_has_four_checks():
    assert checks.PUBLISHED["ercot"] == ("reserves", "demand", "imports", "log")


# --- how good the split is --------------------------------------------------------------------

def test_the_split_is_checked_where_every_location_paid_the_same():
    """Nothing local is in a price that is the same everywhere, so whatever the split leaves there is its error."""
    at = quarters("2021-06-01 00:00", 3)
    rows = pd.concat([pd.DataFrame({"zone": z, "ts_utc": at, "price": p}) for z, p in
                      (("HB_WEST", [30.0, 40.0, 50.0]), ("LZ_WEST", [30.01, 40.0, 90.0]))], ignore_index=True)
    shared = pd.DataFrame({"ts_utc": at, "shared": [30.0, 43.0, 50.0]})
    got = causes_data.level_quarters(rows, shared, places=2)
    assert got["ts_utc"].tolist() == [at[0], at[1]]                      # at the third the two prices differ, so it says nothing
    assert got["left"].round(4).tolist() == [0.01, 3.0]


def test_a_quarter_hour_missing_a_location_is_not_called_level():
    at = quarters("2021-06-01 00:00", 1)
    rows = pd.DataFrame({"zone": ["HB_WEST"], "ts_utc": at, "price": [30.0]})
    assert causes_data.level_quarters(rows, pd.DataFrame({"ts_utc": at, "shared": [30.0]}), places=2).empty


# --- the runs the daily job saves ---------------------------------------------------------------

def saved_runs(start: str, n: int, **change) -> pd.DataFrame:
    """Dispatch runs as the store keeps them. The price at a location has no adder in it."""
    at = pd.date_range(utc(start), periods=n, freq="5min").as_unit("ns")
    return pd.DataFrame({"run_utc": at, "energy": 20.0, "adder": 0.0, "reserve": 4.0, "HB_WEST": 20.0, "LZ_WEST": 26.0}).assign(**change)


def test_saved_runs_make_the_same_parts_as_the_yearly_files():
    parts, reserve = causes_data.ercot_run_hours(saved_runs("2026-12-23 06:00", 25, adder=1.5))
    west = parts[parts["zone"] == "LZ_WEST"].iloc[0]
    assert len(parts) == 4 and west["price"] == 27.5 and west["shared"] == 21.5 and west["congestion"] == 6.0      # two hours at two places
    assert parts.loc[parts["zone"] == "HB_WEST", "congestion"].eq(0).all()
    assert reserve.to_dict() == {utc("2026-12-23 06:00"): 4.0, utc("2026-12-23 07:00"): 4.0}


# --- the study's own hours --------------------------------------------------------------------

def test_yearly_files_already_parsed_are_left_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(causes_data.config, "RAW", tmp_path / "raw")
    monkeypatch.setattr(causes_data.config, "LAKE", tmp_path / "lake")
    monkeypatch.setattr(causes_data, "ercot_jobs", lambda: [("system", ("ercot/system/a.zip",))])
    (tmp_path / "raw/ercot/system").mkdir(parents=True)
    (tmp_path / "raw/ercot/system/a.zip").write_bytes(b"as it was")
    causes_data.store.write_partition("ercot", "system", 2021, 1, pd.DataFrame({"energy": [1.0]}), tmp_path / "lake")
    (tmp_path / "lake/causes_manifest.json").write_text(json.dumps({"ercot/system": hashlib.sha256(b"as it was").hexdigest()}))
    said = []
    causes_data.parse_ercot(workers=1, log=said.append)
    assert said == ["ercot: 0 yearly files to parse"]


def test_hours_the_study_holds_at_the_wrong_time_are_listed():
    """Its real-time prices for a day of 2026 were counted from midnight, so a skipped row moved every later one."""
    right = prices("HB_WEST", "2026-06-04 20:00", [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0])
    held = pd.DataFrame({"zone": "HB_WEST", "ts_utc": [utc("2026-06-04 20:00"), utc("2026-06-04 21:00")], "rt": [25.004, 70.0]})
    got = causes_data.misdated(right, held)
    assert got.to_dict("records") == [{"zone": "HB_WEST", "ts_utc": utc("2026-06-04 21:00"), "stored": 70.0, "price": 65.0}]
