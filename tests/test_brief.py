"""The weekly fact sheet: the three biggest events, what the daily rules say about them, and what they leave open."""
import json
from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest

from ppf import brief, causes_live as cl, live, notes
from ppf.results import Results
from test_causes_live import AT, Study, prices_of, quiet, spp, store_texas, texas_hour, texas_runs, utc, with_hour

NOW = utc("2026-12-22 15:30")
WEEK = (date(2026, 12, 14), date(2026, 12, 20))


def store(tmp_path, t, market="spp", rename=None):
    prices = prices_of(t)
    live.write_history("prices", market, prices if rename is None else prices.assign(zone=lambda d: d["zone"].map(rename)), tmp_path)
    if market == "spp":
        cl.write_history("spp", t, tmp_path)


def sheet(tmp_path, day=WEEK[1], study=Study) -> str:
    return brief.make(day, None, tmp_path, NOW, study, quiet, resamples=200, markets_=("spp", "ercot"))


def test_any_day_picks_its_monday_to_sunday():
    assert brief.week_of(date(2026, 12, 20)) == brief.week_of(date(2026, 12, 14)) == brief.week_of(date(2026, 12, 17)) == WEEK
    assert brief.week_of(date(2027, 1, 1)) == (date(2026, 12, 28), date(2027, 1, 3))


def test_a_named_line_is_given_with_its_dollars_its_range_and_what_is_left_over(tmp_path):
    store(tmp_path, with_hour(spp(), AT, line=-900.0))
    text = sheet(tmp_path)
    assert text.startswith("# Fact sheet: December 14 to 20, 2026\n")
    assert "SPP, South Hub, December 20, 2026" in text and "December 20 at 6:00 p.m." in text
    assert "Local." in text and "AAA to BBB" in text and "Not accounted for" in text
    dollars = next(x for x in text.splitlines() if "AAA to BBB" in x)
    assert "$36" in dollars and " to $" in dollars
    assert "RTBM-DAILY-BC-20261220.csv" in text and "RTBM-LMP-DAILY-SL-20261220.csv" in text


def test_a_line_with_a_plain_name_starts_its_bullet_with_a_capital():
    event = SimpleNamespace(zone="NP-15", start_utc=utc("2026-11-19 04:00"), end_utc=utc("2026-11-19 05:00"), size=396.0, hours=1, peak=445.0,
                            peak_utc=utc("2026-11-19 04:00"), usual=50.0, locations=1)
    line = {"line": "30055_GATES1 _500_30060_MIDWAY _500_BR_1 _1", "together": [], "dollars": 177.0, "low": 159.0, "high": 188.0}
    answer = {"kind": "both", "congestion_above": 188.0, "shared_above": 208.0, "lines": [line], "named": True, "unexplained": 11.0, "congestion": 188.0, "reserves": None}
    text, left = brief._event(1, "caiso", event, answer, None)
    assert "- A line along the San Joaquin Valley (Gates to Midway, 500 kV): $177 of the congestion charge, with a range of $159 to $188." in text and left is None


class Folders:
    """SPP's folder lists for December 2026, with one daily reserve file that was never posted."""

    def __init__(self, broken=False):
        self.broken, self.asked = broken, []

    def raw(self, url):
        self.asked.append(url)
        if self.broken:
            raise RuntimeError("500 from SPP")
        name = next(n for f, n in (("rtbm-mcp", "RTBM-MCP-DAILY"), ("rtbm-binding", "RTBM-DAILY-BC"), ("rtbm-lmp", "RTBM-LMP-DAILY-SL")) if f in url)
        days = [d for d in range(1, 32) if not (name == "RTBM-MCP-DAILY" and d == 10)]
        return json.dumps([{"name": f"{name}-202612{d:02d}.csv", "type": "file"} for d in days]).encode()


def test_a_daily_file_spp_never_posted_is_replaced_by_its_page_and_folder():
    files = Folders()
    links = dict(brief.links("spp", date(2026, 12, 10), date(2026, 12, 11), files))
    assert links["reserve prices for December 10, in the folder 2026/12/By_Interval/10"] == "https://portal.spp.org/pages/rtbm-mcp"
    assert links["reserve prices for December 11"].endswith("RTBM-MCP-DAILY-20261211.csv") and links["line costs for December 10"].endswith("RTBM-DAILY-BC-20261210.csv")
    assert len(links) == 6 and len(files.asked) == 3                       # one list a series and month


def test_the_files_are_linked_as_named_when_spps_lists_cannot_be_read():
    plain = brief.links("spp", date(2026, 12, 10), date(2026, 12, 10))
    assert brief.links("spp", date(2026, 12, 10), date(2026, 12, 10), Folders(broken=True)) == plain
    assert [url.rsplit("%2F", 1)[-1] for _, url in plain] == ["RTBM-LMP-DAILY-SL-20261210.csv", "RTBM-DAILY-BC-20261210.csv", "RTBM-MCP-DAILY-20261210.csv"]


def test_the_three_biggest_are_kept_across_markets_and_the_rest_are_counted(tmp_path):
    t = spp()
    for n, (hours_back, line) in enumerate([(0, -900.0), (30, -1500.0), (60, -1200.0), (90, -800.0)]):
        t = with_hour(t, AT - pd.Timedelta(hours=hours_back), line=line)
    store(tmp_path, t)
    text = sheet(tmp_path)
    sizes = [int(x.split("$")[1].split(" ")[0].replace(",", "")) for x in text.splitlines() if x.startswith("- Size:")]
    assert len(sizes) == 3 and sizes == sorted(sizes, reverse=True) and sizes[0] > 500
    assert "SPP had 1 more" in text


def test_a_texas_event_gets_its_kind_and_says_that_its_lines_were_not_checked(tmp_path):
    store_texas(tmp_path, texas_hour(texas_runs(date(2026, 12, 14), 7), energy=600.0, west=900.0))
    text = sheet(tmp_path)
    assert "ERCOT, West zone, December 20, 2026" in text and "Both local and market-wide." in text
    assert "- The line behind it was not checked: ERCOT's open page keeps what each line's limit cost for only seven days." in text
    assert "Not explained by public data" not in text
    left = text.split("## What it could not explain")[1]
    assert "ERCOT, West zone, December 20, 2026: the line behind it was not checked. ERCOT's open page keeps" in left


def test_a_texas_event_in_the_hours_kept_from_before_its_runs_is_split_too(tmp_path):
    from ppf import causes_data, live
    parts, reserve = causes_data.ercot_run_hours(texas_hour(texas_runs(date(2026, 11, 5), 46), energy=600.0, west=900.0))
    cl.write_texas_history(parts, reserve, tmp_path)
    live.write_history("prices", "ercot", parts.assign(da=parts["price"], rt=parts["price"])[["zone", "ts_utc", "da", "rt"]], tmp_path)
    text = sheet(tmp_path)
    assert "ERCOT, West zone, December 20, 2026" in text and "Both local and market-wide." in text and "No explanation" not in text


def test_a_texas_event_whose_price_was_never_split_has_no_explanation(tmp_path):
    store(tmp_path, with_hour(spp(), AT, line=-1900.0), "ercot", {"South Hub": "LZ_SOUTH", "North Hub": "HB_NORTH"})
    text = sheet(tmp_path)
    assert "ERCOT, South zone" in text and "No explanation: the files for these days are not stored, or could not be read." in text


def test_an_event_that_misses_the_bar_is_listed_under_what_could_not_be_explained(tmp_path):
    t = with_hour(spp(), AT, line=-900.0)
    t = cl.Tables(t.parts, t.lines[t.lines["ts_utc"] != AT], t.hours)           # the charge is there and the line is not
    store(tmp_path, t)
    text = sheet(tmp_path)
    left = text.split("## What it could not explain")[1]
    assert "South Hub, December 20, 2026" in left and "add up to" in left


class Weak:
    """A study whose forward fits never followed the market well."""
    @staticmethod
    def value(key):
        return 0.3 if key.endswith(".r2") else Study.value(key)


def test_a_market_whose_fit_is_too_weak_to_name_any_line_is_said_to_be_one(tmp_path):
    store(tmp_path, with_hour(spp(), AT, line=-900.0))
    left = sheet(tmp_path, study=Weak).split("## What it could not explain")[1]
    assert "explained too little" in left and "AAA to BBB" not in left


def test_the_places_of_a_market_are_called_what_they_are():
    assert (brief.spots("nyiso", 11), brief.spots("nyiso", 1), brief.spots("caiso", 3)) == ("zones", "zone", "hubs")
    assert (brief.spots("ercot", 15), brief.spots("ercot", 1)) == ("hubs and zones", "hub or zone")


def test_a_week_with_no_spike_is_a_short_sheet(tmp_path):
    store(tmp_path, spp())
    text = sheet(tmp_path)
    assert "No location in any market had a spike" in text and "## The week in each market" in text


def test_a_day_whose_files_are_not_stored_is_named_and_the_sheet_is_still_made(tmp_path):
    t = with_hour(spp(), AT, line=-900.0)
    live.write_history("prices", "spp", prices_of(t), tmp_path)
    assert "the files for these days are not stored" in sheet(tmp_path)


def test_a_note_can_use_any_number_on_the_sheet(tmp_path):
    store(tmp_path, with_hour(spp(), AT, line=-900.0))
    folder = tmp_path / "notes"
    path = brief.write(WEEK[1], None, tmp_path, NOW, Study, quiet, resamples=200, markets_=("spp",), folder=folder)
    assert path == folder / "facts" / "2026-12-14.md"
    size = next(x for x in path.read_text(encoding="utf-8").splitlines() if x.startswith("- Size:")).split(" ")[2]
    (folder / "2026-12-21.md").write_text(f"# One evening\n\nIt cost {size} more than usual.", encoding="utf-8")
    assert len(notes.read(folder, Results(tmp_path / "none.json"))) == 1


def test_a_week_the_store_does_not_reach_is_refused(tmp_path):
    store(tmp_path, spp())
    with pytest.raises(ValueError, match="no prices"):
        brief.make(date(2019, 1, 1), None, tmp_path, NOW, Study, quiet, markets_=("spp",))
