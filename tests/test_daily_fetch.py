"""Fetching a day from each operator, with the network replaced by a table of addresses."""
from __future__ import annotations

import io
import json
import zipfile
from datetime import date, timedelta

import pandas as pd
import pytest

from ppf.ingest import daily, ercot, http

DAY = date(2026, 12, 20)


class Net:
    """Answers a request from a dict of address to content. Anything else is a 404."""

    def __init__(self, pages: dict | None = None):
        self.pages = dict(pages or {})
        self.asked: list[str] = []

    def __call__(self, url: str) -> bytes:
        self.asked.append(url)
        if url not in self.pages:
            raise RuntimeError(f"404 for {url}")
        page = self.pages[url]
        if isinstance(page, Exception):
            raise page
        return page if isinstance(page, bytes) else page.encode("utf-8")


def files_for(tmp_path, net: Net) -> daily.Files:
    return daily.Files(http.Cache(tmp_path / "raw"), fetch=net, sleep=lambda _: None)


def ercot_page(day: date, rows: int, minutes: int = 15) -> str:
    """The first `rows` rows of a day's page, a real-time one or, at 60 minutes, a day-ahead one."""
    points = list(ercot.POINTS)
    head = "".join(f"<th class='headerValueClass'>{c}</th>" for c in ["Oper Day", "Hour Ending" if minutes == 60 else "Interval Ending"] + points)
    body = []
    for i, label in enumerate(list(daily.ercot_labels(day, minutes))[:rows]):
        cells = [f"{day:%m/%d/%Y}", label] + [f"{20 + i / 100:.2f}"] * len(points)
        body.append("<tr>" + "".join(f"<td class='labelClassCenter'>{c}</td>" for c in cells) + "</tr>")
    return f"<html><table class='tableStyle'><tr>{head}</tr>{''.join(body)}</table></html>"


def nyiso_file(day: date, price: float = 30.0) -> str:
    lines = ['"Time Stamp","Name","PTID","LBMP ($/MWHr)","Marginal Cost Losses ($/MWHr)","Marginal Cost Congestion ($/MWHr)"']
    for hour in range(24):
        for i, zone in enumerate(daily.LOCATIONS["nyiso"]):
            lines.append(f'"{day:%m/%d/%Y} {hour:02d}:00","{zone}",{61750 + i},{price + hour:.2f},0.10,0.00')
    return "\n".join(lines) + "\n"


def spp_interval_file(end: pd.Timestamp, price: float) -> str:
    stamp = f"{end:%m/%d/%Y %H:%M:%S}"
    lines = ["Interval,GMTIntervalEnd,Settlement Location,Pnode,LMP,MLC,MCC,MEC,BAA"]
    for hub in ("SPPNORTH_HUB", "SPPSOUTH_HUB"):
        lines.append(f"{stamp},{stamp},{hub},{hub[:10]},{price:.4f},0,0,{price:.4f},SPP")
    return "\n".join(lines) + "\n"


def caiso_zip(first: date, last: date, value: str = "MW") -> bytes:
    start = daily.day_start("caiso", first)
    end = daily.day_start("caiso", last + timedelta(days=1))
    lines = [f"INTERVALSTARTTIME_GMT,NODE,LMP_TYPE,{value}"]
    for stamp in pd.date_range(start, end, freq="h", inclusive="left"):
        for node in daily.CAISO_HUBS:
            lines.append(f"{stamp:%Y-%m-%dT%H:%M:%S}-00:00,{node},LMP,40.5")
            lines.append(f"{stamp:%Y-%m-%dT%H:%M:%S}-00:00,{node},MCC,1.5")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("prices.csv", "\n".join(lines))
    return buf.getvalue()


# ---------------------------------------------------------------------------------------------

def test_only_operators_whose_terms_allow_it_are_read(tmp_path):
    assert daily.MARKETS == ["nyiso", "ercot", "spp", "caiso"]
    for market in ("pjm", "miso", "isone"):
        with pytest.raises(KeyError):
            daily.fetch_day(market, "da", DAY, files_for(tmp_path, Net()))


def test_a_day_nobody_has_posted_is_not_posted(tmp_path):
    with pytest.raises(daily.NotPosted):
        daily.fetch_day("ercot", "rt", DAY, files_for(tmp_path, Net()))


def test_a_server_error_is_not_mistaken_for_a_day_not_posted(tmp_path):
    net = Net({daily.ercot_url("da", DAY): RuntimeError("503 for somewhere")})
    with pytest.raises(RuntimeError, match="503"):
        daily.fetch_day("ercot", "da", DAY, files_for(tmp_path, net))


def test_a_file_for_the_wrong_day_is_refused(tmp_path):
    net = Net({daily.ercot_url("da", DAY): ercot_page(DAY - timedelta(days=1), 24, minutes=60)})
    with pytest.raises(daily.NotPosted):
        daily.fetch_day("ercot", "da", DAY, files_for(tmp_path, net))


def test_a_page_still_filling_in_is_asked_for_again_and_never_kept(tmp_path):
    url = daily.ercot_url("rt", DAY)
    net = Net({url: ercot_page(DAY, 40)})                    # ten hours of the day so far
    files = files_for(tmp_path, net)
    with pytest.raises(daily.NotPosted):
        daily.fetch_day("ercot", "rt", DAY, files)
    assert not list((tmp_path / "raw").rglob("*.html"))
    net.pages[url] = ercot_page(DAY, 96)
    rows, _ = daily.fetch_day("ercot", "rt", DAY, files)
    assert len(rows) == 24 * len(daily.LOCATIONS["ercot"])
    assert len(list((tmp_path / "raw").rglob("*.html"))) == 1


def test_a_file_already_kept_is_not_fetched_again(tmp_path):
    net = Net({daily.ercot_url("da", DAY): ercot_page(DAY, 24, minutes=60)})
    files = files_for(tmp_path, net)
    daily.fetch_day("ercot", "da", DAY, files)
    daily.fetch_day("ercot", "da", DAY, files)
    assert len(net.asked) == 1


def test_ercot_quarter_hours_become_hourly_means(tmp_path):
    net = Net({daily.ercot_url("rt", DAY): ercot_page(DAY, 96)})
    rows, version = daily.fetch_day("ercot", "rt", DAY, files_for(tmp_path, net))
    first = rows[(rows["zone"] == "HB_NORTH")].sort_values("ts_utc")["price"].iloc[0]
    assert first == pytest.approx((20.00 + 20.01 + 20.02 + 20.03) / 4)
    assert version == "first"


def test_an_old_day_with_a_hole_is_stored_as_it_is_and_a_recent_one_waits(tmp_path):
    net = Net({daily.ercot_url("rt", DAY): ercot_page(DAY, 80)})        # twenty hours of quarter-hours
    files = files_for(tmp_path, net)
    with pytest.raises(daily.NotPosted):
        daily.fetch_day("ercot", "rt", DAY, files)
    rows, _ = daily.fetch_day("ercot", "rt", DAY, files, partial=True)
    assert len(rows) == 20 * len(daily.LOCATIONS["ercot"])


def test_spp_reads_the_five_minute_files_while_the_days_file_is_not_posted(tmp_path):
    start = daily.day_start("spp", DAY)
    listing, pages = [], {}
    for i in range(288):
        end = start + pd.Timedelta(minutes=5 * (i + 1))
        path = f"/2026/12/By_Interval/20/RTBM-LMP-SL-{i:04d}.csv"
        listing.append({"name": path.rsplit("/", 1)[-1], "path": path, "type": "file"})
        pages[daily.spp_file_url("rt", path)] = spp_interval_file(end, float(i // 12))
    pages[daily.spp_interval_list_url(DAY)] = json.dumps(listing)
    rows, _ = daily.fetch_day("spp", "rt", DAY, files_for(tmp_path, Net(pages)))
    assert len(rows) == 24 * 2
    north = rows[rows["zone"] == "North Hub"].sort_values("ts_utc")
    assert list(north["price"]) == [float(h) for h in range(24)]       # each hour is the mean of its twelve files


def test_spp_day_ahead_has_no_five_minute_fallback(tmp_path):
    with pytest.raises(daily.NotPosted):
        daily.fetch_day("spp", "da", DAY, files_for(tmp_path, Net()))


def test_caiso_asks_from_pacific_midnight_in_summer_and_winter():
    assert "startdatetime=20260701T07:00-0000&enddatetime=20260702T07:00-0000" in daily.caiso_url("da", date(2026, 7, 1), date(2026, 7, 1))
    assert "startdatetime=20261220T08:00-0000&enddatetime=20261221T08:00-0000" in daily.caiso_url("rt", DAY, DAY)
    assert "queryname=PRC_INTVL_LMP" in daily.caiso_url("rt", DAY, DAY) and "market_run_id=RTM" in daily.caiso_url("rt", DAY, DAY)


def test_caiso_days_come_from_one_request_per_run_of_days(tmp_path):
    first, last = DAY - timedelta(days=4), DAY
    net = Net({daily.caiso_url("da", first, last): caiso_zip(first, last)})
    days = [first + timedelta(days=n) for n in range(5)]
    got = list(daily.fetch_days("caiso", "da", days, files_for(tmp_path, net), settled_before=DAY))
    assert [g[0] for g in got] == days
    assert len(net.asked) == 1
    assert all(len(rows) == 24 * 3 for _, rows, _ in got)


def test_long_runs_are_split_to_fit_one_request():
    days = [date(2026, 1, 1) + timedelta(days=n) for n in range(70)]
    runs = daily._runs(days, daily.OASIS_MAX_DAYS)
    assert [len(r) for r in runs] == [30, 30, 10]
    assert daily._runs([date(2026, 1, 1), date(2026, 1, 3)], 30) == [[date(2026, 1, 1)], [date(2026, 1, 3)]]


def test_days_not_posted_are_skipped_and_later_days_still_come(tmp_path):
    days = [DAY - timedelta(days=2), DAY - timedelta(days=1), DAY]
    net = Net({daily.ercot_url("da", days[0]): ercot_page(days[0], 24, minutes=60), daily.ercot_url("da", days[2]): ercot_page(days[2], 24, minutes=60)})
    got = list(daily.fetch_days("ercot", "da", days, files_for(tmp_path, net), settled_before=DAY - timedelta(days=3)))
    assert [g[0] for g in got] == [days[0], days[2]]


def test_nyiso_reads_the_monthly_zip_once_the_daily_file_is_gone(tmp_path):
    old = date(2026, 6, 15)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("20260615damlbmp_zone.csv", nyiso_file(old, 30.0))
        z.writestr("20260616damlbmp_zone.csv", nyiso_file(old + timedelta(days=1), 50.0))
    net = Net({"https://mis.nyiso.com/public/csv/damlbmp/20260601damlbmp_zone_csv.zip": buf.getvalue()})
    days = [old, old + timedelta(days=1)]
    got = list(daily.fetch_days("nyiso", "da", days, files_for(tmp_path, net), settled_before=DAY))
    assert [g[0] for g in got] == days
    assert got[1][1]["price"].min() == 50.0
    assert sum(u.endswith("_csv.zip") for u in net.asked) == 1          # the zip is read once for both days


def test_nyiso_prefers_the_daily_file(tmp_path):
    net = Net({daily.nyiso_url("rt", DAY): nyiso_file(DAY)})
    got = list(daily.fetch_days("nyiso", "rt", [DAY], files_for(tmp_path, net), settled_before=DAY))
    assert len(got) == 1 and len(got[0][1]) == 24 * 11
    assert len(net.asked) == 1


def test_spp_closed_month_comes_from_the_monthly_file(tmp_path):
    day = date(2025, 6, 10)
    hours = ",".join(f"HE{h:02d}" for h in range(1, 25))
    lines = [f"Date, Settlement Location Name, PNODE Name, Price Type, {hours}"]
    for d in pd.date_range("2025-06-01", "2025-07-01", freq="D"):
        for hub in ("SPPNORTH_HUB", "SPPSOUTH_HUB"):
            lines.append(f"{d:%Y/%m/%d},{hub},X,LMP," + ",".join(["12.5"] * 24))
    net = Net({daily.spp_month_url("rt", 2025, 6): "\n".join(lines)})
    got = list(daily.fetch_days("spp", "rt", [day], files_for(tmp_path, net), settled_before=DAY))
    assert len(got) == 1 and len(got[0][1]) == 24 * 2
    assert len(net.asked) == 1


# ---------------------------------------------------------------------------------------------
# NYISO days that are in no hourly file
# ---------------------------------------------------------------------------------------------

HOURLY_ZIP = "https://mis.nyiso.com/public/csv/rtlbmp/20260701rtlbmp_zone_csv.zip"
INTERVAL_ZIP = "https://mis.nyiso.com/public/csv/realtime/20260701realtime_zone_csv.zip"
LOST = date(2026, 7, 3)             # a day NYISO's hourly archive does not hold


def nyiso_interval_file(day: date, price: float = 30.0) -> str:
    """A day of 5-minute rows, each stamped with the end of its interval, priced `price` plus the hour."""
    lines = ['"Time Stamp","Name","PTID","LBMP ($/MWHr)","Marginal Cost Losses ($/MWHr)","Marginal Cost Congestion ($/MWHr)"']
    for end in pd.date_range(pd.Timestamp(day) + pd.Timedelta(minutes=5), periods=288, freq="5min"):
        hour = (end - pd.Timedelta(minutes=5)).hour
        for i, zone in enumerate(daily.LOCATIONS["nyiso"]):
            lines.append(f'"{end:%m/%d/%Y %H:%M:%S}","{zone}",{61750 + i},{price + hour:.2f},0.10,0.00')
    return "\n".join(lines) + "\n"


def nyiso_zip(members: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in members.items():
            z.writestr(name, text)
    return buf.getvalue()


def lost_day_net(hourly_days: list[date], interval_days: list[date]) -> Net:
    return Net({
        HOURLY_ZIP: nyiso_zip({f"{d:%Y%m%d}rtlbmp_zone.csv": nyiso_file(d, 50.0) for d in hourly_days}),
        INTERVAL_ZIP: nyiso_zip({f"{d:%Y%m%d}realtime_zone.csv": nyiso_interval_file(d, 70.0) for d in interval_days}),
    })


def test_nyiso_builds_an_old_day_from_five_minute_rows_when_no_hourly_file_has_it(tmp_path):
    net = lost_day_net([date(2026, 7, 19)], [LOST, date(2026, 7, 19)])
    got = list(daily.fetch_days("nyiso", "rt", [LOST], files_for(tmp_path, net), settled_before=DAY))
    assert [(g[0], g[2]) for g in got] == [(LOST, daily.INTERVALS)]
    rows = got[0][1]
    assert len(rows) == 24 * 11
    first_hour = rows[rows["ts_utc"] == pd.Timestamp("2026-07-03 04:00", tz="UTC")]      # midnight Eastern
    assert first_hour["price"].tolist() == pytest.approx([70.0] * 11)


def test_nyiso_takes_the_hourly_archive_when_it_has_the_day(tmp_path):
    net = lost_day_net([LOST], [LOST])
    got = list(daily.fetch_days("nyiso", "rt", [LOST], files_for(tmp_path, net), settled_before=DAY))
    assert [(g[0], g[2]) for g in got] == [(LOST, daily.FIRST)]
    assert got[0][1]["price"].min() == 50.0
    assert INTERVAL_ZIP not in net.asked


def test_nyiso_leaves_a_recent_day_for_its_hourly_file(tmp_path):
    net = lost_day_net([], [LOST])
    got = list(daily.fetch_days("nyiso", "rt", [LOST], files_for(tmp_path, net), settled_before=LOST))
    assert got == []
    assert INTERVAL_ZIP not in net.asked


def test_nyiso_day_ahead_is_never_built_from_five_minute_rows(tmp_path):
    net = lost_day_net([], [LOST])
    got = list(daily.fetch_days("nyiso", "da", [LOST], files_for(tmp_path, net), settled_before=DAY))
    assert got == []
    assert INTERVAL_ZIP not in net.asked


def test_nyiso_reads_the_five_minute_archive_once_for_several_days(tmp_path):
    days = [LOST, LOST + timedelta(days=1), LOST + timedelta(days=2)]
    net = lost_day_net([], days[:2])
    got = list(daily.fetch_days("nyiso", "rt", days, files_for(tmp_path, net), settled_before=DAY))
    assert [g[0] for g in got] == days[:2]                              # the third day is in neither archive
    assert net.asked.count(INTERVAL_ZIP) == 1


FALL_BACK = date(2021, 11, 7)       # the 25-hour day in the fixture of ERCOT's yearly day-ahead file
YEAR_DOC = "814918746"


def ercot_year_net(page: str) -> Net:
    from pathlib import Path
    listing = {"ListDocsByRptTypeRes": {"DocumentList": [{"Document": {"FriendlyName": "DAMLZHBSPP_2021", "DocID": YEAR_DOC}}]}}
    year_file = (Path(__file__).parent / "fixtures" / "ercot" / "DAMLZHBSPP_2021.zip").read_bytes()
    return Net({daily.ercot_url("da", FALL_BACK): page,
                ercot.LIST_URL.format(report=ercot.REPORTS["da"]): json.dumps(listing),
                ercot.download_url(YEAR_DOC): year_file})


def test_ercot_day_ahead_comes_from_the_yearly_file_when_its_page_has_no_table(tmp_path):
    net = ercot_year_net("<html><body>nothing here</body></html>")
    got = list(daily.fetch_days("ercot", "da", [FALL_BACK], files_for(tmp_path, net), settled_before=date(2021, 12, 1)))
    assert [(day, version) for day, _, version in got] == [(FALL_BACK, daily.FIRST)]
    rows = got[0][1]
    assert set(rows["zone"]) == set(daily.LOCATIONS["ercot"])
    assert rows.groupby("zone").size().eq(25).all()          # the repeated hour is there
    assert rows["ts_utc"].min() == pd.Timestamp("2021-11-07 05:00", tz="UTC")
    assert rows["ts_utc"].max() == pd.Timestamp("2021-11-08 05:00", tz="UTC")
    assert rows["price"].notna().all()


def test_ercot_page_is_preferred_to_the_yearly_file(tmp_path):
    net = ercot_year_net(ercot_page(FALL_BACK, 25, minutes=60))
    got = list(daily.fetch_days("ercot", "da", [FALL_BACK], files_for(tmp_path, net), settled_before=date(2021, 12, 1)))
    assert len(got) == 1 and len(net.asked) == 1


def test_a_recent_ercot_day_waits_for_its_page(tmp_path):
    net = ercot_year_net("<html><body>nothing here</body></html>")
    got = list(daily.fetch_days("ercot", "da", [FALL_BACK], files_for(tmp_path, net), settled_before=FALL_BACK))
    assert got == [] and len(net.asked) == 1


def test_ercot_real_time_has_no_yearly_fallback(tmp_path):
    net = ercot_year_net("")
    net.pages[daily.ercot_url("rt", FALL_BACK)] = "<html><body>nothing here</body></html>"
    got = list(daily.fetch_days("ercot", "rt", [FALL_BACK], files_for(tmp_path, net), settled_before=date(2021, 12, 1)))
    assert got == []
