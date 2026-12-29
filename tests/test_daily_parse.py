"""Each operator's daily price file, parsed into (zone, ts_utc, price, minutes)."""
from __future__ import annotations

import io
import zipfile
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from ppf.ingest import daily

FIX = Path(__file__).parent / "fixtures" / "daily"


def text(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def price(rows: pd.DataFrame, zone: str, stamp: str) -> float:
    hit = rows[(rows["zone"] == zone) & (rows["ts_utc"] == pd.Timestamp(stamp, tz="UTC"))]
    assert len(hit) == 1, f"{len(hit)} rows for {zone} at {stamp}"
    return float(hit["price"].iloc[0])


def zipped(name: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("prices.csv", text(name))
    return buf.getvalue()


def ercot_table(day: str, labels: list[str], first: str = "Interval Ending") -> str:
    """A display page in ERCOT's markup with one price per row, rising by a cent."""
    points = ["HB_BUSAVG", "HB_NORTH", "LZ_WEST"]
    head = "".join(f"<th class='headerValueClass'>{c}</th>" for c in ["Oper Day", first] + points)
    rows = []
    for i, label in enumerate(labels):
        cells = [day, label] + [f"{10 + i / 100:.2f}"] * len(points)
        rows.append("<tr>" + "".join(f"<td class='labelClassCenter'>{c}</td>" for c in cells) + "</tr>")
    return f"<html><table class='tableStyle'><tr>{head}</tr>{''.join(rows)}</table></html>"


# ---------------------------------------------------------------------------------------------
# NYISO
# ---------------------------------------------------------------------------------------------

def test_nyiso_rows_are_hour_starts_in_utc_at_load_zones_only():
    rows = daily.parse_nyiso(text("nyiso_rtlbmp.csv"), "rt")
    assert price(rows, "CAPITL", "2026-12-20 05:00") == 29.50      # midnight Eastern Standard
    assert "H Q" not in set(rows["zone"])                          # a proxy bus, not a zone
    assert set(rows["minutes"]) == {60}


# ---------------------------------------------------------------------------------------------
# ERCOT
# ---------------------------------------------------------------------------------------------

def test_ercot_real_time_rows_count_quarter_hours_from_local_midnight():
    rows = daily.parse_ercot(text("ercot_rt.html"), date(2026, 12, 20), "rt")
    assert price(rows, "HB_NORTH", "2026-12-20 06:00") == 20.87    # interval ending 0015 Central Standard
    assert price(rows, "HB_NORTH", "2026-12-20 06:15") == 20.75
    assert set(rows["minutes"]) == {15}


def test_ercot_leaves_out_the_two_published_averages():
    rows = daily.parse_ercot(text("ercot_rt.html"), date(2026, 12, 20), "rt")
    assert not {"HB_BUSAVG", "HB_HUBAVG"} & set(rows["zone"])
    assert "LZ_WEST" in set(rows["zone"])


def test_ercot_day_ahead_rows_are_hours():
    rows = daily.parse_ercot(text("ercot_da.html"), date(2026, 12, 20), "da")
    assert price(rows, "HB_NORTH", "2026-12-20 06:00") == 17.08
    assert set(rows["minutes"]) == {60}


def test_ercot_fall_back_day_runs_100_quarter_hours_with_no_repeat():
    labels = [f"{h:02d}{m:02d}" for h in range(0, 2) for m in (15, 30, 45, 0)]
    labels = ["0015", "0030", "0045", "0100", "0115", "0130", "0145", "0100*", "0115*", "0130*", "0145*"]
    labels += [f"{(i // 4) + 2:02d}{(i % 4) * 15:02d}" for i in range(89)]
    rows = daily.parse_ercot(ercot_table("11/01/2026", labels), date(2026, 11, 1), "rt")
    north = rows[rows["zone"] == "HB_NORTH"].sort_values("ts_utc")
    assert len(north) == 100
    assert north["ts_utc"].iloc[0] == pd.Timestamp("2026-11-01 05:00", tz="UTC")      # midnight daylight time
    assert north["ts_utc"].iloc[-1] == pd.Timestamp("2026-11-02 05:45", tz="UTC")     # 11:45 p.m. standard time
    assert (north["ts_utc"].diff().dropna() == pd.Timedelta(minutes=15)).all()
    assert list(north["price"]) == sorted(north["price"])           # file order is time order


QUARTERS = [f"{n // 60:02d}{n % 60:02d}" for n in range(15, 1441, 15)]          # ERCOT's labels for an ordinary day
REPEATED = QUARTERS[:7] + ["0100*", "0115*", "0130*", "0145*"] + QUARTERS[7:]      # and for the day clocks go back


def chicago(clock: str) -> pd.Timestamp:
    return pd.Timestamp(clock, tz="America/Chicago").tz_convert("UTC")


def test_ercot_puts_a_row_where_its_label_says_when_the_page_skips_a_quarter_hour():
    labels = [x for x in QUARTERS if x not in ("1545", "1745")]                    # as on its page for June 4, 2026
    rows = daily.parse_ercot(ercot_table("06/04/2026", labels), date(2026, 6, 4), "rt")
    north = rows[rows["zone"] == "HB_NORTH"].set_index("ts_utc")["price"]
    assert len(north) == 94
    assert chicago("2026-06-04 15:30") not in north.index and chicago("2026-06-04 17:30") not in north.index
    for clock, label in (("15:15", "1530"), ("15:45", "1600"), ("17:45", "1800"), ("23:45", "2400")):
        assert north[chicago(f"2026-06-04 {clock}")] == pytest.approx(10 + labels.index(label) / 100)


@pytest.mark.parametrize("gone,clock", [("0130", "2026-11-01 06:15"), ("0130*", "2026-11-01 07:15")])
def test_ercot_tells_the_two_one_oclock_hours_apart_when_one_has_a_gap(gone, clock):
    labels = [x for x in REPEATED if x != gone]
    rows = daily.parse_ercot(ercot_table("11/01/2026", labels), date(2026, 11, 1), "rt")
    north = rows[rows["zone"] == "HB_NORTH"].set_index("ts_utc")["price"]
    whole = pd.date_range("2026-11-01 05:00", periods=100, freq="15min", tz="UTC")
    assert whole.difference(north.index).tolist() == [pd.Timestamp(clock, tz="UTC")]


def test_ercot_labels_on_the_days_clocks_change():
    spring = QUARTERS[:8] + QUARTERS[12:]                                          # 0200 is followed by 0315
    rt = daily.parse_ercot(ercot_table("03/08/2026", spring), date(2026, 3, 8), "rt")
    at = rt[rt["zone"] == "HB_NORTH"]["ts_utc"]
    assert at.tolist() == list(pd.date_range("2026-03-08 06:00", periods=92, freq="15min", tz="UTC"))
    hours = [str(n) for n in range(1, 25)]
    da = daily.parse_ercot(ercot_table("03/08/2026", [x for x in hours if x != "3"], "Hour Ending"), date(2026, 3, 8), "da")
    assert da[da["zone"] == "HB_NORTH"]["ts_utc"].tolist() == list(pd.date_range("2026-03-08 06:00", periods=23, freq="h", tz="UTC"))
    fall = hours[:2] + ["2*"] + hours[2:]                                          # as on its page for November 3, 2024
    da = daily.parse_ercot(ercot_table("11/03/2024", fall, "Hour Ending"), date(2024, 11, 3), "da")
    assert da[da["zone"] == "HB_NORTH"]["ts_utc"].tolist() == list(pd.date_range("2024-11-03 05:00", periods=25, freq="h", tz="UTC"))


def test_ercot_refuses_a_label_that_is_not_one_of_the_days():
    with pytest.raises(ValueError, match="0107"):
        daily.parse_ercot(ercot_table("12/20/2026", ["0015", "0107"]), date(2026, 12, 20), "rt")
    with pytest.raises(ValueError, match="twice"):
        daily.parse_ercot(ercot_table("12/20/2026", ["0015", "0015"]), date(2026, 12, 20), "rt")


def test_ercot_refuses_a_page_that_shows_another_day():
    with pytest.raises(daily.NotPosted):
        daily.parse_ercot(text("ercot_rt.html"), date(2026, 12, 19), "rt")


def test_ercot_refuses_a_page_with_no_table():
    with pytest.raises(daily.NotPosted):
        daily.parse_ercot("<html><body>No data</body></html>", date(2026, 12, 20), "rt")


# ---------------------------------------------------------------------------------------------
# SPP
# ---------------------------------------------------------------------------------------------

def test_spp_interval_file_is_stamped_at_the_start_of_its_five_minutes():
    rows = daily.parse_spp(text("spp_rt_interval.csv"), "rt")
    assert price(rows, "North Hub", "2026-12-20 06:00") == 12.7027
    assert price(rows, "South Hub", "2026-12-20 06:00") == -4.0278
    assert set(rows["zone"]) == {"North Hub", "South Hub"}
    assert set(rows["minutes"]) == {5}


def test_spp_real_time_day_file_names_its_columns_differently_and_reads_the_same():
    """The day file says "GMT Interval" and "Settlement Location Name" where the interval files
    say "GMTIntervalEnd" and "Settlement Location"."""
    rows = daily.parse_spp(text("spp_rt_day.csv"), "rt")
    assert price(rows, "South Hub", "2026-12-11 06:00") == -5.1841
    assert price(rows, "North Hub", "2026-12-11 06:10") == 9.3795
    assert price(rows, "South Hub", "2026-12-11 06:55") == -6.3941           # the interval ending 07:00
    assert set(rows["zone"]) == {"North Hub", "South Hub"} and len(rows) == 8
    assert set(rows["minutes"]) == {5}


def test_an_spp_file_with_unknown_columns_is_refused_by_name():
    with pytest.raises(ValueError, match="SPP file has columns"):
        daily.parse_spp("When,Where,LMP\n12/11/2026 00:05:00,AEC,1.0\n", "rt")


def test_spp_day_ahead_file_is_stamped_at_the_start_of_its_hour():
    rows = daily.parse_spp(text("spp_da_day.csv"), "da")
    assert price(rows, "North Hub", "2026-12-20 06:00") == 2.5305
    assert set(rows["minutes"]) == {60}


def test_spp_month_file_counts_its_hours_on_the_gmt_clock():
    rows = daily.parse_spp_month(text("spp_rt_month.csv"))
    assert price(rows, "South Hub", "2025-06-01 05:00") == 16.9197      # HE06: the first hour of June, Central
    assert price(rows, "South Hub", "2025-07-01 00:00") == 30.5809      # HE01 of the next GMT day
    assert rows["ts_utc"].min() == pd.Timestamp("2025-06-01 05:00", tz="UTC")
    assert rows["price"].notna().all()                                  # the blank lead-in hours are dropped
    assert set(rows["zone"]) == {"North Hub", "South Hub"}


def test_spp_month_file_is_read_when_it_writes_dates_month_first():
    # the January 2024 real-time file in SPP's yearly archive writes 1/31/2024 where the others write 2024/01/31
    head = "Date, Settlement Location Name, PNODE Name, Price Type, " + ",".join(f"HE{h:02d}" for h in range(1, 25))
    prices = ",".join(str(10 + h) for h in range(24))
    usual = daily.parse_spp_month("\n".join([head, f"2024/01/31,SPPNORTH_HUB,SPPNORTH_HUB,LMP,{prices}"]))
    other = daily.parse_spp_month("\n".join([head, f"1/31/2024,SPPNORTH_HUB,SPPNORTH_HUB,LMP,{prices}"]))
    assert len(other) == 24
    pd.testing.assert_frame_equal(other, usual)
    assert other["ts_utc"].min() == pd.Timestamp("2024-01-31 00:00", tz="UTC")



# ---------------------------------------------------------------------------------------------
# CAISO
# ---------------------------------------------------------------------------------------------

def test_caiso_day_ahead_keeps_the_price_rows_for_the_three_hubs():
    rows = daily.parse_caiso(zipped("caiso_da.csv"), "da")
    assert price(rows, "SP-15", "2026-12-20 09:00") == 43.22532
    assert set(rows["zone"]) == {"SP-15", "NP-15", "ZP-26"}
    assert len(rows) == 3 * 2                                           # two hours, the price component only


def test_caiso_real_time_rows_are_five_minutes():
    rows = daily.parse_caiso(zipped("caiso_rt.csv"), "rt")
    assert price(rows, "SP-15", "2026-12-20 08:05") == 39.81036
    assert set(rows["minutes"]) == {5}


def test_caiso_answer_with_no_price_file_is_not_posted():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("INVALID_REQUEST.xml", "<m:ERR_CODE>1015</m:ERR_CODE>")
    with pytest.raises(daily.NotPosted):
        daily.parse_caiso(buf.getvalue(), "da")


# ---------------------------------------------------------------------------------------------
# Shared pieces
# ---------------------------------------------------------------------------------------------

def test_hourly_is_the_mean_of_the_intervals_that_start_in_the_hour():
    stamps = pd.to_datetime(["2026-12-20 06:00", "2026-12-20 06:15", "2026-12-20 06:30", "2026-12-20 06:45",
                             "2026-12-20 07:00"], utc=True)
    rows = pd.DataFrame({"zone": "HB_NORTH", "ts_utc": stamps, "price": [10.0, 20.0, 30.0, 40.0, 99.0], "minutes": 15})
    out = daily.hourly(rows)
    assert price(out, "HB_NORTH", "2026-12-20 06:00") == 25.0
    assert price(out, "HB_NORTH", "2026-12-20 07:00") == 99.0
    assert list(out.columns) == ["zone", "ts_utc", "price"]


@pytest.mark.parametrize("market,day,hours", [
    ("ercot", date(2026, 3, 8), 23), ("ercot", date(2026, 11, 1), 25), ("ercot", date(2026, 12, 20), 24),
    ("caiso", date(2026, 3, 8), 23), ("spp", date(2026, 11, 1), 25),
])
def test_hours_expected_in_an_operating_day(market, day, hours):
    assert daily.expected_hours(market, day) == hours


def test_a_day_with_a_missing_hour_is_not_complete():
    stamps = pd.date_range("2026-12-20 06:00", periods=24, freq="h", tz="UTC")
    full = pd.DataFrame({"zone": "HB_NORTH", "ts_utc": stamps, "price": 1.0})
    for zone in daily.LOCATIONS["ercot"]:
        full = pd.concat([full, full.assign(zone=zone)]) if zone != "HB_NORTH" else full
    full = full.drop_duplicates(["zone", "ts_utc"])
    assert daily.missing_hours(full, "ercot", date(2026, 12, 20)) == 0
    short = full[~((full["zone"] == "LZ_WEST") & (full["ts_utc"] == stamps[5]))]
    assert daily.missing_hours(short, "ercot", date(2026, 12, 20)) == 1


def test_rows_outside_the_operating_day_are_dropped_by_day_rows():
    stamps = pd.date_range("2026-12-20 04:00", periods=30, freq="h", tz="UTC")
    rows = pd.DataFrame({"zone": "HB_NORTH", "ts_utc": stamps, "price": 1.0})
    kept = daily.day_rows(rows, "ercot", date(2026, 12, 20))
    assert kept["ts_utc"].min() == pd.Timestamp("2026-12-20 06:00", tz="UTC")
    assert len(kept) == 24


# ---------------------------------------------------------------------------------------------
# NYISO's 5-minute file, for days its hourly file is missing
# ---------------------------------------------------------------------------------------------

def frame(name: str) -> pd.DataFrame:
    return pd.read_csv(FIX / name)


def five_minute_rows(day: str, stamps: list[str], prices: list[float], zone: str = "HUD VL") -> pd.DataFrame:
    """A 5-minute file in NYISO's layout: one zone, each row stamped with the end of its interval."""
    return pd.DataFrame({
        "Time Stamp": [s if " " in s else f"{day} {s}" for s in stamps], "Name": zone, "PTID": 61758,
        "LBMP ($/MWHr)": prices, "Marginal Cost Losses ($/MWHr)": 0.0, "Marginal Cost Congestion ($/MWHr)": 0.0,
    })


def regular_stamps(first_hour: int, hours: int) -> list[str]:
    """Interval-end stamps for whole hours: 14:05:00, 14:10:00, and so on to the top of the last hour."""
    ends = pd.date_range(f"2026-07-22 {first_hour:02d}:05:00", periods=12 * hours, freq="5min")
    return [f"{e:%m/%d/%Y %H:%M:%S}" for e in ends]


def test_five_minute_rows_give_the_hourly_price_nyiso_publishes():
    built = daily.parse_nyiso_intervals(frame("nyiso_realtime_20260722.csv"))
    published = daily.parse_nyiso_frame(frame("nyiso_rtlbmp_20260722.csv"), "rt")
    both = published.merge(built, on=["zone", "ts_utc"], suffixes=("", "_built"))
    assert len(both) == len(published) == len(built) == 4          # two zones, two hours, and no PJM
    assert (both["price"] - both["price_built"]).abs().max() <= 0.01
    assert set(built["minutes"]) == {60}


def test_a_plain_mean_of_the_regular_intervals_would_be_wrong_in_that_file():
    raw = frame("nyiso_realtime_20260722.csv")
    stamp = pd.to_datetime(raw["Time Stamp"], format="%m/%d/%Y %H:%M:%S")
    hour = raw[(raw["Name"] == "LONGIL") & (stamp > "2026-07-22 13:00:00") & (stamp <= "2026-07-22 14:00:00")]
    regular = hour[(stamp[hour.index].dt.second == 0) & (stamp[hour.index].dt.minute % 5 == 0)]
    assert len(hour) == 15 and len(regular) == 12                  # three extra dispatch runs in the hour
    assert abs(regular["LBMP ($/MWHr)"].mean() - 95.33) > 1.5      # NYISO published $95.33
    built = daily.parse_nyiso_intervals(raw)
    assert price(built, "LONGIL", "2026-07-22 17:00") == pytest.approx(95.33, abs=0.01)


def test_each_row_counts_for_the_time_since_the_row_before():
    stamps = ["07/22/2026 14:03:27"] + regular_stamps(14, 1)
    raw = five_minute_rows("", stamps, [100.0] + [10.0] * 12)
    built = daily.parse_nyiso_intervals(raw)
    # the extra run stands for 207 seconds at $100 and the rest of the hour is at $10
    assert price(built, "HUD VL", "2026-07-22 18:00") == pytest.approx((100 * 207 + 10 * (3600 - 207)) / 3600)


def test_the_hour_the_clock_repeats_comes_out_as_two_hours():
    built = daily.parse_nyiso_intervals(frame("nyiso_realtime_20261101.csv"))
    published = daily.parse_nyiso_frame(frame("nyiso_rtlbmp_20261101.csv"), "rt")
    both = published.merge(built, on=["zone", "ts_utc"], suffixes=("", "_built"))
    assert len(both) == len(published) == len(built) == 8          # two zones, four hours
    assert (both["price"] - both["price_built"]).abs().max() <= 0.01
    # 1 a.m. daylight time and 1 a.m. standard time are an hour apart
    assert price(built, "HUD VL", "2026-11-01 05:00") == pytest.approx(30.75, abs=0.01)
    assert price(built, "HUD VL", "2026-11-01 06:00") == pytest.approx(31.52, abs=0.01)


def test_an_hour_with_a_long_hole_in_its_rows_is_left_out():
    stamps = regular_stamps(13, 3)
    keep = [s for s in stamps if not ("14:10:00" <= s[11:] <= "14:30:00")]      # the 14:35 row would stand for 30 minutes
    built = daily.parse_nyiso_intervals(five_minute_rows("", keep, [20.0] * len(keep)))
    hours = sorted(built["ts_utc"].dt.strftime("%H"))
    assert hours == ["17", "19"]                                    # 13:00 and 15:00 Eastern, and no 14:00


def test_a_single_missing_interval_does_not_cost_the_hour():
    stamps = [s for s in regular_stamps(14, 1) if s[11:] != "14:20:00"]
    prices = [10.0] * 3 + [40.0] + [10.0] * 7                       # the 14:25 row stands for ten minutes
    built = daily.parse_nyiso_intervals(five_minute_rows("", stamps, prices))
    assert price(built, "HUD VL", "2026-07-22 18:00") == pytest.approx((40 * 600 + 10 * 3000) / 3600)


def test_an_hour_the_file_stops_short_of_is_left_out():
    stamps = regular_stamps(13, 2)[:-4]                             # the file ends at 14:40
    built = daily.parse_nyiso_intervals(five_minute_rows("", stamps, [20.0] * len(stamps)))
    assert list(built["ts_utc"].dt.strftime("%H")) == ["17"]


def test_an_empty_five_minute_file_counts_as_not_posted():
    with pytest.raises(daily.NotPosted):
        daily.parse_nyiso_intervals(None)
    with pytest.raises(daily.NotPosted):
        daily.parse_nyiso_intervals(pd.DataFrame())
