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
    kept = ercot_past.pack([bundle(second, first)], ercot_past.KEEP["lmp"])
    assert members(kept) == [PRICES + "\n02/01/2021 00:00:23,N,HB_PAN,       -6.00\n02/01/2021 00:00:23,N,LZ_WEST,       17.40\n02/01/2021 00:05:21,N,HB_PAN,       -5.00\n"]


def test_a_month_of_line_costs_keeps_every_row_in_the_order_they_were_posted():
    row = "01/31/2021 23:55:16,N,9,CELANE_KLEBER1_1,SN_SLON5,36.19836,3500,203.3,203.3,0,CELANEBI,KLEBERG,138,138,NONCOMP"
    later = "02/01/2021 00:55:16,N,6,RV_RH,BASE CASE,29.33175,9251,127.9,127.9,0,,,0,0,NONCOMP"
    kept = ercot_past.pack([bundle(posting(2, "20210201", "010501", "B", LIMITS, later), posting(1, "20210201", "000501", "B", LIMITS, row))], ercot_past.KEEP["limits"])
    assert members(kept) == ["\n".join([LIMITS, row, later]) + "\n"]


def test_files_with_other_columns_are_kept_apart():
    old, new = posting(1, "20251204", "000501", "B", "a,b", "1,2"), posting(2, "20251205", "000501", "B", "a,b,c", "3,4,5")
    kept = ercot_past.pack([bundle(old), bundle(new)], None)
    assert members(kept) == ["a,b\n1,2\n", "a,b,c\n3,4,5\n"]


def test_the_same_files_make_the_same_bytes():
    files = [bundle(posting(1, "20210201", "000028", "LMP", PRICES, "02/01/2021 00:00:23,N,HB_PAN,       -6.00"))]
    assert ercot_past.pack(files, ercot_past.KEEP["lmp"]) == ercot_past.pack(files, ercot_past.KEEP["lmp"])


def test_a_kept_month_is_read_with_the_parsers_of_the_daily_files(tmp_path):
    rows = ["01/31/2021 23:55:16,N,9,CELANE_KLEBER1_1,SN_SLON5,36.19836,3500,203.3,203.3,0,CELANEBI,KLEBERG,138,138,NONCOMP",
            "01/31/2021 23:55:16,N,8,I_DUPP_I_DUPS2_1,SOXYIN28,0,3500,210.6,111.6,-99,I_DUPP1,I_DUPSW,138,138,NONCOMP"]
    lines = ercot_past.read_month("limits", ercot_past.pack([bundle(posting(1, "20210201", "000501", "B", LIMITS, *rows))], None))
    assert lines[["name", "contingency", "cost"]].values.tolist() == [["CELANE_KLEBER1_1", "SN_SLON5", 36.19836]]      # the other limit cost nothing
    assert lines["run_utc"].tolist() == [pd.Timestamp("2021-02-01 05:55:16", tz="UTC")]
    wide = "SCEDTimestamp,RepeatedHourFlag,SettlementPoint,LMP,More"
    prices = ercot_past.read_month("lmp", ercot_past.pack([bundle(
        posting(1, "20210201", "000028", "LMP", PRICES, "02/01/2021 00:00:23,N,HB_PAN,       -6.00", "02/01/2021 00:00:23,N,HB_BUSAVG,       17.40"),
        posting(2, "20210201", "000528", "LMP", wide, "02/01/2021 00:05:21,N,LZ_WEST,        3.50,x"))], ercot_past.KEEP["lmp"]))
    assert prices[["zone", "price"]].values.tolist() == [["HB_PAN", -6.0], ["LZ_WEST", 3.5]]                 # the average of hubs is not one of the study's places


def test_the_second_pass_of_a_repeated_hour_is_kept_apart():
    rows = ["11/07/2021 01:55:16,N,LZ_WEST,1.00", "11/07/2021 01:55:16,Y,LZ_WEST,2.00"]
    prices = ercot_past.read_month("lmp", ercot_past.pack([bundle(posting(1, "20211107", "015528", "LMP", PRICES, *rows))], None))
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
    assert (since, until) == (pd.Timestamp("2026-12-01"), pd.Timestamp("2026-12-27 01:00"))                     # the last hour's limits are posted after midnight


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
    assert members(ercot_past.pack([bundle(*short)], None)) == ["a\n1\n2\n"]


def test_a_file_without_a_posting_time_in_its_name_is_refused():
    with pytest.raises(ValueError, match="posting time"):
        ercot_past.pack([bundle(("odd.zip", posting(1, "20210201", "000501", "B", "a", "1")[1]))], None)
