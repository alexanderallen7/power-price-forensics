"""Past months of ERCOT's reports by dispatch run. No test here talks to ERCOT."""
import io
import zipfile
from datetime import date

import pandas as pd
import pytest

from ppf.ingest import ercot_archive, ercot_past, http

PRICES = "SCEDTimestamp,RepeatedHourFlag,SettlementPoint,LMP"
LIMITS = ("SCEDTimeStamp,RepeatedHourFlag,ConstraintID,ConstraintName,ContingencyName,ShadowPrice,MaxShadowPrice,Limit,Value,ViolatedMW,"
          "FromStation,ToStation,FromStationkV,ToStationkV,CCTStatus")


def posting(number, day, clock, stem, *lines, end="\r\n"):
    """One file as ERCOT posts it: a zip of its own with one CSV inside."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(f"cdr.0001.0000000000000000.{day}.{clock}.{stem}.csv", end.join(lines))
    return f"{number}.cdr.0001.0000000000000000.{day}.{clock}123.{stem}_csv.zip", out.getvalue()


def bundle(*postings):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, content in postings:
            z.writestr(name, content)
    return out.getvalue()


def members(content):
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        return [z.read(n).decode() for n in z.namelist()]


def test_a_month_of_prices_keeps_the_hubs_and_zones_as_ercot_wrote_them():
    first = posting(1, "20210201", "000028", "LMP", PRICES, "02/01/2021 00:00:23,N,AEEC,       -6.00", "02/01/2021 00:00:23,N,HB_PAN,       -6.00",
                    "02/01/2021 00:00:23,N,LZ_WEST,       17.40", "")
    second = posting(2, "20210201", "000528", "LMP", PRICES, "02/01/2021 00:05:21,N,ALVIN_RN,       17.43", "02/01/2021 00:05:21,N,HB_PAN,       -5.00")
    kept = ercot_past.pack("lmp", [bundle(second, first)])
    assert members(kept) == [PRICES + "\n02/01/2021 00:00:23,N,HB_PAN,       -6.00\n02/01/2021 00:00:23,N,LZ_WEST,       17.40\n02/01/2021 00:05:21,N,HB_PAN,       -5.00\n"]


def test_a_month_of_line_costs_keeps_every_row_in_the_order_they_were_posted():
    row = "01/31/2021 23:55:16,N,9,CELANE_KLEBER1_1,SN_SLON5,36.19836,3500,203.3,203.3,0,CELANEBI,KLEBERG,138,138,NONCOMP"
    later = "02/01/2021 00:55:16,N,6,RV_RH,BASE CASE,29.33175,9251,127.9,127.9,0,,,0,0,NONCOMP"
    kept = ercot_past.pack("limits", [bundle(posting(2, "20210201", "010501", "B", LIMITS, later), posting(1, "20210201", "000501", "B", LIMITS, row))])
    assert members(kept) == ["\n".join([LIMITS, row, later]) + "\n"]


def test_files_with_other_columns_are_kept_apart():
    old, new = posting(1, "20251204", "000501", "B", "a,b", "1,2"), posting(2, "20251205", "000501", "B", "a,b,c", "3,4,5")
    kept = ercot_past.pack("limits", [bundle(old), bundle(new)])
    assert members(kept) == ["a,b\n1,2\n", "a,b,c\n3,4,5\n"]


def test_the_same_files_make_the_same_bytes():
    files = [bundle(posting(1, "20210201", "000028", "LMP", PRICES, "02/01/2021 00:00:23,N,HB_PAN,       -6.00"))]
    assert ercot_past.pack("lmp", files) == ercot_past.pack("lmp", files)


def test_a_kept_month_is_read_with_the_parsers_of_the_daily_files(tmp_path):
    rows = ["01/31/2021 23:55:16,N,9,CELANE_KLEBER1_1,SN_SLON5,36.19836,3500,203.3,203.3,0,CELANEBI,KLEBERG,138,138,NONCOMP",
            "01/31/2021 23:55:16,N,8,I_DUPP_I_DUPS2_1,SOXYIN28,0,3500,210.6,111.6,-99,I_DUPP1,I_DUPSW,138,138,NONCOMP"]
    lines = ercot_past.read_month("limits", ercot_past.pack("limits", [bundle(posting(1, "20210201", "000501", "B", LIMITS, *rows))]))
    assert lines[["name", "contingency", "cost"]].values.tolist() == [["CELANE_KLEBER1_1", "SN_SLON5", 36.19836]]      # the other limit cost nothing
    assert lines["run_utc"].tolist() == [pd.Timestamp("2021-02-01 05:55:16", tz="UTC")]
    wide = "SCEDTimestamp,RepeatedHourFlag,SettlementPoint,LMP,More"
    prices = ercot_past.read_month("lmp", ercot_past.pack("lmp", [bundle(
        posting(1, "20210201", "000028", "LMP", PRICES, "02/01/2021 00:00:23,N,HB_PAN,       -6.00", "02/01/2021 00:00:23,N,HB_BUSAVG,       17.40"),
        posting(2, "20210201", "000528", "LMP", wide, "02/01/2021 00:05:21,N,LZ_WEST,        3.50,x"))]))
    assert prices[["zone", "price"]].values.tolist() == [["HB_PAN", -6.0], ["LZ_WEST", 3.5]]                 # the average of hubs is not one of the study's places


def test_the_second_pass_of_a_repeated_hour_is_kept_apart():
    rows = ["11/07/2021 01:55:16,N,LZ_WEST,1.00", "11/07/2021 01:55:16,Y,LZ_WEST,2.00"]
    prices = ercot_past.read_month("lmp", ercot_past.pack("lmp", [bundle(posting(1, "20211107", "015528", "LMP", PRICES, *rows))]))
    assert prices["run_utc"].tolist() == [pd.Timestamp("2021-11-07 06:55:16", tz="UTC"), pd.Timestamp("2021-11-07 07:55:16", tz="UTC")]


class Archive:
    """Stands in for ERCOT's archive: monthly files for some months, single files for the rest."""

    def __init__(self, months, singles):
        self.months, self.singles, self.asked = months, singles, []

    def listed(self, report, kind, since=None, until=None):
        self.asked.append((report, kind, since, until))
        if kind == "bundle":
            return [ercot_archive.File(n, f"{report}_{key}", pd.Timestamp(key)) for n, key in enumerate(self.months)]
        return [ercot_archive.File(n, name, pd.Timestamp(name.split(".")[4])) for n, (name, _) in enumerate(self.singles)]

    def month(self, report, doc_id):
        self.asked.append((report, doc_id))
        return self.months[list(self.months)[doc_id]]

    def download(self, report, doc_ids):
        self.asked.append((report, list(doc_ids)))
        return bundle(*[self.singles[n] for n in doc_ids])


def test_only_missing_months_are_asked_for_and_a_month_without_a_file_comes_from_single_ones(tmp_path, monkeypatch):
    row = "{},N,6,RV_RH,BASE CASE,29.3,9251,127.9,127.9,0,,,0,0,NONCOMP".format
    post = lambda n, day: posting(n, day, "000501", "B", LIMITS, row(f"{day[4:6]}/{day[6:]}/{day[:4]} 00:00:16"))           # noqa: E731
    monkeypatch.setattr(ercot_past, "REPORTS", {"limits": "NP6-86-CD"})
    monkeypatch.setattr(ercot_archive, "MOST_FILES", 2)
    ercot = Archive({"2026-10": bundle(post(1, "20261001")), "2026-11": bundle(post(2, "20261101"))}, [post(n, f"202612{n:02d}") for n in (1, 2, 3)])
    cache, months = http.Cache(tmp_path), [(2026, 10), (2026, 11), (2026, 12)]
    cache.get("held", ercot_past.raw_path("limits", 2026, 10), fetch=lambda _: b"held")
    ercot_past.ingest(cache, lambda: ercot, months, date(2026, 12, 26), log=lambda *a: None)
    assert cache.get("", ercot_past.raw_path("limits", 2026, 10)) == b"held"                                    # never asked for twice
    assert ("NP6-86-CD", 1) in ercot.asked and ("NP6-86-CD", 0) not in ercot.asked
    december = ercot_past.read_month("limits", cache.get("", ercot_past.raw_path("limits", 2026, 12)))
    assert len(december) == 3 and [a[1] for a in ercot.asked if isinstance(a[1], list)] == [[0, 1], [2]]        # no more than ERCOT sends at a time
    since, until = next(a[2:] for a in ercot.asked if a[1] == "archive")
    assert (since, until) == (pd.Timestamp("2026-12-01"), pd.Timestamp("2026-12-28"))                           # what a day held is posted through the day after


def test_nothing_is_asked_of_ercot_when_every_month_is_held(tmp_path, monkeypatch):
    monkeypatch.setattr(ercot_past, "REPORTS", {"limits": "NP6-86-CD"})
    cache = http.Cache(tmp_path)
    cache.get("held", ercot_past.raw_path("limits", 2026, 10), fetch=lambda _: b"held")

    def signed_in():
        raise AssertionError("the account was asked for")
    ercot_past.ingest(cache, signed_in, [(2026, 10)], date(2026, 12, 26), log=lambda *a: None)


def test_files_are_put_in_order_whether_or_not_their_names_go_past_the_second():
    late, early = posting(1, "20250101", "000600", "B", "a", "2"), posting(2, "20250101", "000500", "B", "a", "1")
    short = [(name.replace("00123.", "00."), content) for name, content in (late, early)]
    assert ".20250101.000600." in short[0][0]                            # as ERCOT writes them since 2025
    assert members(ercot_past.pack("limits", [bundle(*short)])) == ["a\n1\n2\n"]


def test_a_file_without_a_posting_time_in_its_name_is_refused():
    with pytest.raises(ValueError, match="posting time"):
        ercot_past.pack("limits", [bundle(("odd.zip", posting(1, "20210201", "000501", "B", "a", "1")[1]))])


# --- reports by hour: wind, solar and plants out ----------------------------------------------

WIND_2021 = "DELIVERY_DATE,HOUR_ENDING,ACTUAL_SYSTEM_WIDE,COP_HSL_SYSTEM_WIDE,STWPF_SYSTEM_WIDE,WGRPP_SYSTEM_WIDE,DSTFlag"
WIND_NOW = "DELIVERY_DATE,HOUR_ENDING,SYSTEM_WIDE_GEN,COP_HSL_SYSTEM_WIDE,STWPF_SYSTEM_WIDE,WGRPP_SYSTEM_WIDE,SYSTEM_WIDE_HSL,DSTFlag"
OUT_2021 = "Date,HourEnding,TotalResourceMW,TotalIRRMW,TotalNewEquipResourceMW"


def test_a_days_wind_is_forecast_before_ten_the_morning_before_and_read_the_night_after():
    """Of a day's postings two are kept: the last one before ten, for the next day's hours, and the last of all, for the day before's."""
    rows = lambda n: [f"02/{d}/2021,01,{'' if d == '11' else 100 + n},9,{200 + n},9,N" for d in ("09", "10", "11")]        # noqa: E731
    post = [posting(n, "20210210", clock, "W", WIND_2021, *rows(n)) for n, clock in enumerate(("085500", "095500", "105500", "235500"))]
    kept = ercot_past.pack("wind", [bundle(*post)])
    assert sorted(members(kept)) == sorted([f"{WIND_2021}\n02/11/2021,01,,9,201,9,N\n", f"{WIND_2021}\n02/09/2021,01,103,9,203,9,N\n"])
    read = ercot_past.read_month("wind", kept).set_index("ts_utc")
    assert read.loc[pd.Timestamp("2021-02-11 06:00", tz="UTC"), "wind_forecast"] == 201
    before = read.loc[pd.Timestamp("2021-02-09 06:00", tz="UTC")]
    assert before["wind"] == 103 and pd.isna(before["wind_could"]) and pd.isna(before["wind_forecast"])          # in 2021 the file gave what ran and no more


def test_what_wind_could_have_produced_is_read_where_the_file_gives_it():
    ahead = posting(1, "20261225", "095500", "W", WIND_NOW, "12/26/2026,13,,9,26000,9,,N")
    after = posting(2, "20261227", "235500", "W", WIND_NOW, "12/26/2026,13,21520.86,9,9,9,27843.61,N")
    row, = ercot_past.read_month("wind", ercot_past.pack("wind", [bundle(ahead, after)])).itertuples()
    assert (row.wind, row.wind_could, row.wind_forecast) == (21520.86, 27843.61, 26000)


def test_plants_out_in_an_hour_are_read_from_the_report_posted_as_it_began():
    """In 2021 a report listed only the hours still to come, so the last one of a day has nothing on that day."""
    first = posting(1, "20210210", "100117", "O", OUT_2021, "02/10/2021,11,12558,10701,3331", "02/10/2021,12,12500,10701,3331")
    second = posting(2, "20210210", "110127", "O", OUT_2021, "02/10/2021,12,12400,10700,3300", "02/10/2021,13,12300,10700,3300")
    kept = ercot_past.pack("outages", [bundle(first, second)])
    assert members(kept) == [f"{OUT_2021}\n02/10/2021,11,12558,10701,3331\n02/10/2021,12,12400,10700,3300\n"]
    assert ercot_past.read_month("outages", kept)[["ts_utc", "out"]].values.tolist() == [[pd.Timestamp("2021-02-10 16:00", tz="UTC"), 12558], [pd.Timestamp("2021-02-10 17:00", tz="UTC"), 12400]]


def test_only_the_postings_that_are_kept_are_asked_for(tmp_path, monkeypatch):
    monkeypatch.setattr(ercot_past, "REPORTS", {"wind": "NP4-732-CD"})
    singles = [posting(n, "20261201", clock, "W", WIND_NOW, "11/30/2026,01,5,9,6,9,7,N", "12/02/2026,01,,9,8,9,,N") for n, clock in enumerate(("005500", "095500", "105500", "235500"))]
    ercot = Archive({}, singles)
    monkeypatch.setattr(ercot, "listed", lambda report, kind, since=None, until=None: [] if kind == "bundle" else [
        ercot_archive.File(n, name, pd.to_datetime("".join(name.split(".")[4:6]), format="%Y%m%d%H%M%S%f")) for n, (name, _) in enumerate(singles)])
    cache = http.Cache(tmp_path)
    ercot_past.ingest(cache, lambda: ercot, [(2026, 12)], date(2026, 12, 26), log=lambda *a: None)
    assert ercot.asked == [("NP4-732-CD", [1, 3])]
    read = ercot_past.read_month("wind", cache.get("", ercot_past.raw_path("wind", 2026, 12)))
    assert read["wind_could"].dropna().tolist() == [7] and read["wind_forecast"].dropna().tolist() == [8]
