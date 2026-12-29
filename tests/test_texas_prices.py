"""Texas's prices split into what every location pays and the rest, and the hourly inputs of its checks."""
import hashlib
import io
import json
import zipfile

import numpy as np
import pandas as pd
import pytest

from ppf import causes_data, checks
from ppf.ingest import daily, eia930, ercot_past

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


def test_texas_has_six_checks():
    assert checks.PUBLISHED["ercot"] == ("reserves", "demand", "renewables", "plants", "imports", "log")
    assert checks.SAME_HOUR["ercot"] == ("renewables",)


def test_wind_and_solar_are_short_when_they_could_have_made_less_than_was_forecast():
    """What was held back behind a full line does not count as a shortfall, so what ran is not used."""
    at = pd.date_range("2025-06-01 06:00", periods=3, freq="h", tz="UTC")
    wind = pd.DataFrame({"ts_utc": at, "wind": [9000.0, 5000.0, 1.0], "wind_could": [10000.0, 5000.0, np.nan], "wind_forecast": [9500.0, 8000.0, 7000.0]})
    solar = pd.DataFrame({"ts_utc": at, "solar": [100.0, 0.0, 0.0], "solar_could": [100.0, 0.0, 0.0], "solar_forecast": [50.0, 10.0, 0.0]})
    got = causes_data.ercot_miss(wind, solar)
    assert got.tolist()[:2] == [550.0, -3010.0] and np.isnan(got.iloc[2])                 # no figure for the hour, so no check


def test_an_hours_forecast_and_what_ran_are_put_together_from_two_months_files(tmp_path, monkeypatch):
    """The forecast for the first of a month was posted the day before, so it is in the file of the month before."""
    hour = pd.Timestamp("2021-03-01 06:00", tz="UTC")
    row = lambda **have: pd.DataFrame({"ts_utc": [hour], "wind": [np.nan], "wind_could": [np.nan], "wind_forecast": [np.nan]}).assign(**have)        # noqa: E731
    files = {"feb.zip": row(wind_forecast=900.0), "mar.zip": row(wind=700.0, wind_could=800.0)}
    monkeypatch.setattr(causes_data.config, "LAKE", tmp_path / "lake")
    monkeypatch.setattr(causes_data.config, "RAW", tmp_path / "raw")
    (tmp_path / "raw").mkdir(), (tmp_path / "lake").mkdir()
    for name in files:
        (tmp_path / "raw" / name).write_bytes(name.encode())
    monkeypatch.setattr(causes_data, "ercot_jobs", lambda: [("wind", tuple(files))])
    monkeypatch.setattr(causes_data, "_read_ercot", lambda job: files[job[1]])
    causes_data.parse_ercot_years(workers=1, log=lambda *a: None)
    got = causes_data.store.read("ercot", "wind")
    assert got[["wind", "wind_could", "wind_forecast"]].values.tolist() == [[700.0, 800.0, 900.0]]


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
    causes_data.parse_ercot_years(workers=1, log=said.append)
    assert said == ["ercot: 0 files to parse, yearly or by hour"]


def month_file(*rows):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("1.csv", "\n".join(rows))
    return out.getvalue()


def test_a_month_of_dispatch_runs_is_parsed_once_and_stops_at_the_studys_last_day(tmp_path, monkeypatch):
    monkeypatch.setattr(causes_data.config, "RAW", tmp_path / "raw")
    monkeypatch.setattr(causes_data.config, "LAKE", tmp_path / "lake")
    monkeypatch.setattr(causes_data, "months", lambda: [(2026, 12)])
    row = "12/{},N,1,WEST_EX,BASE CASE,{},9251,10,10,0,,,0,0,NONCOMP".format
    head = "SCEDTimeStamp,RepeatedHourFlag,ConstraintID,ConstraintName,ContingencyName,ShadowPrice,MaxShadowPrice,Limit,Value,ViolatedMW,FromStation,ToStation,FromStationkV,ToStationkV,CCTStatus"
    prices = [f"12/{day}/2026 23:55:15,N,{z},{25.5 if z == 'LZ_WEST' else 20}" for day in (26, 27) for z in (*daily.LOCATIONS["ercot"], "HB_BUSAVG")]
    for report, content in (("limits", month_file(head, row("26/2026 23:55:15", 11.5), row("27/2026 00:00:15", 12.5))),
                            ("lmp", month_file("SCEDTimestamp,RepeatedHourFlag,SettlementPoint,LMP", *prices, prices[0]))):
        path = tmp_path / "raw" / ercot_past.raw_path(report, 2026, 12)
        path.parent.mkdir(parents=True)
        path.write_bytes(content)
    said = []
    causes_data.parse_ercot_runs(workers=1, log=said.append)
    causes_data.parse_ercot_runs(workers=1, log=said.append)
    assert said == ["ercot: 2 monthly files by dispatch run to parse", "  14 rows", "ercot: 0 monthly files by dispatch run to parse", "  0 rows"]
    lines = pd.read_parquet(causes_data.store.partition_path("ercot", "lines", 2026, 12))
    assert lines[["name", "contingency", "cost", "cap"]].values.tolist() == [["WEST_EX", "BASE CASE", 11.5, 9251]]     # the next day's limit is left out
    wide = causes_data.ercot_run_prices()
    assert wide.index.tolist() == [utc("2026-12-27 05:55:15")] and wide.columns.tolist() == daily.LOCATIONS["ercot"] and wide["LZ_WEST"].item() == 25.5


def test_hours_the_study_holds_at_the_wrong_time_are_listed():
    """Its real-time prices for a day of 2026 were counted from midnight, so a skipped row moved every later one."""
    right = prices("HB_WEST", "2026-06-04 20:00", [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0])
    held = pd.DataFrame({"zone": "HB_WEST", "ts_utc": [utc("2026-06-04 20:00"), utc("2026-06-04 21:00")], "rt": [25.004, 70.0]})
    got = causes_data.misdated(right, held)
    assert got.to_dict("records") == [{"zone": "HB_WEST", "ts_utc": utc("2026-06-04 21:00"), "stored": 70.0, "price": 65.0}]


# --- line costs by dispatch run --------------------------------------------------------------

RUNS = ["2021-06-01 16:55:15", "2021-06-01 17:00:15", "2021-06-01 17:01:15", "2021-06-01 17:06:15", "2021-06-01 17:11:15"]


def by_run(runs, energy=30.0, **places):
    """Prices of every place in each run. Places not named pay the system price."""
    at = pd.DatetimeIndex([utc(r) for r in runs], name="run_utc")
    return pd.DataFrame({z: places.get(z, [energy] * len(runs)) for z in daily.LOCATIONS["ercot"]}, index=at)


def limits(*rows):
    return pd.DataFrame([{"ts_utc": utc(r), "constraint": f"{n} | {c}", "cost": v} for r, n, c, v in rows], columns=["ts_utc", "constraint", "cost"])


def listed(*rows):
    """Rows of ERCOT's line file: (run, name, one end, its voltage, the other end, its voltage, cost), all under one contingency."""
    return pd.DataFrame([{"run_utc": utc(RUNS[r]), "name": n, "contingency": "DELMSAN5", "from_station": a, "to_station": b, "from_kv": float(ka), "to_kv": kb, "cost": v}
                         for r, n, a, ka, b, kb, v in rows])


def test_a_line_full_the_other_way_round_has_a_cost_below_zero():
    """ERCOT gives every cost above zero and lists the ends in the direction the power went. New York's file gives the sign itself."""
    got = causes_data.ercot_costs(listed((0, "PAWNEE_SPRUCE_1", "PAWNEE", 345, "CALAVERS", 345, 90.0), (1, "PAWNEE_SPRUCE_1", "PAWNEE", 345, "CALAVERS", 345, 80.0),
                                         (2, "PAWNEE_SPRUCE_1", "CALAVERS", 345, "PAWNEE", 345, 70.0)))
    assert got["constraint"].unique().tolist() == ["PAWNEE_SPRUCE_1 PAWNEE 345 CALAVERS 345 | DELMSAN5"]          # one limit, by the ends it lists most
    assert got["cost"].tolist() == [-90.0, -80.0, 70.0] and got["ts_utc"].tolist() == [utc(r) for r in RUNS[:3]]


def test_a_transformers_direction_is_told_by_its_voltages_and_a_limit_on_several_lines_has_none():
    got = causes_data.ercot_costs(listed((0, "BOW_FMR1", "BOW", 69, "BOW", 138, 5.0), (1, "BOW_FMR1", "BOW", 138, "BOW", 69, 6.0), (2, "BOW_FMR1", "BOW", 138, "BOW", 69, 7.0),
                                         (0, "WESTEX", "", 0, "", 0, 8.0), (1, "SERDEV", "GT", 138, "GT", 138, 9.0)))
    assert got["constraint"].tolist() == ["BOW_FMR1 BOW 138 BOW 69 | DELMSAN5"] * 3 + ["WESTEX | DELMSAN5", "SERDEV GT 138 GT 138 | DELMSAN5"]
    assert got["cost"].tolist() == [5.0, -6.0, -7.0, 8.0, 9.0]


def test_a_limit_keeps_its_sign_when_one_of_its_stations_gets_a_new_name():
    """In August 2026 the line from Gails to Keysb became the one from Mppoi to Keysb. By the alphabet alone the first name
    has a plus and the second a minus, with the power going the same way."""
    got = causes_data.ercot_costs(listed((0, "6217__B", "GAILS", 138, "KEYSB", 138, 5.0), (1, "6217__B", "KEYSB", 138, "GAILS", 138, 8.0),
                                         (2, "6217__B", "MPPOI", 138, "KEYSB", 138, 6.0), (3, "6217__B", "MPPOI", 138, "KEYSB", 138, 7.0), (4, "6217__B", "MPPOI", 138, "KEYSB", 138, 4.0)))
    assert got["cost"].tolist() == [-5.0, 8.0, -6.0, -7.0, -4.0]
    same_side = causes_data.ercot_costs(listed((0, "8010__A", "ALPHA", 138, "OSCAR", 138, 5.0), (1, "8010__A", "BRAVO", 138, "OSCAR", 138, 6.0), (2, "8010__A", "BRAVO", 138, "OSCAR", 138, 6.5)))
    assert same_side["cost"].tolist() == [5.0, 6.0, 6.5]             # the new name leaves the order as it was
    neither = causes_data.ercot_costs(listed((0, "77_A", "ALPHA", 138, "BRAVO", 138, 5.0), (1, "77_A", "ZULU", 138, "OSCAR", 138, 6.0), (2, "77_A", "ZULU", 138, "OSCAR", 138, 6.0)))
    assert neither["cost"].tolist() == [5.0, -6.0, -6.0]             # no station in common, so the alphabet is all there is


SYSTEM = pd.DataFrame({"run_utc": [utc(r) for r in RUNS], "energy": 30.0})


def test_what_a_run_leaves_above_the_system_price_is_congestion():
    prices = by_run(RUNS, LZ_WEST=[30.0, 80.0, 30.0, 30.0, 30.0])
    congestion, costs, paired = causes_data.pair_ercot(prices, limits((RUNS[1], "WEST_EX", "BASE CASE", 100.0)), SYSTEM)
    assert congestion.loc[utc(RUNS[1]), "LZ_WEST"] == 50.0 and congestion.loc[utc(RUNS[1]), "HB_NORTH"] == 0.0
    assert costs.values.tolist() == [[utc(RUNS[1]), "WEST_EX | BASE CASE", 100.0]]
    assert causes_data.pair_ercot(prices, limits((RUNS[1], "WEST_EX", "BASE CASE", -100.0)), SYSTEM)[2]["how"].tolist() == paired["how"].tolist()
    assert paired["how"].tolist() == ["nothing binding", "exact", "nothing binding", "nothing binding", "nothing binding"]


def test_a_run_is_in_force_until_the_next_one_ercot_made_whether_or_not_that_one_can_be_used():
    prices = by_run(RUNS).drop(utc(RUNS[2]))                            # the third run has no prices
    congestion, _, paired = causes_data.pair_ercot(prices, limits(), SYSTEM)
    assert paired["how"].tolist()[2] == "no price" and len(congestion) == 4
    assert congestion["until_utc"].tolist() == [utc(RUNS[1]), utc(RUNS[2]), utc(RUNS[4]), utc("2021-06-01 17:16:15")]      # the last lasts five minutes


def test_a_run_that_pays_congestion_with_no_limit_listed_is_not_used():
    prices = by_run(RUNS, LZ_WEST=[30.0, 30.01, 30.004, 30.0, 30.0])
    congestion, _, paired = causes_data.pair_ercot(prices, limits(), SYSTEM)
    assert paired["how"].tolist()[1:3] == ["no costs listed", "nothing binding"] and utc(RUNS[1]) not in congestion.index      # a cent counts, and less does not


def test_a_run_needs_every_place_and_the_system_price():
    prices = by_run(RUNS, LZ_AEN=[np.nan, 30.0, 30.0, 30.0, 30.0])
    _, costs, paired = causes_data.pair_ercot(prices, limits((RUNS[0], "A", "B", 5.0), (RUNS[4], "A", "B", 5.0)), SYSTEM.iloc[:4])
    assert paired.set_index("ts_utc")["how"].to_dict() == {
        utc(RUNS[0]): "no price", utc(RUNS[1]): "nothing binding", utc(RUNS[2]): "nothing binding", utc(RUNS[3]): "nothing binding", utc(RUNS[4]): "no system price"}
    assert costs.empty                                                   # a cost in a run that is not used is not kept


def test_the_last_run_of_a_day_counts_until_midnight_in_texas():
    system = pd.DataFrame({"run_utc": [utc("2021-06-02 04:55:15"), utc("2021-06-02 05:00:14")], "energy": 30.0})
    congestion, _, _ = causes_data.pair_ercot(by_run(["2021-06-02 04:55:15", "2021-06-02 05:00:14"]), limits(), system)
    assert congestion["until_utc"].tolist() == [utc("2021-06-02 05:00"), utc("2021-06-02 05:05:14")]


def test_a_run_before_a_hole_in_the_files_is_not_in_force_through_it():
    system = pd.DataFrame({"run_utc": [utc("2021-06-01 16:55:15"), utc("2021-06-01 23:55:15")], "energy": 30.0})
    congestion, _, _ = causes_data.pair_ercot(by_run(["2021-06-01 16:55:15", "2021-06-01 23:55:15"]), limits(), system)
    assert congestion["until_utc"].tolist() == [utc("2021-06-01 17:00:15"), utc("2021-06-02 00:00:15")]
