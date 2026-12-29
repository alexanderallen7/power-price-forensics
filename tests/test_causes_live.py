"""The daily page's explanations: the store behind them, what they may see, and what happens when a file fails."""
import io
import json
import zipfile
from datetime import date

import numpy as np
import pandas as pd
import pytest

from ppf import causes, causes_live as cl, live, markets, weights
from ppf.ingest import daily, spp_causes
from ppf.results import Results

utc = lambda s: pd.Timestamp(s, tz="UTC")
quiet = lambda *_: None
TZ = "America/Chicago"
DAY = pd.Timestamp("2026-12-20")


# --- a small SPP with one line that matters ---------------------------------------------------

def spp(days: int = 185, last=DAY, weight: float = 0.4, seed: int = 5) -> cl.Tables:
    """Hourly parts, line costs and reserve prices in which South Hub's congestion is -0.4 times the cost
    of one line plus a little of another."""
    rng = np.random.default_rng(seed)
    start = (pd.Timestamp(last) - pd.Timedelta(days=days - 1)).tz_localize(TZ).tz_convert("UTC")
    end = (pd.Timestamp(last) + pd.Timedelta(days=1)).tz_localize(TZ).tz_convert("UTC")
    ts = pd.date_range(start, end, freq="h", inclusive="left").as_unit("ns")
    big = np.where(rng.random(len(ts)) < 0.3, -rng.uniform(10, 120, len(ts)), 0.0)
    small = np.where(rng.random(len(ts)) < 0.2, -rng.uniform(5, 40, len(ts)), 0.0)
    south = -weight * big - 0.05 * small + rng.normal(0, 0.3, len(ts))
    energy = rng.uniform(20, 40, len(ts))
    parts = pd.concat([pd.DataFrame({"zone": z, "ts_utc": ts, "energy": energy, "losses": 1.0, "congestion": c})
                       for z, c in (("South Hub", south), ("North Hub", -0.2 * south))], ignore_index=True)
    lines = pd.concat([pd.DataFrame({"ts_utc": ts, "name": n, "facility": f, "contingency": "OUT", "cost": c})
                       for n, f, c in (("BIG1", "LN AAA - BBB", big), ("SMALL1", "LN CCC - DDD", small))], ignore_index=True)
    hours = pd.DataFrame({"ts_utc": ts, "reserve": rng.uniform(1, 10, len(ts)), "line_intervals": 12})
    return cl.Tables(parts, lines[lines["cost"] != 0].reset_index(drop=True), hours)


def with_hour(t: cl.Tables, at, energy=None, line=None, reserve=None) -> cl.Tables:
    """The same tables with one hour made extreme."""
    parts, lines, hours = t.parts.copy(), t.lines.copy(), t.hours.copy()
    south = (parts["ts_utc"] == at) & (parts["zone"] == "South Hub")
    if energy is not None:
        parts.loc[parts["ts_utc"] == at, "energy"] = energy
    if line is not None:
        lines = lines[~((lines["ts_utc"] == at) & (lines["name"] == "BIG1"))]
        lines = pd.concat([lines, pd.DataFrame([{"ts_utc": at, "name": "BIG1", "facility": "LN AAA - BBB", "contingency": "OUT", "cost": line}])])
        parts.loc[south, "congestion"] = -0.4 * line
    if reserve is not None:
        hours.loc[hours["ts_utc"] == at, "reserve"] = reserve
    return cl.Tables(parts, lines.reset_index(drop=True), hours)


def top(t: cl.Tables, at, zone="South Hub") -> dict:
    row = t.parts[(t.parts["ts_utc"] == at) & (t.parts["zone"] == zone)].iloc[0]
    return {"day": DAY, "top_zone": zone, "top_utc": at, "top_usual": 31.0, "top_is_spike": True,
            "top_price": float(row["energy"] + row["losses"] + row["congestion"])}


AT = utc("2026-12-21 00:00")            # 6 p.m. Central on December 20


def explained(t, at=AT, **kwargs) -> dict:
    return cl.explain("spp", t, top(t, at), penalty=50, resamples=200, **kwargs)


# --- the answer -------------------------------------------------------------------------------

def spike_rows(t, *hours, zone="South Hub") -> pd.DataFrame:
    return pd.DataFrame([{"ts_utc": at, "rt": top(t, at, zone)["top_price"], "baseline": 31.0} for at in hours])


def test_hours_taken_together_are_added_up_and_one_hour_is_the_same_as_before():
    later = AT + pd.Timedelta(hours=2)
    t = with_hour(with_hour(spp(), AT, line=-900.0), later, line=-700.0)
    one = cl.explain_hours("spp", t, "South Hub", spike_rows(t, AT), penalty=50, resamples=200)
    assert one == explained(t)
    both = cl.explain_hours("spp", t, "South Hub", spike_rows(t, AT, later), penalty=50, resamples=200)
    assert both["kind"] == "local" and both["named"] and both["congestion"] == pytest.approx(0.4 * 1600, abs=0.01)
    assert both["lines"][0]["dollars"] == pytest.approx(640, rel=0.03)
    assert both["predicted"] + both["unexplained"] == pytest.approx(both["congestion"])


def test_a_local_spike_names_the_line_that_carried_it_with_its_dollars():
    got = explained(with_hour(spp(), AT, line=-900.0))
    assert got["kind"] == "local" and got["named"]
    assert got["lines"][0]["line"] == "LN AAA - BBB" and got["lines"][0]["dollars"] == pytest.approx(360, rel=0.03)
    assert got["congestion"] == pytest.approx(360) and got["predicted"] == pytest.approx(360, rel=0.05)
    assert got["r2"] > 0.9 and got["fails"] == []


def test_a_market_wide_spike_needs_no_line_and_says_whether_reserves_were_short():
    base = spp()
    short = explained(with_hour(base, AT, energy=900.0, reserve=300.0))
    assert short["kind"] == "market-wide" and short["reserves"] is True and short["lines"] == []
    assert short["shared_above"] == pytest.approx(870, abs=12)
    calm = explained(with_hour(base, AT, energy=900.0, reserve=2.0))
    assert calm["reserves"] is False


def test_a_line_the_90_days_before_never_saw_is_not_explained():
    t = spp()
    t = cl.Tables(t.parts, t.lines[(t.lines["name"] != "BIG1") | (t.lines["ts_utc"] >= AT)], t.hours)
    got = explained(with_hour(t, AT, line=-900.0))
    assert got["kind"] == "local" and not got["named"] and got["lines"] == []
    assert "fit" in got["fails"] and "close" in got["fails"]


def test_a_later_day_changes_nothing():
    """The page explains a day with what was known when it ended."""
    before = with_hour(spp(), AT, line=-900.0)
    longer = spp(days=190, last=DAY + pd.Timedelta(days=5))         # other numbers, five days past the day
    keep = lambda old, new: pd.concat([old, new[new["ts_utc"] >= utc("2026-12-21 06:00")]], ignore_index=True)
    after = cl.Tables(keep(before.parts, longer.parts.assign(congestion=9999.0)), keep(before.lines, longer.lines), keep(before.hours, longer.hours))
    assert explained(after) == explained(before)


def test_the_fit_is_the_studys_forward_fit():
    t = with_hour(spp(), AT, line=-900.0)
    got = explained(t)
    panel = cl.panel("spp", t)
    used = weights.days_used(panel, DAY, "forward")
    assert len(used) == 90 and max(panel.days[i].day for i in used) == DAY - pd.Timedelta(days=1)
    d = panel.days[panel.where[DAY]]
    hour = list(d.stamps).index(AT)
    assert got["predicted"] == pytest.approx(weights.fit(panel, used, 50).predict(d)[hour, panel.zones.index("South Hub")])
    preds = weights.predictions(panel, 50, "forward", first=DAY - pd.Timedelta(days=90), last=DAY - pd.Timedelta(days=1))
    z = panel.zones.index("South Hub")
    a, p = (np.concatenate([x[:, z] for x in xs]) for xs in ([panel.days[i].Y for i in used], [preds[i] for i in used]))
    assert got["r2"] == pytest.approx(weights.score(a[:, None], p[:, None])["r2"])


def test_dollars_by_line_and_the_rest_add_up_to_the_charge():
    got = explained(with_hour(spp(), AT, line=-900.0))
    assert got["predicted"] + got["unexplained"] == pytest.approx(got["congestion"])


def test_an_hour_without_its_price_parts_is_an_error_and_not_an_answer():
    t = with_hour(spp(), AT, line=-900.0)
    t = cl.Tables(t.parts[t.parts["ts_utc"] != AT], t.lines, t.hours)
    with pytest.raises(daily.NotPosted):
        cl.explain("spp", t, {"day": DAY, "top_zone": "South Hub", "top_utc": AT, "top_usual": 31.0, "top_price": 400.0, "top_is_spike": True}, penalty=50)


def test_an_hour_whose_line_file_is_short_is_not_used():
    t = with_hour(spp(), AT, line=-900.0)
    t.hours.loc[t.hours["ts_utc"] == AT, "line_intervals"] = 11
    got = explained(t)
    assert got["kind"] == "local" and not got["named"] and "paired" in got["fails"]              # the split still stands


# --- the store --------------------------------------------------------------------------------

def day_of(t: cl.Tables, day, market="spp") -> cl.Tables:
    start, end = (daily.day_start(market, (pd.Timestamp(day) + pd.Timedelta(days=n)).date()) for n in (0, 1))
    one = t.between(start, end)
    return cl.Tables(*(getattr(one, n).reset_index(drop=True) for n in ("parts", "lines", "hours")), one.congestion)


@pytest.mark.parametrize("day", ["2026-12-20", "2026-03-08", "2026-11-01"])         # an ordinary day and both clock changes
def test_a_stored_day_reads_back_as_it_was(tmp_path, day):
    t = day_of(spp(days=3, last=pd.Timestamp(day) + pd.Timedelta(days=1)), day)
    cl.write_day("spp", pd.Timestamp(day).date(), t, tmp_path)
    back = cl.read_stored("spp", tmp_path)
    keys = {"parts": ["zone", "ts_utc"], "lines": ["name", "ts_utc"], "hours": ["ts_utc"]}
    for name, by in keys.items():
        want = getattr(t, name).sort_values(by, ignore_index=True)
        pd.testing.assert_frame_equal(getattr(back, name).sort_values(by, ignore_index=True)[want.columns], want, atol=1e-4, rtol=0, check_dtype=False)


def test_the_store_keeps_a_line_only_when_it_has_a_cost(tmp_path):
    t = day_of(spp(days=1), DAY)
    cl.write_day("spp", DAY.date(), t, tmp_path)
    text = live.day_path("lines", "spp", DAY.date(), tmp_path).read_text(encoding="utf-8")
    assert len(text.splitlines()) == 1 + t.lines["name"].nunique()
    assert (cl.read_stored("spp", tmp_path).lines["cost"] != 0).all()


def test_day_files_go_on_top_of_the_history_file(tmp_path):
    t = spp(days=4)
    early = cl.Tables(*(getattr(t, n)[getattr(t, n)["ts_utc"] < daily.day_start("spp", DAY.date())] for n in ("parts", "lines", "hours")))
    cl.write_history("spp", early, tmp_path)
    cl.write_day("spp", DAY.date(), day_of(t, DAY), tmp_path)
    back = cl.read_stored("spp", tmp_path)
    assert len(back.hours) == len(t.hours) and back.hours["ts_utc"].is_unique
    assert len(back.lines) == len(t.lines) and len(back.parts) == len(t.parts)
    assert live.stored_markets(tmp_path) == {"spp"}


def test_days_already_stored_are_not_asked_for_again(tmp_path):
    asked = []

    def fetch(files, day, partial=False):
        asked.append(day)
        if day == date(2026, 12, 18):
            raise daily.NotPosted("not yet")
        return day_of(spp(days=12), day)

    now = utc("2026-12-21 15:30")
    cl.write_history("spp", cl.Tables(*(getattr(spp(days=8, last="2026-12-14"), n) for n in ("parts", "lines", "hours"))), tmp_path)
    assert cl.collect("spp", None, tmp_path, now, quiet, fetch) == [date(2026, 12, n) for n in (15, 16, 17, 19, 20)]
    asked.clear()
    assert cl.collect("spp", None, tmp_path, now, quiet, fetch) == [] and asked == [date(2026, 12, 18)]


# --- a day of SPP from its files --------------------------------------------------------------

class Portal:
    """SPP's file pages for one day: a line with a cost in every 5-minute interval, and prices whose congestion is -0.4 times it.
    `gone` are intervals, counted from midnight, that a series never got."""

    def __init__(self, day=DAY, gone=(), series=("lines", "prices", "reserves"), alone=("lines",)):
        starts = pd.date_range(daily.day_start("spp", day.date()), periods=12 * daily.expected_hours("spp", day.date()), freq="5min")
        self.alone, self.asked = alone, []              # the series that have one file for the whole day. The rest have one for each interval
        self.ends = {s: [t for n, t in enumerate(starts + pd.Timedelta(minutes=5)) if not (s in series and n in gone)] for s in spp_causes.FOLDER}

    def rows(self, series, ends) -> bytes:
        stamp = lambda t: f"{t.tz_convert(TZ):%m/%d/%Y %H:%M:%S},{t:%m/%d/%Y %H:%M:%S}"          # noqa: E731
        head, each = {"lines": ("Interval,GMTIntervalEnd,Constraint Name,State,Shadow Price,Monitored Facility,Contingent Facility",
                                ["BIG1,BINDING,-50.0,LN AAA - BBB,OUT"]),
                      "prices": ("Interval,GMTIntervalEnd,Settlement Location,Pnode,LMP,MLC,MCC,MEC",
                                 ["SPPSOUTH_HUB,SPPSOUTH_H,51.0,1.0,20.0,30.0", "SPPNORTH_HUB,SPPNORTH_H,27.0,1.0,-4.0,30.0"]),
                      "reserves": ("Interval,GMTIntervalEnd,Reserve Zone,RegUPService,Spin", ["1,6.0,4.0"])}[series]
        return "\n".join([head] + [f"{stamp(t)},{r}" for t in ends for r in each]).encode()

    def _series(self, url):
        return next(s for s, folder in spp_causes.FOLDER.items() if f"/{folder}?" in url or url.endswith(f"/{folder}"))

    def raw(self, url):
        series = next(s for s in ("prices", "reserves", "lines") if spp_causes.FOLDER[s] in url)
        return json.dumps([{"type": "file", "path": f"/one/{t:%Y%m%d%H%M}.csv"} for t in self.ends[series]]).encode()

    def read(self, url, rel, parse, pause=0.0):
        series, name = self._series(url), rel.rsplit("/", 1)[-1]
        if "%2Fone%2F" in url:
            return parse(self.rows(series, [pd.to_datetime(name[:12], format="%Y%m%d%H%M", utc=True)]))
        if series not in self.alone:
            raise daily.NotPosted(url)
        return parse(self.rows(series, self.ends[series]))


def test_a_day_of_spp_is_read_from_single_files_and_from_interval_files():
    for alone in (("lines",), ("lines", "prices", "reserves")):
        got = cl.spp_day(Portal(alone=alone), DAY.date())
        assert len(got.hours) == 24 and set(got.hours["line_intervals"]) == {12} and got.hours["reserve"].tolist() == pytest.approx([6.0] * 24)
        assert len(got.parts) == 48 and len(got.lines) == 24 and got.lines["cost"].tolist() == pytest.approx([-50.0] * 24)
        assert got.parts.query("zone == 'South Hub'")["congestion"].tolist() == pytest.approx([20.0] * 24)


def test_an_interval_spp_never_posts_costs_its_hour_and_not_the_day():
    """SPP leaves at least one 5-minute interval out of its files on about one day in four."""
    got = cl.spp_day(Portal(gone=(125, 187)), DAY.date())                                        # 10:25 a.m. and 3:35 p.m.
    short = got.hours[got.hours["line_intervals"] < 12]
    assert short["ts_utc"].dt.tz_convert(TZ).dt.hour.tolist() == [10, 15] and len(got.hours) == 24
    assert len(got.parts) == 48 and got.parts.query("zone == 'North Hub'")["congestion"].tolist() == pytest.approx([-4.0] * 24)
    assert got.hours["reserve"].notna().all()


def test_an_hour_spp_priced_less_than_half_of_has_no_split():
    got = cl.spp_day(Portal(gone=range(120, 127)), DAY.date())                                   # seven of the twelve from 10 a.m.
    assert len(got.parts) == 46 and 10 not in set(got.parts["ts_utc"].dt.tz_convert(TZ).dt.hour)


@pytest.mark.parametrize("series", ["lines", "prices", "reserves"])
@pytest.mark.parametrize("gone", [range(286, 288), range(100, 116)])                             # the end of the day, and a long gap
def test_a_day_of_spp_that_is_not_all_there_waits_unless_it_is_old(series, gone):
    with pytest.raises(daily.NotPosted):
        cl.spp_day(Portal(gone=gone, series=(series,)), DAY.date())
    assert len(cl.spp_day(Portal(gone=gone, series=(series,)), DAY.date(), partial=True).parts) > 40


# --- one run ----------------------------------------------------------------------------------

STUDY = {f"causes.{m}.fit.{key}": value for m in ("spp", "nyiso", "ercot") for key, value in (("penalty", 50.0), ("forward.2022_on.all.r2", 0.8))}


class Study:
    value = staticmethod(STUDY.__getitem__)


def prices_of(t: cl.Tables) -> pd.DataFrame:
    p = t.parts.assign(rt=t.parts["energy"] + t.parts["losses"] + t.parts["congestion"])
    return p.assign(da=p["rt"])[["zone", "ts_utc", "da", "rt"]]


def store_prices(t, root):
    live.write_history("prices", "spp", prices_of(t), root)


def test_a_run_explains_the_highest_hour_of_the_latest_day(tmp_path):
    t = with_hour(spp(), AT, line=-900.0)
    store_prices(t, tmp_path)
    cl.write_history("spp", t, tmp_path)
    got = cl.run(None, tmp_path, utc("2026-12-21 15:30"), Study, quiet, only=["spp"], collecting=False, resamples=200)["spp"]
    assert got["status"] == "explained" and got["day"] == "2026-12-20" and got["kind"] == "local" and got["named"]
    assert live.read_status(tmp_path)["spp"]["why_error"] is None


def test_a_quiet_day_is_reported_as_quiet(tmp_path):
    t = spp()
    store_prices(t, tmp_path)
    cl.write_history("spp", t, tmp_path)
    got = cl.run(None, tmp_path, utc("2026-12-21 15:30"), Study, quiet, only=["spp"], collecting=False, resamples=50)["spp"]
    assert got == {"day": "2026-12-20", "status": "quiet"}


def test_a_market_whose_files_fail_gets_no_explanation_and_the_others_do(tmp_path, monkeypatch):
    t = with_hour(spp(), AT, line=-900.0)
    store_prices(t, tmp_path)
    cl.write_history("spp", t, tmp_path)
    live.write_history("prices", "nyiso", prices_of(t).assign(zone=lambda d: d["zone"].map({"South Hub": "HUD VL", "North Hub": "LONGIL"})), tmp_path)

    def broken(*args, **kwargs):
        raise RuntimeError("503 for http://mis.nyiso.com/lines.zip")

    monkeypatch.setattr(cl, "nyiso_tables", broken)
    said = []
    got = cl.run(None, tmp_path, utc("2026-12-21 15:30"), Study, said.append, collecting=False, resamples=200)
    assert got["nyiso"]["status"] == "no files" and got["spp"]["status"] == "explained"
    assert "503" in live.read_status(tmp_path)["nyiso"]["why_error"] and any("503" in s for s in said)


def test_the_day_shown_without_its_line_costs_is_not_explained_from_an_older_day(tmp_path):
    t = with_hour(spp(), AT, line=-900.0)
    store_prices(t, tmp_path)
    early = cl.Tables(*(getattr(t, n)[getattr(t, n)["ts_utc"] < daily.day_start("spp", DAY.date())] for n in ("parts", "lines", "hours")))
    cl.write_history("spp", early, tmp_path)

    def nothing_new(files, day, partial=False):
        raise daily.NotPosted("SPP has not posted it")

    got = cl.run(None, tmp_path, utc("2026-12-21 15:30"), Study, quiet, only=["spp"], fetch=nothing_new)["spp"]
    assert got == {"day": "2026-12-20", "status": "no files"}


# --- what the page is told ---------------------------------------------------------------------

def told(tmp_path, answer: dict, market="spp") -> tuple[dict, dict]:
    res = Results(tmp_path / "live.json")
    words = cl.register(res, market, {"day": "2026-12-20", "status": "explained", **answer}, {"spp": "South Hub", "ercot": "LZ_WEST"}.get(market, "LONGIL"), True)
    return words, {k.removeprefix(f"live.{market}.why."): v["text"] for k, v in res.entries.items()}


LOCAL = {"kind": "local", "shared_above": -4.2, "congestion_above": 508.4, "congestion": 509.1, "reserves": False, "named": True, "r2": 0.81,
         "predicted": 512.0, "unexplained": -2.9, "matched": 1.0, "matched_charge": 509.1, "fails": [], "top_fail": None,
         "lines": [{"line": "DUNWODIE 345 SHORE_RD 345 1 | 25091", "together": [], "dollars": 389.4, "low": 341.8, "high": 431.2},
                   {"line": "LAKSUCSS 138 SHORE_RD 138 1 | 25145", "together": [], "dollars": 65.0, "low": 20.0, "high": 90.0},
                   {"line": "CENTRAL EAST - VC | 23330", "together": [], "dollars": 30.0, "low": 20.0, "high": 40.0}]}


def test_the_plain_name_and_the_operators_go_with_the_dollars(tmp_path):
    words, texts = told(tmp_path, LOCAL, "nyiso")
    assert words["lines"][0] == {"id": "l1", "plain": "one of the two cables from Westchester to Long Island", "label": "Dunwoodie to Shore Road, 345 kV"}
    assert words["lines"][1]["plain"] == "a line inland from where the Dunwoodie cable lands"       # the sentence before said which cable
    assert len(words["lines"]) == 2                             # one line per market, so two at most
    assert texts["l1.dollars"] == "$389" and texts["l1.range"] == "$342 to $431" and texts["charge"] == "$509"
    assert words["where"] == "on Long Island"


def test_a_line_at_the_cables_landing_says_which_cable_when_no_sentence_has(tmp_path):
    words, _ = told(tmp_path, {**LOCAL, "lines": LOCAL["lines"][1:]}, "nyiso")
    assert words["lines"][0]["plain"] == "a line inland from where one of the two cables from Westchester lands"


def test_a_part_below_its_usual_level_is_said_in_words_and_not_with_a_minus_sign(tmp_path):
    words, texts = told(tmp_path, LOCAL, "nyiso")
    assert (words["shared"], texts["shared"]) == ("below", "$4") and (words["congestion"], texts["congestion"]) == ("above", "$508")
    words, _ = told(tmp_path, {**LOCAL, "shared_above": 0.3}, "nyiso")
    assert words["shared"] == "level"


@pytest.mark.parametrize("fails, reason, keys", [
    (["fit", "close"], "close", {"predicted", "matched_charge"}), (["paired", "close"], "paired", {"matched"}),
    (["fit", "top"], "fit", {"r2"}), (["top"], "top", set()), (["market"], "market", set()), (["top", "market"], "top", set())])
def test_a_day_that_misses_the_bar_gives_one_reason_and_names_nothing(tmp_path, fails, reason, keys):
    words, texts = told(tmp_path, {**LOCAL, "named": False, "lines": [], "fails": fails, "top_fail": "share"}, "nyiso")
    assert words["reason"] == reason and words["lines"] == [] and not words["named"]
    assert set(texts) == {"shared", "congestion"} | keys


def test_a_market_wide_day_registers_the_split_and_no_line(tmp_path):
    words, texts = told(tmp_path, {"kind": "market-wide", "shared_above": 912.0, "congestion_above": 18.0, "congestion": 18.4, "reserves": True,
                                   "named": False, "lines": [], "fails": [], "top_fail": None})
    assert set(texts) == {"shared", "congestion"} and words["reserves"] is True and words["reason"] is None


def test_days_with_nothing_to_explain_register_no_number(tmp_path):
    res = Results(tmp_path / "live.json")
    assert cl.register(res, "spp", {"day": "2026-12-20", "status": "quiet"}, "South Hub", False) == {"status": "quiet"}
    assert cl.register(res, "spp", {"day": "2026-12-20", "status": "no files"}, "South Hub", True) == {"status": "no files"}
    assert cl.register(res, "spp", None, "South Hub", True) == {"status": "no files"}
    assert cl.register(res, "ercot", None, "HB_NORTH", True) == {"status": "no files"}
    assert cl.register(res, "pjm", None, "WESTERN HUB", True) == {"status": "not covered"}
    assert res.entries == {}


# --- California ------------------------------------------------------------------------------

PACIFIC = "America/Los_Angeles"
CA_AT = utc("2026-12-21 02:00")         # 6 p.m. Pacific on December 20
FIVE = pd.Timedelta(minutes=5)


def california(days: int = 185, last=DAY, seed: int = 7) -> cl.Tables:
    """5-minute line costs and congestion in which SP-15's congestion is half the cost of one line plus a little of
    another, and the two hubs north of Path 26 move the other way."""
    rng = np.random.default_rng(seed)
    start, end = ((pd.Timestamp(last) + pd.Timedelta(days=n)).tz_localize(PACIFIC).tz_convert("UTC") for n in (1 - days, 1))
    hours = pd.date_range(start, end, freq="h", inclusive="left").as_unit("ns")
    ts = pd.date_range(start, end, freq="5min", inclusive="left").as_unit("ns")
    big, small = (np.repeat(np.where(rng.random(len(hours)) < share, rng.uniform(5, top, len(hours)), 0.0), 12) for share, top in ((0.3, 120), (0.2, 40)))
    south = 0.5 * big + 0.05 * small + np.where(big + small > 0, rng.normal(0, 0.3, len(ts)), 0.0)
    congestion = pd.DataFrame({"NP-15": -0.4 * south, "SP-15": south, "ZP-26": -0.2 * south}, index=ts.rename("ts_utc"))
    each = congestion.groupby(congestion.index.floor("h")).mean()
    energy = rng.uniform(20, 40, len(hours))
    parts = pd.concat([pd.DataFrame({"zone": z, "ts_utc": hours, "energy": energy, "losses": 1.0, "congestion": each[z].to_numpy()}) for z in congestion.columns], ignore_index=True)
    costs = pd.concat([pd.DataFrame({"ts_utc": ts, "constraint": n, "cost": c}) for n, c in (("LUGO _500_VINCENT _500_BR_2 _1 | LINE OUT", big), ("6410_CP5_NG | Base Case", small))])
    return cl.Tables(parts, costs[costs["cost"] != 0].reset_index(drop=True), pd.DataFrame({"ts_utc": hours, "held": rng.uniform(8, 14, len(hours))}), congestion)


def ca_hour(t: cl.Tables, at, energy=None, line=None, held=None) -> cl.Tables:
    """The same tables with one hour made extreme."""
    parts, costs, hours, congestion = t.parts.copy(), t.lines.copy(), t.hours.copy(), t.congestion.copy()
    five = pd.date_range(at, periods=12, freq="5min")
    if energy is not None:
        parts.loc[parts["ts_utc"] == at, "energy"] = energy
    if line is not None:
        costs = costs[~costs["ts_utc"].isin(five)]
        costs = pd.concat([costs, pd.DataFrame({"ts_utc": five, "constraint": "LUGO _500_VINCENT _500_BR_2 _1 | LINE OUT", "cost": line})], ignore_index=True)
        congestion.loc[five, ["NP-15", "SP-15", "ZP-26"]] = [-0.2 * line, 0.5 * line, -0.1 * line]
        for zone in congestion.columns:
            parts.loc[(parts["ts_utc"] == at) & (parts["zone"] == zone), "congestion"] = congestion.loc[at, zone]
    if held is not None:
        hours.loc[hours["ts_utc"] == at, "held"] = held
    return cl.Tables(parts, costs, hours, congestion)


def ca_explained(t: cl.Tables, zone="SP-15") -> dict:
    return cl.explain("caiso", t, top(t, CA_AT, zone), penalty=50, resamples=200)


def test_a_local_spike_in_california_names_its_line_with_its_dollars():
    got = ca_explained(ca_hour(california(), CA_AT, line=900.0))
    assert got["kind"] == "local" and got["named"] and got["fails"] == []
    assert got["lines"][0]["line"] == "LUGO _500_VINCENT _500_BR_2 _1" and got["lines"][0]["dollars"] == pytest.approx(450, rel=0.03)
    assert got["congestion"] == pytest.approx(450) and got["r2"] > 0.9


def test_a_market_wide_spike_in_california_says_whether_reserves_held_were_low():
    base = california()
    assert ca_explained(ca_hour(base, CA_AT, energy=900.0, held=5.0))["reserves"] is True
    calm = ca_explained(ca_hour(base, CA_AT, energy=900.0, held=12.0))
    assert calm["kind"] == "market-wide" and calm["reserves"] is False and calm["lines"] == []


def oasis(rows: pd.DataFrame) -> bytes:
    """Rows the way OASIS sends them: one CSV in a zip."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("rows.csv", rows.to_csv(index=False))
    return out.getvalue()


class Oasis:
    """OASIS for one day of the tables above, and a count of what was asked for."""

    def __init__(self, t: cl.Tables, short: str = ""):
        start = lambda d: d["ts_utc"].dt.strftime("%Y-%m-%dT%H:%M:%S-00:00")                       # noqa: E731
        nodes = {v: k for k, v in daily.CAISO_HUBS.items()}
        five = t.congestion.rename_axis(columns="zone").stack().rename("MCC").reset_index()
        hourly = t.parts.set_index(["zone", "ts_utc"])
        at = pd.MultiIndex.from_arrays([five["zone"], five["ts_utc"].dt.floor("h")])
        five["MCE"], five["MCL"], five["MGHG"] = hourly["energy"].reindex(at).to_numpy() - 5, hourly["losses"].reindex(at).to_numpy(), 5.0
        five["LMP"] = five[["MCC", "MCE", "MCL", "MGHG"]].sum(axis=1)
        prices = five.melt(id_vars=["ts_utc", "zone"], var_name="LMP_TYPE", value_name="VALUE")
        prices = prices.assign(INTERVALSTARTTIME_GMT=start(prices), NODE=prices["zone"].map(nodes))
        two = t.lines["constraint"].str.split(" | ", regex=False, expand=True)
        lines = pd.DataFrame({"INTERVALSTARTTIME_GMT": start(t.lines), "NOMOGRAM_ID": two[0], "CONSTRAINT_CAUSE": two[1], "PRC": t.lines["cost"]})
        ties = pd.DataFrame({"INTERVALSTARTTIME_GMT": start(t.hours), "TI_ID": "MALIN500_ISL", "TI_DIRECTION": "I", "CONSTRAINT_CAUSE": "Base Case", "PRC": -9.5})
        held = t.congestion.index.to_frame(index=False)
        held["MW"] = t.hours.set_index("ts_utc")["held"].reindex(held["ts_utc"].dt.floor("h")).to_numpy()
        self.sent = {"PRC_INTVL_LMP": prices, "PRC_RTM_NOMOGRAM": lines, "PRC_RTM_FLOWGATE": ties, "AS_OP_RSRV": held.assign(INTERVALSTARTTIME_GMT=start(held))}
        if short:
            rows = self.sent[short].sort_values("INTERVALSTARTTIME_GMT", kind="stable")
            self.sent[short] = rows.iloc[: len(rows) // 2]                                          # the first half of the day
        self.asked, self.pauses = [], []

    def read(self, url, rel, parse, pause=0.0):
        query = url.split("queryname=")[1].split("&")[0]
        self.asked.append((query, rel))
        self.pauses.append(pause)
        if self.sent[query] is None:
            raise daily.NotPosted("OASIS sent no data")
        return parse(oasis(self.sent[query]))


def test_a_day_of_california_is_read_from_four_answers_and_keeps_no_limit_at_a_tie():
    t = day_of(california(days=3), DAY, "caiso")
    source = Oasis(t)
    got = cl.caiso_day(source, DAY.date())
    pd.testing.assert_frame_equal(got.congestion[t.congestion.columns], t.congestion, check_freq=False, check_names=False)
    assert set(got.lines["constraint"]) == set(t.lines["constraint"]) and len(got.lines) == len(t.lines)
    want = t.parts.sort_values(["zone", "ts_utc"], ignore_index=True)
    pd.testing.assert_frame_equal(got.parts.sort_values(["zone", "ts_utc"], ignore_index=True)[want.columns], want)      # greenhouse costs count with energy
    assert got.hours["held"].tolist() == pytest.approx(t.hours["held"].tolist()) and len(got.hours) == 24
    assert len(source.asked) == 4 and min(source.pauses) >= 5                           # OASIS turns away requests that come closer together
    assert ("PRC_INTVL_LMP", "live/caiso/rt/2026/20261220_20261220.zip") in source.asked     # the file the price update has just saved


@pytest.mark.parametrize("short", ["PRC_INTVL_LMP", "PRC_RTM_NOMOGRAM", "AS_OP_RSRV"])
def test_a_day_of_california_that_is_not_all_there_waits_unless_it_is_old(short):
    t = day_of(ca_hour(california(days=3), CA_AT, line=900.0), DAY, "caiso")
    with pytest.raises(daily.NotPosted):
        cl.caiso_day(Oasis(t, short), DAY.date())
    assert len(cl.caiso_day(Oasis(t, short), DAY.date(), partial=True).parts) > 0


def test_a_day_of_california_without_one_of_its_hubs_is_never_stored():
    t = day_of(california(days=3), DAY, "caiso")
    source = Oasis(t)
    source.sent["PRC_INTVL_LMP"] = source.sent["PRC_INTVL_LMP"].query("zone != 'ZP-26'")
    with pytest.raises(daily.NotPosted):
        cl.caiso_day(source, DAY.date(), partial=True)


def test_an_empty_report_on_line_costs_holds_up_a_new_day_and_not_an_old_one():
    t = day_of(california(days=3), DAY, "caiso")
    source = Oasis(t)
    source.sent["PRC_RTM_FLOWGATE"] = None
    with pytest.raises(daily.NotPosted):
        cl.caiso_day(source, DAY.date())
    assert len(cl.caiso_day(source, DAY.date(), partial=True).lines) == len(t.lines)


@pytest.mark.parametrize("day", ["2026-12-20", "2026-03-08", "2026-11-01"])         # an ordinary day and both clock changes
def test_a_stored_day_of_california_reads_back_as_it_was(tmp_path, day):
    t = day_of(california(days=3, last=pd.Timestamp(day) + pd.Timedelta(days=1)), day, "caiso")
    cl.write_day("caiso", pd.Timestamp(day).date(), t, tmp_path)
    back = cl.read_stored("caiso", tmp_path)
    for name, by in (("parts", ["zone", "ts_utc"]), ("lines", ["constraint", "ts_utc"]), ("hours", ["ts_utc"])):
        want = getattr(t, name).sort_values(by, ignore_index=True)
        pd.testing.assert_frame_equal(getattr(back, name).sort_values(by, ignore_index=True)[want.columns], want, atol=1e-4, rtol=0, check_dtype=False)
    pd.testing.assert_frame_equal(back.congestion, t.congestion, atol=1e-4, rtol=0, check_freq=False, check_names=False)
    assert cl.held_days("caiso", tmp_path) == {pd.Timestamp(day).date()}


def test_a_stored_day_of_california_goes_on_top_of_its_history(tmp_path):
    t = california(days=4)
    cl.write_history("caiso", t.between(None, daily.day_start("caiso", DAY.date())), tmp_path)
    cl.write_day("caiso", DAY.date(), day_of(t, DAY, "caiso"), tmp_path)
    back = cl.read_stored("caiso", tmp_path)
    assert [len(getattr(back, n)) for n in ("parts", "lines", "hours", "congestion")] == [len(getattr(t, n)) for n in ("parts", "lines", "hours", "congestion")]
    since = cl.read_stored("caiso", tmp_path, since=date(2026, 12, 19))
    assert since.congestion.index.min() == daily.day_start("caiso", date(2026, 12, 19)) and len(since.hours) == 48


def test_a_run_explains_california_from_its_store(tmp_path):
    t = ca_hour(california(), CA_AT, line=900.0)
    live.write_history("prices", "caiso", prices_of(t), tmp_path)
    cl.write_history("caiso", t, tmp_path)
    study = type("S", (), {"value": staticmethod({"causes.caiso.fit.penalty": 50.0, "causes.caiso.fit.forward.2022_on.all.r2": 0.8}.__getitem__)})
    got = cl.run(None, tmp_path, utc("2026-12-21 15:30"), study, quiet, only=["caiso"], collecting=False, resamples=200)["caiso"]
    assert got["status"] == "explained" and got["day"] == "2026-12-20" and got["kind"] == "local" and got["named"]


# --- Texas -----------------------------------------------------------------------------------

def test_texas_days_are_stored_once_and_only_when_they_are_over(tmp_path):
    asked = []

    def read_day(day, source, partial=False, listed=None):
        asked.append((day, partial))
        if day < date(2026, 12, 19):
            raise daily.NotPosted("gone")
        ts = pd.date_range(daily.day_start("ercot", day), periods=3, freq="5min")
        return {"runs": pd.DataFrame({"run_utc": ts, "energy": 20.0, "LZ_SOUTH": 21.5}),
                "lines": pd.DataFrame({"run_utc": ts[:1], "name": "A", "contingency": "B", "cost": 5.25}),
                "hours": pd.DataFrame({"ts_utc": ts[:1], "load": 50000.0})}

    now = utc("2026-12-22 03:00")               # still December 21 in Texas
    source = type("S", (), {"list": staticmethod(lambda report: [])})
    assert cl.collect_ercot(source, tmp_path, now, quiet, read_day) == [date(2026, 12, 19), date(2026, 12, 20)]
    assert max(day for day, _ in asked) == date(2026, 12, 20)
    assert dict(asked)[date(2026, 12, 20)] is False and dict(asked)[date(2026, 12, 17)] is True
    asked.clear()
    assert cl.collect_ercot(source, tmp_path, now, quiet, read_day) == [] and date(2026, 12, 20) not in dict(asked)
    back = cl.read_ercot(tmp_path)
    assert len(back["runs"]) == 6 and back["runs"]["LZ_SOUTH"].eq(21.5).all() and len(back["lines"]) == 2
    assert back["runs"]["run_utc"].dt.tz is not None


def test_the_same_texas_day_is_written_to_the_same_bytes(tmp_path):
    frame = pd.DataFrame({"run_utc": [utc("2026-12-20 06:00:16")], "energy": [20.0]})
    a, b = (cl.write_packed("runs", "ercot", date(2026, 12, 20), frame, tmp_path / n).read_bytes() for n in "ab")
    assert a == b


def test_texas_failing_is_noted_and_goes_no_further(tmp_path):
    class Down:
        def list(self, report):
            raise RuntimeError("403 for https://www.ercot.com")

    assert cl.collect_ercot(Down(), tmp_path, utc("2026-12-21 15:30"), quiet) == []
    assert "403" in json.loads((tmp_path / "status.json").read_text())["ercot"]["why_error"]


# --- Texas's highest hour ----------------------------------------------------------------------

TX_AT = utc("2026-12-20 23:00")         # 5 p.m. Central on December 20
WEST = "LZ_WEST"
TX_LINE = "PAWNEE_SPRUCE_1 PAWNEE 345 CALAVERS 345"         # the study's name for the one limit in these tests


def texas_runs(first, days: int, **change) -> pd.DataFrame:
    """A run every five minutes for whole days. Every location pays $25 and the West zone $1 to $3 more."""
    start, end = daily.day_start("ercot", first), daily.day_start("ercot", (pd.Timestamp(first) + pd.Timedelta(days=days)).date())
    at = pd.date_range(start, end, freq="5min", inclusive="left").as_unit("ns")
    more = 1.0 + 0.5 * (np.arange(len(at)) % 5)
    return pd.DataFrame({"run_utc": at, "energy": 25.0, "adder": 0.0, "reserve": 3.0, **{z: 25.0 for z in daily.LOCATIONS["ercot"]}, WEST: 25.0 + more, **change})


def texas_lines(runs: pd.DataFrame) -> pd.DataFrame:
    """What ERCOT lists for those runs: one limit, whose weight in the West zone is -0.2 by the direction the study counts as plus."""
    cost = ((runs[WEST] - runs["energy"]) / 0.2).round(2)
    return pd.DataFrame({"run_utc": runs["run_utc"], "name": "PAWNEE_SPRUCE_1", "contingency": "DELMSAN5", "from_station": "PAWNEE", "to_station": "CALAVERS",
                         "from_kv": 345, "to_kv": 345, "cost": cost})


def store_texas(root, runs: pd.DataFrame, history_days: int = 40) -> None:
    """The store as it is after some days of runs: the study's hours and runs before them, then a file a day."""
    from ppf import causes_data
    first = runs["run_utc"].iloc[0].tz_convert(TZ).date()
    before = texas_runs((pd.Timestamp(first) - pd.Timedelta(days=history_days)).date(), history_days)
    parts, reserve = causes_data.ercot_run_hours(before)
    cl.write_texas_history(parts, reserve, before, texas_lines(before), root)
    for day, rows in runs.groupby(runs["run_utc"].dt.tz_convert(TZ).dt.date):
        cl.write_packed("runs", "ercot", day, rows, root)
        cl.write_packed("lines", "ercot", day, texas_lines(rows), root)
        cl._save(pd.DataFrame({"ts_utc": rows["run_utc"].iloc[:1], "load": 1.0}), live.day_path("hours", "ercot", day, root))
    long = causes_data.ercot_run_hours(pd.concat([before, runs], ignore_index=True))[0]
    live.write_history("prices", "ercot", long.assign(da=long["price"], rt=long["price"])[["zone", "ts_utc", "da", "rt"]], root)


def texas_hour(runs: pd.DataFrame, energy: float = 0.0, west: float = 0.0, reserve: float = 3.0) -> pd.DataFrame:
    """One hour in which every location pays more, the West zone pays more again, or both."""
    inside = runs["run_utc"].dt.floor("h") == TX_AT
    out = runs.copy()
    out.loc[inside, ["energy", *daily.LOCATIONS["ercot"]]] += energy
    out.loc[inside, WEST] += west
    out.loc[inside, "reserve"] = reserve
    return out


def texas_run(root, source=None, **kwargs) -> dict:
    return cl.run(None, root, utc("2026-12-21 15:30"), Study, quiet, only=["ercot"], texas=source, **kwargs)["ercot"]


def test_the_highest_hour_in_texas_is_explained_from_the_saved_runs_and_those_kept_from_before_them(tmp_path):
    store_texas(tmp_path, texas_hour(texas_runs(date(2026, 12, 18), 3), energy=5.0, west=900.0))
    got = texas_run(tmp_path, collecting=False)
    assert got["status"] == "explained" and got["day"] == "2026-12-20" and got["kind"] == "local"
    assert round(got["congestion_above"]) == 900 and round(got["shared_above"]) == 5
    assert got["named"] is True and got["fails"] == [] and [x["line"] for x in got["lines"]] == [TX_LINE]
    assert got["lines"][0]["dollars"] == pytest.approx(got["congestion"], rel=0.02)


def test_a_limit_in_texas_is_one_constraint_before_and_after_the_first_saved_day(tmp_path):
    """ERCOT lists a line's ends in the direction of the power. Here it turned round on the day the store began."""
    runs = texas_runs(date(2026, 12, 18), 3)
    store_texas(tmp_path, runs)
    for day, rows in runs.groupby(runs["run_utc"].dt.tz_convert(TZ).dt.date):
        turned = texas_lines(rows).rename(columns={"from_station": "to_station", "to_station": "from_station"})[list(texas_lines(rows).columns)]
        cl.write_packed("lines", "ercot", day, turned, tmp_path)
    t = cl.texas_tables(tmp_path)
    late = t.lines["ts_utc"] >= runs["run_utc"].iloc[0]
    assert t.lines["constraint"].unique().tolist() == [f"{TX_LINE} | DELMSAN5"]
    assert (t.lines.loc[~late, "cost"] < 0).all() and (t.lines.loc[late, "cost"] > 0).all() and late.sum() == len(runs)


def test_a_texas_day_reads_no_more_of_the_store_than_its_fits_need(tmp_path):
    store_texas(tmp_path, texas_runs(date(2026, 12, 18), 3))
    t = cl.texas_tables(tmp_path, since=date(2026, 12, 1))
    first = daily.day_start("ercot", date(2026, 12, 1))
    assert t.lines["ts_utc"].min() == t.congestion.index.min() == t.parts["ts_utc"].min() == first
    assert t.congestion["until_utc"].iloc[0] == first + pd.Timedelta(minutes=5)


def test_a_market_wide_hour_in_texas_says_whether_reserves_were_dear(tmp_path):
    store_texas(tmp_path, texas_hour(texas_runs(date(2026, 12, 18), 3), energy=900.0, reserve=250.0))
    got = texas_run(tmp_path, collecting=False)
    assert got["kind"] == "market-wide" and got["fails"] == [] and got["reserves"] is True and got["reserve"] == 250.0


def test_a_quiet_day_that_stayed_below_its_usual_price_is_no_error(tmp_path):
    """The highest hour of a mild day can be cheaper than usual, which leaves no rise to split."""
    runs = texas_runs(date(2026, 12, 18), 3)
    last = runs["run_utc"] >= daily.day_start("ercot", date(2026, 12, 20))
    runs.loc[last, ["energy", *daily.LOCATIONS["ercot"]]] = 11.0
    store_texas(tmp_path, runs)
    assert texas_run(tmp_path, collecting=False) == {"day": "2026-12-20", "status": "quiet"}
    assert live.read_status(tmp_path)["ercot"]["why_error"] is None
    with pytest.raises(daily.NotPosted, match="no price parts"):         # parts that are not there are still one
        cl.explain("ercot", cl.texas_tables(tmp_path).between(None, TX_AT), {"top_utc": TX_AT, "top_zone": WEST, "top_price": 900.0, "top_usual": 27.0}, 1.0)


def test_the_day_is_collected_before_it_is_explained(tmp_path):
    runs = texas_hour(texas_runs(date(2026, 12, 18), 3), west=900.0)
    last = runs["run_utc"].dt.tz_convert(TZ).dt.date == date(2026, 12, 20)
    store_texas(tmp_path, runs)
    for table in ("runs", "lines", "hours"):
        for path in (tmp_path / table / "ercot").glob("*/2026-12-20*"):
            path.unlink()
    asked = []

    def read_day(day, source, partial=False, listed=None):
        asked.append(day)
        if day != date(2026, 12, 20):
            raise daily.NotPosted("gone")
        return {"runs": runs[last], "lines": texas_lines(runs[last]), "hours": pd.DataFrame({"ts_utc": runs["run_utc"][last][:1], "load": 1.0})}

    source = type("S", (), {"list": staticmethod(lambda report: [])})
    assert texas_run(tmp_path, collecting=False) == {"day": "2026-12-20", "status": "no files"}
    got = texas_run(tmp_path, source, read_texas=read_day)
    assert got["kind"] == "local" and got["named"] and date(2026, 12, 20) in asked


def test_an_error_on_ercots_page_stays_in_the_status_when_the_day_was_already_held(tmp_path):
    class Down:
        def list(self, report):
            raise RuntimeError("403 for https://www.ercot.com")

    store_texas(tmp_path, texas_hour(texas_runs(date(2026, 12, 18), 3), west=900.0))
    assert texas_run(tmp_path, Down())["status"] == "explained"
    assert "403" in live.read_status(tmp_path)["ercot"]["why_error"]
    assert texas_run(tmp_path, collecting=False)["status"] == "explained"


def test_a_line_in_texas_is_told_in_words_and_by_its_two_ends(tmp_path):
    words, texts = told(tmp_path, {**LOCAL, "lines": [{"line": f"{TX_LINE} | DELMSAN5", "together": [], "dollars": 389.4, "low": 341.8, "high": 431.2}]}, "ercot")
    assert words["lines"] == [{"id": "l1", "plain": "a line into San Antonio from the southeast", "label": "Pawnee to Calaveras, 345 kV"}] and texts["l1.dollars"] == "$389"


def test_a_high_price_of_reserves_in_texas_is_given_in_dollars(tmp_path):
    """High for the month can be a few cents there, so the reader gets the figure."""
    wide = {"kind": "market-wide", "shared_above": 912.0, "congestion_above": 18.0, "congestion": 18.4, "reserve": 0.544, "named": False, "lines": [], "fails": [], "top_fail": None}
    assert told(tmp_path, {**wide, "reserves": True}, "ercot")[1]["reserve"] == "$0.54"
    assert "reserve" not in told(tmp_path / "b", {**wide, "reserves": False}, "ercot")[1]
    assert "reserve" not in told(tmp_path / "c", {**wide, "reserves": True}, "spp")[1]


def test_the_rule_is_replayed_in_texas(tmp_path):
    for n, (change, kind) in enumerate((({"energy": 900.0, "reserve": 250.0}, "market-wide"), ({"west": 900.0}, "local"))):
        store_texas(tmp_path / str(n), texas_hour(texas_runs(date(2026, 12, 18), 3), **change))
        got = cl.replay("ercot", date(2026, 12, 18), date(2026, 12, 20), 1.0, tmp_path / str(n), tables=cl.texas_tables(tmp_path / str(n)), resamples=200)
        assert got["day"].tolist() == [pd.Timestamp("2026-12-20")] and got["kind"].tolist() == [kind]
        assert got["line"].tolist() == [TX_LINE if kind == "local" else ""] and got["named"].tolist() == [kind == "local"]
