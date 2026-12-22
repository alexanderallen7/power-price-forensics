"""The four-market window: filling hours EIA's copy lacks, and joining the operator's later days."""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from ppf import extend, markets
import synth


def prices(days: int = 4) -> pd.DataFrame:
    frame = synth.hourly("spp", "2023-07-01", days, zones=tuple(markets.MARKETS["spp"].keys))
    return frame[["zone", "ts_utc", "da", "rt"]]


def test_only_operators_with_open_terms_are_in_the_window():
    assert extend.MARKETS == ["nyiso", "ercot", "spp", "caiso"]
    assert extend.EIA_ONLY == ["pjm", "miso", "isone"]
    assert extend.last_day("spp") == date(2026, 11, 30) and extend.last_day("pjm") == date(2025, 6, 22)


def test_a_day_with_a_hole_in_one_price_is_listed_for_that_price_only():
    p = prices()
    hole = (p["zone"] == "North Hub") & (p["ts_utc"] == pd.Timestamp("2023-07-02 15:00", tz="UTC"))
    p.loc[hole, "rt"] = np.nan
    assert extend.days_missing(p, "spp", "rt", date(2023, 7, 1), date(2023, 7, 4)) == [date(2023, 7, 2)]
    assert extend.days_missing(p, "spp", "da", date(2023, 7, 1), date(2023, 7, 4)) == []


def test_a_day_with_no_rows_at_all_is_missing():
    p = prices(2)
    assert extend.days_missing(p, "spp", "da", date(2023, 7, 1), date(2023, 7, 3)) == [date(2023, 7, 3)]


def test_fetched_prices_fill_holes_and_never_replace_a_price():
    p = prices()
    at = pd.Timestamp("2023-07-02 15:00", tz="UTC")
    hole = (p["zone"] == "North Hub") & (p["ts_utc"] == at)
    held = p.loc[(p["zone"] == "South Hub") & (p["ts_utc"] == at), "rt"].iloc[0]
    p.loc[hole, "rt"] = np.nan
    fetched = pd.DataFrame({"zone": ["North Hub", "South Hub"], "ts_utc": [at, at], "price": [77.0, 999.0]})
    out, used = extend.lay_in(p, fetched, "rt")
    assert out.loc[(out["zone"] == "North Hub") & (out["ts_utc"] == at), "rt"].iloc[0] == 77.0
    assert out.loc[(out["zone"] == "South Hub") & (out["ts_utc"] == at), "rt"].iloc[0] == held
    assert len(used) == 1 and used["zone"].iloc[0] == "North Hub"
    assert len(out) == len(p)


def test_a_fetched_hour_with_no_row_at_all_is_added():
    p = prices(2)
    at = pd.Timestamp("2023-07-05 12:00", tz="UTC")
    fetched = pd.DataFrame({"zone": ["North Hub"], "ts_utc": [at], "price": [12.5]})
    out, used = extend.lay_in(p, fetched, "da")
    row = out[(out["zone"] == "North Hub") & (out["ts_utc"] == at)].iloc[0]
    assert row["da"] == 12.5 and np.isnan(row["rt"])
    assert len(out) == len(p) + 1 and len(used) == 1


def test_later_days_are_joined_after_the_study_copy_without_overlap():
    study = prices(2)
    later = prices(4)
    later["da"] += 1000.0
    out = extend.join(study, later, "spp", date(2023, 7, 2))
    local = out["ts_utc"].dt.tz_convert("America/Chicago").dt.date
    assert (out.loc[local <= date(2023, 7, 2), "da"] < 500).all()
    assert (out.loc[local > date(2023, 7, 2), "da"] > 500).all()
    assert not out.duplicated(["zone", "ts_utc"]).any()
    assert len(out) == len(later)


def test_months_of_days():
    assert extend.months_of([date(2023, 7, 30), date(2023, 8, 1), date(2023, 7, 31)]) == [(2023, 7), (2023, 8)]


def test_the_window_ends_at_the_end_of_a_complete_month():
    assert extend.month_end_on_or_before(pd.Timestamp("2026-11-30")) == pd.Timestamp("2026-11-30")
    assert extend.month_end_on_or_before(pd.Timestamp("2026-12-21")) == pd.Timestamp("2026-11-30")
    assert extend.month_end_on_or_before(pd.Timestamp("2026-11-29")) == pd.Timestamp("2026-10-31")


def test_hours_the_federal_copy_repeats_are_counted_and_registered(tmp_path):
    from ppf import clean
    from ppf.results import Results
    ts = pd.date_range("2025-06-20 05:00", periods=72, freq="h", tz="UTC")       # three days on MISO's clock
    rows = []
    for zone, base in (("A", 20.0), ("B", 30.0)):
        rt = base + np.arange(72, dtype=float)
        rt[23] = rt[22]             # the last hour of the first day repeats the hour before, at both locations
        rt[47] = rt[46]             # and of the second day
        rt[60] = rt[59]             # and one hour in the middle of the third
        rows.append(pd.DataFrame({"zone": zone, "ts_utc": ts, "rt": rt, "da": rt}))
    table = pd.concat(rows, ignore_index=True)
    table = pd.concat([table, clean.local_parts(table["ts_utc"], markets.MARKETS["miso"].tz)], axis=1)
    res = Results(tmp_path / "results.json")
    extend.register_repeats(res, "miso", table)
    value = lambda key: res.entries[f"markets.copy.miso.{key}"]["value"]      # noqa: E731
    assert value("repeat_hours") == 3 and value("repeat_location_hours") == 6
    assert value("repeat_last_hours") == 2 and value("repeat_days") == 3
    assert res.text("markets.copy.miso.repeat_days_text") == "June 20 to June 22, 2025"
    assert value("repeat_share") == pytest.approx(6 / 144)
