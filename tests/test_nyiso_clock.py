"""When a New York price began. NYISO stamps a price when its interval ends, and runs extra dispatches in between."""
import pandas as pd
import pytest

from ppf import causes_cases as cc, causes_data as cd, causes_study as cs, config
from ppf.ingest import nyiso_causes as nc


def utc(clock, day="2025-06-24"):
    return pd.Timestamp(f"{day} {clock}", tz=config.NYISO_TZ).tz_convert("UTC")


def rows(stamps, zone="LONGIL"):
    """(stamp, price) pairs as the study's store holds them: on-grid rows on their start, extra ones on their own stamp."""
    out = pd.DataFrame([{"end": utc(t), "lbmp": float(p)} for t, p in stamps])
    extra = (out["end"].dt.second != 0) | (out["end"].dt.minute % 5 != 0)
    return pd.DataFrame({"zone": zone, "ts_utc": out["end"].where(extra, out["end"] - pd.Timedelta(minutes=5)), "lbmp": out["lbmp"],
                         "interval_min": (~extra).map({True: 5, False: 0}), "off_grid": extra})


def began(table, stamp, zone="LONGIL"):
    """When the price stamped at this time began."""
    return table[(table["zone"] == zone) & (table["ts_utc"] == utc(stamp) - pd.Timedelta(minutes=5))]["began_utc"].item()


def test_the_record_began_as_the_reserve_pickup_ended(fixtures_dir):
    """The log has a pickup from 5:43:15 to 5:49:09, and both moments are stamps of the price file."""
    five = cd.with_start(nc.parse_prices((fixtures_dir / "prices_20250624_evening.csv").read_text()))
    assert began(five, "17:50") == utc("17:49:09") and began(five, "17:45") == utc("17:43:15")
    log = nc.parse_events_log((fixtures_dir / "events_log_20250624.csv").read_text())
    assert log.loc[log["message"].str.contains("reserve pick-up"), "ts_utc"].tolist() == [utc("17:43:15"), utc("17:49:09")]


def test_without_an_extra_dispatch_a_price_began_five_minutes_before_its_stamp(fixtures_dir):
    five = cd.with_start(nc.parse_prices((fixtures_dir / "prices_20250624_evening.csv").read_text()))
    assert began(five, "17:40") == utc("17:35") and began(five, "18:00") == utc("17:55")
    assert not five["off_grid"].any()


def test_a_price_first_seen_in_an_extra_dispatch_began_with_it():
    five = cd.with_start(rows([("10:00", 50), ("10:02:30", 900), ("10:05", 900), ("10:10", 40)]))
    assert began(five, "10:05") == utc("10:00")
    five = cd.with_start(pd.concat([rows([("10:00", 50), ("10:02:30", 900), ("10:05", 900)]), rows([("10:00", 50), ("10:02:30", 800), ("10:05", 900)], "WEST")]))
    assert began(five, "10:05") == utc("10:00") and began(five, "10:05", "WEST") == utc("10:02:30")


def test_a_missing_row_does_not_stretch_the_next_price():
    assert began(cd.with_start(rows([("10:00", 50), ("10:15", 900)])), "10:15") == utc("10:10")


def test_an_hours_reserve_price_counts_each_row_for_the_minutes_it_held():
    """The row stamped 5 p.m. belongs to the hour before. An extra row counts for its own few minutes."""
    flat = [(f"17:{m:02d}", 10.0) for m in range(5, 60, 5)] + [("18:00", 10.0)]
    table = lambda pairs: pd.DataFrame({"run_utc": [utc(t) for t, _ in pairs], "price": [p for _, p in pairs]})       # noqa: E731
    one = cd.hourly_reserve(table([("17:00", 1000.0)] + flat)).set_index("ts_utc")["reserve"]
    assert one[utc("16:00")] == 1000.0 and one[utc("17:00")] == pytest.approx(10.0)
    two = cd.hourly_reserve(table([("17:00", 10.0), ("17:01", 610.0)] + flat)).set_index("ts_utc")["reserve"]
    assert two[utc("17:00")] == pytest.approx((610 + 59 * 10) / 60)


def test_the_study_reports_the_moment_a_price_began():
    study = cs.Study("nyiso", None, None, None, set(), None, cd.with_start(rows([("17:40", 300), ("17:43:15", 400), ("17:45", 900), ("17:50", 200)])))
    assert cs.highest_five(study, "LONGIL", pd.DatetimeIndex([utc("17:00")])) == (900.0, utc("17:43:15"))


def test_a_reserve_price_is_read_from_the_row_that_covers_the_moment():
    prices = pd.Series([1431.74, 2865.0, 2865.0, 2535.77], index=[utc("17:43:15"), utc("17:45"), utc("17:49:09"), utc("17:50")])
    assert cc.covering(prices, utc("17:49:09")) == 2535.77 and cc.covering(prices, utc("17:43:14")) == 1431.74
    assert cc.covering(prices, utc("17:43:15")) == 2865.0


# --- what is committed ----------------------------------------------------------------------

def test_the_page_has_the_record_at_its_own_time_and_the_reserve_price_of_the_same_minutes():
    from ppf import results
    said = lambda key: results.load_all().text(f"causes.nyiso.case.{key}")         # noqa: E731
    assert (said("record.at"), said("record.until")) == ("5:49 p.m.", "5:55 p.m.")
    assert said("log.gap") == "8" and said("log.pickup_end") == "5:49 p.m."
    assert said("reserve.during") == "$2,535.77"
    assert said("out_share_same") == "12.6%"                    # at 138 kV alone, next to 21.7% for every circuit of 138 kV or more
    assert (said("jump.at"), said("jump.price"), said("jump.reserve_before"), said("jump.reserve")) == ("5:43 p.m.", "$6,879.35", "$1,431.74", "$2,865.00")
