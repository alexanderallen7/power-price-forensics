"""Building the live store from the study's prices, and checking the operator files against them."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import synth
from ppf import config, extend, live, livebuild, store
from ppf.ingest import daily

ZONES = tuple(daily.LOCATIONS["spp"])
FIX = Path(__file__).parent / "fixtures" / "daily"
FIRST = live.FIRST_DAY["spp"]                       # December 1, 2026, the day after the four-market window ends
LAST = (FIRST - pd.Timedelta(days=1)).date()        # November 30, 2026


def study(days: int = 53) -> pd.DataFrame:
    """Made-up first-study prices for SPP from May 1, 2025: 53 days end on June 22, where EIA's copy ends."""
    return synth.hourly("spp", "2025-05-01", days, zones=ZONES)


def window(days: int = 53) -> pd.DataFrame:
    """Made-up four-market-window prices for SPP: 53 days end on November 30, 2026, the window's last day."""
    return synth.hourly("spp", "2026-10-09", days, zones=ZONES)


def operator_day(day: date, price: float = 77.0) -> pd.DataFrame:
    stamps = pd.date_range(daily.day_start("spp", day), periods=24, freq="h")
    return pd.concat([pd.DataFrame({"zone": z, "ts_utc": stamps, "da": price, "rt": price}) for z in ZONES], ignore_index=True)


# --------------------------------------------------------------------------------------------- rebuilding

def test_a_rebuild_makes_every_forecast_again(tmp_path, monkeypatch):
    """A forecast an earlier build stored came from that build's prices and models, so a rebuild cannot keep it."""
    day = FIRST.date()
    earlier = operator_day(day).rename(columns={"da": "prem_mean"})[["zone", "ts_utc", "prem_mean"]]
    live.write_day("forecasts", "spp", day, earlier, tmp_path)
    left = {}

    def forecast(market, root, **kwargs):
        left[market] = len(live.read("forecasts", market, root))
        return []

    monkeypatch.setattr(livebuild.model, "read_panel", lambda window_: None)
    monkeypatch.setattr(livebuild.model, "hourly", lambda market, panel, window_: window())
    monkeypatch.setattr(live, "update", lambda *args, **kwargs: None)
    monkeypatch.setattr(live, "forget_models", lambda market: 0)
    monkeypatch.setattr(live, "forecast", forecast)
    livebuild.build(tmp_path, now=pd.Timestamp("2026-12-03 12:00", tz="UTC"), log=lambda *_: None, markets_=["spp"])
    assert left == {"spp": 0}


# --------------------------------------------------------------------------------------------- seeding

def test_the_store_starts_as_the_windows_prices(tmp_path):
    frame = window()
    assert livebuild.seed("spp", frame, tmp_path) == len(frame)
    back = live.read("prices", "spp", tmp_path)
    expected = frame[["zone", "ts_utc", "da", "rt"]].sort_values(["zone", "ts_utc"]).reset_index(drop=True)
    pd.testing.assert_frame_equal(back, expected, check_exact=True)


def test_window_prices_after_its_last_day_are_left_out(tmp_path):
    frame = window(60)                               # runs a week past November 30
    kept = livebuild.seed("spp", frame, tmp_path)
    back = live.read("prices", "spp", tmp_path)
    assert kept == (53 * 24 + 1) * 2 == len(back)          # 53 days, one of them the 25-hour day of November 1
    assert live.local_days("spp", back["ts_utc"]).max() == pd.Timestamp(LAST)


def test_operator_files_for_window_days_are_taken_out_of_the_store(tmp_path):
    inside, first = LAST - timedelta(days=12), FIRST.date()
    live.write_day("prices", "spp", inside, operator_day(inside), tmp_path)
    live.write_day("prices", "spp", first, operator_day(first), tmp_path)
    livebuild.seed("spp", window(), tmp_path)
    back = live.read("prices", "spp", tmp_path)
    days = live.local_days("spp", back["ts_utc"])
    assert (back.loc[days == pd.Timestamp(inside), "rt"] != 77.0).all()      # the window's prices, not the file's
    assert (back.loc[days == FIRST, "rt"] == 77.0).all()                     # the first live day is kept
    assert [p.stem for p in live.day_files("prices", "spp", tmp_path)] == [first.isoformat()]


def test_seeding_again_keeps_days_already_folded_into_the_history(tmp_path):
    frame, first = window(), FIRST.date()
    livebuild.seed("spp", frame, tmp_path)
    live.write_day("prices", "spp", first, operator_day(first), tmp_path)
    live.compact("prices", "spp", first, tmp_path)
    before = live.read("prices", "spp", tmp_path)
    livebuild.seed("spp", frame, tmp_path)
    pd.testing.assert_frame_equal(live.read("prices", "spp", tmp_path), before, check_exact=True)


# --------------------------------------------------------------------------------------------- overlap check

def fake_fetch(shift: dict | None = None, skip: tuple = ()):
    """Operator files that repeat the study's prices, moved by `shift[(kind, hour)]` dollars."""
    frame = study()
    local = frame["ts_utc"].dt.tz_convert("America/Chicago")

    def fetch(market, kind, days, files, settled_before):
        for day in days:
            if day in skip:
                continue
            rows = frame[(local.dt.date == day).to_numpy()]
            price = rows[kind].to_numpy().copy()
            for (k, hour), dollars in (shift or {}).items():
                if k == kind:
                    price[rows["local_hour"].to_numpy() == hour] += dollars
            yield day, pd.DataFrame({"zone": rows["zone"].to_numpy(), "ts_utc": rows["ts_utc"].to_numpy(), "price": price}), "first"

    return fetch


def test_matching_files_agree_in_every_hour():
    got = livebuild.overlap("spp", study(), files=None, fetch=fake_fetch())
    for kind in ("da", "rt"):
        assert got[kind]["n"] == 22 * 24 * 2                # June 1 to June 22 at two hubs
        assert got[kind]["share_within"] == 1.0 and got[kind]["max_gap"] == 0.0


def test_a_cent_is_inside_the_tolerance_and_two_cents_are_not():
    got = livebuild.overlap("spp", study(), files=None, fetch=fake_fetch({("da", 3): 0.01, ("rt", 3): 0.02, ("rt", 4): -0.38}))
    assert got["da"]["share_within"] == 1.0
    assert got["rt"]["n_outside"] == 2 * 22 * 2             # two hours a day at two hubs
    assert got["rt"]["share_within"] == pytest.approx(1 - 2 / 24)
    assert got["rt"]["max_gap"] == pytest.approx(0.38)


def test_only_hours_both_sources_have_are_compared():
    frame = study()
    frame.loc[frame["local_date"] == "2025-06-05", "rt"] = np.nan
    got = livebuild.overlap("spp", frame, files=None, fetch=fake_fetch(skip=(date(2025, 6, 9),)))
    assert got["rt"]["n"] == 20 * 24 * 2
    assert got["da"]["n"] == 21 * 24 * 2


def test_the_overlap_window_ends_where_each_markets_first_study_does():
    assert livebuild.OVERLAP["spp"] == (date(2025, 6, 1), date(2025, 6, 22))
    assert livebuild.OVERLAP["ercot"] == (date(2025, 12, 1), date(2025, 12, 31))
    assert set(livebuild.OVERLAP) == set(live.MARKETS)
    for market, (first, last) in livebuild.OVERLAP.items():
        assert last == extend.study_end(market) and first == last.replace(day=1)


def test_two_copies_of_the_same_hours_are_compared_hour_by_hour():
    stamps = pd.date_range("2025-06-01 05:00", periods=4, freq="h", tz="UTC")
    a = pd.DataFrame({"zone": "South Hub", "ts_utc": stamps, "price": [10.0, 20.0, 30.0, 40.0]})
    b = pd.DataFrame({"zone": "South Hub", "ts_utc": stamps, "price": [10.0, 20.004, 30.5, 40.0]})
    got = livebuild.agreement(a, b)
    assert got["n"] == 4 and got["n_outside"] == 1 and got["max_gap"] == pytest.approx(0.5)


def test_differences_where_the_studys_copy_repeats_the_hour_before_are_counted():
    """A copy that repeats its own last hour should be told apart from a real disagreement."""
    stamps = pd.date_range("2025-06-01 05:00", periods=5, freq="h", tz="UTC")
    mine = pd.DataFrame({"zone": "South Hub", "ts_utc": stamps, "price": [10.0, 20.0, 20.0, 40.0, 50.0]})
    theirs = pd.DataFrame({"zone": "South Hub", "ts_utc": stamps, "price": [10.0, 20.0, 35.0, 44.0, 50.0]})
    got = livebuild.repeats(mine, theirs)
    assert got == {"n_outside": 2, "n_repeats": 1}


def test_a_repeat_is_not_counted_across_locations_or_across_a_gap_in_time():
    stamps = pd.date_range("2025-06-01 05:00", periods=2, freq="h", tz="UTC")
    later = stamps + pd.Timedelta(hours=5)
    mine = pd.concat([
        pd.DataFrame({"zone": "A", "ts_utc": [stamps[0], later[0]], "price": [20.0, 20.0]}),     # same price, five hours apart
        pd.DataFrame({"zone": "B", "ts_utc": stamps, "price": [20.0, 30.0]}),                    # B's first hour follows A's rows
    ], ignore_index=True)
    theirs = mine.assign(price=mine["price"] + 5)
    assert livebuild.repeats(mine, theirs) == {"n_outside": 4, "n_repeats": 0}


def test_the_overlap_check_reports_how_many_differences_are_repeated_hours():
    frame = study()
    last_hours = (frame["local_date"] == "2025-06-20") & (frame["local_hour"] == 23)
    before = (frame["local_date"] == "2025-06-20") & (frame["local_hour"] == 22)
    frame.loc[last_hours, "rt"] = frame.loc[before, "rt"].to_numpy()            # the study's copy repeats hour 22
    got = livebuild.overlap("spp", frame, files=None, fetch=fake_fetch({("da", 3): 0.5}))
    assert got["rt"]["n_outside"] == 2 and got["rt"]["n_repeats"] == 2          # one hour at two hubs
    assert got["da"]["n_outside"] == 22 * 2 and got["da"]["n_repeats"] == 0


def test_the_overlap_check_names_the_days_that_differ():
    fetch = fake_fetch({("rt", 3): 0.5}, skip=(date(2025, 6, 9),))
    got = livebuild.overlap("spp", study(), files=None, fetch=fetch)
    assert got["da"]["days_outside"] == []
    assert len(got["rt"]["days_outside"]) == 21 and date(2025, 6, 9) not in got["rt"]["days_outside"]
    assert got["rt"]["days_outside"][0] == date(2025, 6, 1)
    # The hour that differs starts at 3 a.m., so an operator's notice would call it hour ending 4. Two hubs
    # differ in it on June 1. Nothing differs an hour later, and June 9 was never compared.
    mine = study()[livebuild.KEYS + ["rt"]].rename(columns={"rt": "price"})
    theirs = pd.concat([rows for _, rows, _ in fetch("spp", "rt", livebuild.days_between(*livebuild.OVERLAP["spp"]), None, None)])
    listed = {(date(2025, 6, 1), 4), (date(2025, 6, 2), 5), (date(2025, 6, 9), 4)}
    assert livebuild.outside_in("spp", mine, theirs, listed) == 2


def test_days_are_written_out_the_way_a_page_would_say_them():
    assert livebuild.days_text([]) == "no days"
    assert livebuild.days_text([date(2025, 12, 4)]) == "December 4, 2025"
    assert livebuild.days_text([date(2025, 6, 3), date(2025, 6, 11)]) == "June 3 and June 11, 2025"
    assert livebuild.days_text([date(2025, 6, 3), date(2025, 6, 11), date(2025, 6, 13)]) == "June 3, June 11 and June 13, 2025"
    assert livebuild.days_text([date(2025, 12, 31), date(2026, 1, 1)]) == "December 31, 2025 and January 1, 2026"


def test_an_unbroken_run_of_days_is_written_as_a_range():
    run = [date(2025, 6, d) for d in range(18, 23)]
    assert livebuild.days_text(run) == "June 18 to June 22, 2025"
    assert livebuild.days_text(run[:2]) == "June 18 and June 19, 2025"
    assert livebuild.days_text([date(2025, 6, 3)] + run[:3]) == "June 3 and June 18 to June 20, 2025"


def test_a_run_of_days_inside_a_longer_list_is_written_as_a_range():
    days = [date(2026, 7, d) for d in range(1, 19)] + [date(2026, 7, 20)]
    assert livebuild.days_text(days) == "July 1 to July 18 and July 20, 2026"
    assert livebuild.days_text([date(2025, 12, 30), date(2025, 12, 31), date(2026, 1, 1)]) == "December 30, 2025 to January 1, 2026"


# --------------------------------------------------------------------------------------------- NYISO's 5-minute archive

def nyiso_frames() -> tuple[dict, dict]:
    hourly = {date(2026, 7, 22): pd.read_csv(FIX / "nyiso_rtlbmp_20260722.csv")}
    five = {date(2026, 7, 22): pd.read_csv(FIX / "nyiso_realtime_20260722.csv"),
            date(2026, 11, 1): pd.read_csv(FIX / "nyiso_realtime_20261101.csv")}
    return hourly, five


def test_the_five_minute_rule_is_scored_on_the_days_both_archives_hold():
    got = livebuild.intervals_against_hourly(*nyiso_frames())
    assert got["days_both"] == 1
    assert got["n"] == 4 and got["n_outside"] == 0 and got["share_within"] == 1.0
    assert got["max_gap"] <= 0.01


def test_a_plain_mean_is_scored_next_to_it():
    got = livebuild.intervals_against_hourly(*nyiso_frames())
    assert got["plain_n"] == 4
    assert got["plain_share"] < 1.0 and got["plain_max_gap"] > 1.5       # Long Island's 1 p.m. hour, with three extra runs


def test_days_only_the_five_minute_archive_holds_are_built():
    got = livebuild.intervals_against_hourly(*nyiso_frames())
    assert got["days_built"] == [date(2026, 11, 1)]
    assert len(got["built"]) == 8 and set(got["built"].columns) >= {"zone", "ts_utc", "price"}


def priced(day_values: dict[date, tuple[float, float]]) -> pd.DataFrame:
    """Store prices for SPP: every hour of each day at (day-ahead, real-time)."""
    return pd.concat([operator_day(d).assign(da=da, rt=rt) for d, (da, rt) in day_values.items()], ignore_index=True)


def test_the_weight_of_some_days_is_their_share_of_hours_and_of_absolute_error():
    first = FIRST.date()
    prices = priced({first: (30.0, 31.0), first + timedelta(days=1): (30.0, 39.0),
                     first + timedelta(days=2): (30.0, 30.0), first + timedelta(days=3): (30.0, 30.0)})
    got = livebuild.weight_of_days("spp", prices, [first + timedelta(days=1)])
    assert got["n"] == 24 * len(ZONES)
    assert got["hours_share"] == pytest.approx(0.25)
    assert got["error_share"] == pytest.approx(0.9)                     # $9 of the $10 of error per location-hour
    assert got["top_price"] == 39.0


def test_the_weight_can_be_taken_over_a_named_span():
    first = date(2026, 7, 1)
    prices = priced({first - timedelta(days=1): (30.0, 90.0), first: (30.0, 31.0), first + timedelta(days=1): (30.0, 39.0),
                     first + timedelta(days=2): (30.0, 80.0)})
    got = livebuild.weight_of_days("spp", prices, [first + timedelta(days=1)], since=first, through=first + timedelta(days=1))
    assert got["n"] == 24 * len(ZONES) and got["hours_share"] == pytest.approx(0.5)
    assert got["error_share"] == pytest.approx(0.9)


def test_days_before_the_first_live_day_and_hours_without_both_prices_do_not_count():
    first = FIRST.date()
    prices = priced({first - timedelta(days=1): (30.0, 90.0), first: (30.0, 31.0), first + timedelta(days=1): (30.0, 39.0)})
    prices.loc[prices["ts_utc"] >= daily.day_start("spp", first + timedelta(days=1)) + pd.Timedelta(hours=12), "rt"] = np.nan
    got = livebuild.weight_of_days("spp", prices, [first + timedelta(days=1)])
    assert got["n"] == 12 * len(ZONES)
    assert got["hours_share"] == pytest.approx(12 / 36)
    assert got["error_share"] == pytest.approx(12 * 9 / (24 * 1 + 12 * 9))


def test_texas_is_seeded_with_the_hours_and_the_runs_before_its_first_saved_day(tmp_path, monkeypatch):
    from ppf import causes_data, livebuild, store
    ts = pd.date_range("2026-10-30", "2026-12-26", freq="h", tz="America/Chicago").tz_convert("UTC").as_unit("ns")
    parts = pd.DataFrame({"zone": "LZ_WEST", "ts_utc": ts, "price": 30.0, "energy": 25.0, "losses": 0.0, "shared": 25.0, "congestion": 5.0})
    conditions = pd.DataFrame({"ts_utc": ts, "reserve": 2.0, "load": 1.0})
    every = pd.date_range("2026-05-30", "2026-12-26", freq="6h", tz="America/Chicago").tz_convert("UTC").as_unit("ns").rename("run_utc")
    listed = pd.DataFrame({"run_utc": every, "name": "A", "contingency": "B", "from_station": "X", "to_station": "Y", "from_kv": 138.0, "to_kv": 138.0, "cost": 5.25, "cap": 3500.0})
    monkeypatch.setattr(store, "read_table", lambda name: {"causes_ercot_parts": parts, "causes_ercot_conditions": conditions}[name])
    monkeypatch.setattr(store, "read", lambda market, name, *a: {"system": pd.DataFrame({"run_utc": every, "energy": 25.0}), "lines": listed}[name])
    monkeypatch.setattr(causes_data, "ercot_run_prices", lambda: pd.DataFrame(26.0, index=every, columns=daily.LOCATIONS["ercot"]))
    n = livebuild.seed_texas(tmp_path)
    held = pd.read_parquet(tmp_path / "history" / "ercot_parts.parquet")
    days = held["ts_utc"].dt.tz_convert("America/Chicago").dt.date
    assert n == len(held) and (days.min(), days.max()) == livebuild.TEXAS_SEED and list(held.columns) == ["zone", "ts_utc", "energy", "losses", "congestion"]
    reserve = pd.read_parquet(tmp_path / "history" / "ercot_reserve.parquet")
    assert len(reserve) == len(held) and reserve["reserve"].eq(2.0).all()
    for name in ("runs", "lines"):
        t = pd.read_parquet(tmp_path / "history" / f"ercot_{name}.parquet")
        days = t["run_utc"].dt.tz_convert("America/Chicago").dt.date
        assert (days.min(), days.max()) == livebuild.TEXAS_RUNS and len(t) == t["run_utc"].nunique()
        assert "cap" not in t and (name == "lines" or list(t.columns) == ["run_utc", "energy", *daily.LOCATIONS["ercot"]])


def spp_study(tmp_path, monkeypatch, day_files) -> None:
    """SPP's study tables for November 29 to December 2, 2026. November's line costs are in the monthly table and
    December's have a file per day, of which only `day_files` are there."""
    monkeypatch.setattr(config, "LAKE", tmp_path / "lake")
    monkeypatch.setattr(config, "DERIVED", tmp_path / "derived")
    ts = pd.date_range("2026-11-29", "2026-12-03", freq="h", tz="America/Chicago", inclusive="left").tz_convert("UTC").as_unit("ns")
    rows = pd.concat([pd.DataFrame({"ts_utc": ts, "name": n, "cost": c, "n": 12, "facility": f, "contingency": f})
                      for n, c, f in (("", 0.0, ""), ("BIG1", -50.0, "LN AAA - BBB"))], ignore_index=True)
    local = rows["ts_utc"].dt.tz_convert("America/Chicago")
    store.write_partition("spp", "lines_hourly", 2026, 11, rows[local.dt.month == 11])
    folder = tmp_path / "lake" / "spp" / "lines_hourly_day"
    folder.mkdir(parents=True)
    for day in day_files:
        rows[local.dt.date == day].to_parquet(folder / f"{day:%Y%m%d}.parquet", index=False)
    store.write_table("causes_spp_parts", pd.concat([pd.DataFrame({"zone": z, "ts_utc": ts, "energy": 25.0, "losses": 1.0, "congestion": 20.0}) for z in ZONES]))
    store.write_table("causes_spp_conditions", pd.DataFrame({"ts_utc": ts, "reserve": 2.0, "load": 1.0}))
    store.write_table("causes_spp_paired", pd.DataFrame({"ts_utc": ts, "how": "exact"}))


def test_spp_is_seeded_with_the_days_after_its_last_monthly_table(tmp_path, monkeypatch):
    """The newest days are in files of their own. Left out, they look to the daily fit like days with no line at its limit."""
    spp_study(tmp_path, monkeypatch, [date(2026, 12, 1), date(2026, 12, 2)])
    livebuild.seed_causes("spp", date(2026, 11, 30), date(2026, 12, 2), tmp_path / "live")
    hours, lines = (pd.read_parquet(live.history_path(name, "spp", tmp_path / "live")) for name in ("hours", "lines"))
    assert len(hours) == 72 and hours["line_intervals"].eq(12).all()
    assert sorted(lines["ts_utc"]) == sorted(hours["ts_utc"]) and lines["cost"].eq(-50.0).all()


def test_spps_tables_are_refused_when_a_covered_hour_is_in_no_line_file(tmp_path, monkeypatch):
    from ppf import causes_live
    spp_study(tmp_path, monkeypatch, [date(2026, 12, 1)])
    with pytest.raises(ValueError, match="24 hours .* 2026-12-02"):
        causes_live.study_tables("spp")


def test_every_day_the_committed_history_covers_has_line_costs():
    """The files in this repository. Each of these markets has lines at their limit every day, so a day without any was lost."""
    from ppf import markets
    for market, table, stamp in (("spp", "hours", "ts_utc"), ("caiso", "congestion", "ts_utc"), ("ercot", "runs", "run_utc")):
        covered, lines = (pd.read_parquet(live.history_path(name, market)) for name in (table, "lines"))
        if market == "spp":
            covered = covered[covered["line_intervals"] == 12]
        days = [set(t[stamp].dt.tz_convert(markets.MARKETS[market].tz).dt.date) for t in (covered, lines)]
        assert len(days[0]) > 200 and sorted(days[0] - days[1]) == [], market
