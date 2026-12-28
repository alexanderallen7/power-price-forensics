"""The daily page's explanations: the store behind them, what they may see, and what happens when a file fails."""
import json
from datetime import date

import numpy as np
import pandas as pd
import pytest

from ppf import causes, causes_live as cl, live, markets, weights
from ppf.ingest import daily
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
    assert not got["named"] and "paired" in got["fails"]


# --- the store --------------------------------------------------------------------------------

def day_of(t: cl.Tables, day) -> cl.Tables:
    start, end = (daily.day_start("spp", (pd.Timestamp(day) + pd.Timedelta(days=n)).date()) for n in (0, 1))
    cut = lambda df: df[(df["ts_utc"] >= start) & (df["ts_utc"] < end)].reset_index(drop=True)
    return cl.Tables(cut(t.parts), cut(t.lines), cut(t.hours))


@pytest.mark.parametrize("day", ["2026-12-20", "2026-03-08", "2026-11-01"])         # an ordinary day and both clock changes
def test_a_stored_day_reads_back_as_it_was(tmp_path, day):
    t = day_of(spp(days=3, last=pd.Timestamp(day) + pd.Timedelta(days=1)), day)
    cl.write_spp(pd.Timestamp(day).date(), t, tmp_path)
    back = cl.read_spp(tmp_path)
    keys = {"parts": ["zone", "ts_utc"], "lines": ["name", "ts_utc"], "hours": ["ts_utc"]}
    for name, by in keys.items():
        want = getattr(t, name).sort_values(by, ignore_index=True)
        pd.testing.assert_frame_equal(getattr(back, name).sort_values(by, ignore_index=True)[want.columns], want, atol=1e-4, rtol=0, check_dtype=False)


def test_the_store_keeps_a_line_only_when_it_has_a_cost(tmp_path):
    t = day_of(spp(days=1), DAY)
    cl.write_spp(DAY.date(), t, tmp_path)
    text = live.day_path("lines", "spp", DAY.date(), tmp_path).read_text(encoding="utf-8")
    assert len(text.splitlines()) == 1 + t.lines["name"].nunique()
    assert (cl.read_spp(tmp_path).lines["cost"] != 0).all()


def test_day_files_go_on_top_of_the_history_file(tmp_path):
    t = spp(days=4)
    early = cl.Tables(*(getattr(t, n)[getattr(t, n)["ts_utc"] < daily.day_start("spp", DAY.date())] for n in ("parts", "lines", "hours")))
    cl.write_spp_history(early, tmp_path)
    cl.write_spp(DAY.date(), day_of(t, DAY), tmp_path)
    back = cl.read_spp(tmp_path)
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
    cl.write_spp_history(cl.Tables(*(getattr(spp(days=8, last="2026-12-14"), n) for n in ("parts", "lines", "hours"))), tmp_path)
    assert cl.collect_spp(None, tmp_path, now, quiet, fetch) == [date(2026, 12, n) for n in (15, 16, 17, 19, 20)]
    asked.clear()
    assert cl.collect_spp(None, tmp_path, now, quiet, fetch) == [] and asked == [date(2026, 12, 18)]


# --- one run ----------------------------------------------------------------------------------

STUDY = {"causes.spp.fit.penalty": 50.0, "causes.nyiso.fit.penalty": 50.0, "causes.spp.fit.forward.2022_on.all.r2": 0.8,
         "causes.nyiso.fit.forward.2022_on.all.r2": 0.8}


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
    cl.write_spp_history(t, tmp_path)
    got = cl.run(None, tmp_path, utc("2026-12-21 15:30"), Study, quiet, only=["spp"], fetch=None, resamples=200)["spp"]
    assert got["status"] == "explained" and got["day"] == "2026-12-20" and got["kind"] == "local" and got["named"]
    assert live.read_status(tmp_path)["spp"]["why_error"] is None


def test_a_quiet_day_is_reported_as_quiet(tmp_path):
    t = spp()
    store_prices(t, tmp_path)
    cl.write_spp_history(t, tmp_path)
    got = cl.run(None, tmp_path, utc("2026-12-21 15:30"), Study, quiet, only=["spp"], fetch=None, resamples=50)["spp"]
    assert got == {"day": "2026-12-20", "status": "quiet"}


def test_a_market_whose_files_fail_gets_no_explanation_and_the_others_do(tmp_path, monkeypatch):
    t = with_hour(spp(), AT, line=-900.0)
    store_prices(t, tmp_path)
    cl.write_spp_history(t, tmp_path)
    live.write_history("prices", "nyiso", prices_of(t).assign(zone=lambda d: d["zone"].map({"South Hub": "HUD VL", "North Hub": "LONGIL"})), tmp_path)

    def broken(*args, **kwargs):
        raise RuntimeError("503 for http://mis.nyiso.com/lines.zip")

    monkeypatch.setattr(cl, "nyiso_tables", broken)
    said = []
    got = cl.run(None, tmp_path, utc("2026-12-21 15:30"), Study, said.append, fetch=None, resamples=200)
    assert got["nyiso"]["status"] == "no files" and got["spp"]["status"] == "explained"
    assert "503" in live.read_status(tmp_path)["nyiso"]["why_error"] and any("503" in s for s in said)


def test_the_day_shown_without_its_line_costs_is_not_explained_from_an_older_day(tmp_path):
    t = with_hour(spp(), AT, line=-900.0)
    store_prices(t, tmp_path)
    early = cl.Tables(*(getattr(t, n)[getattr(t, n)["ts_utc"] < daily.day_start("spp", DAY.date())] for n in ("parts", "lines", "hours")))
    cl.write_spp_history(early, tmp_path)

    def nothing_new(files, day, partial=False):
        raise daily.NotPosted("SPP has not posted it")

    got = cl.run(None, tmp_path, utc("2026-12-21 15:30"), Study, quiet, only=["spp"], fetch=nothing_new)["spp"]
    assert got == {"day": "2026-12-20", "status": "no files"}


# --- what the page is told ---------------------------------------------------------------------

def told(tmp_path, answer: dict, market="spp") -> tuple[dict, dict]:
    res = Results(tmp_path / "live.json")
    words = cl.register(res, market, {"day": "2026-12-20", "status": "explained", **answer}, "South Hub" if market == "spp" else "LONGIL", True)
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
    (["fit", "top"], "fit", {"r2"}), (["top"], "top", set())])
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
    assert cl.register(res, "ercot", None, "HB_NORTH", True) == {"status": "not covered"}
    assert cl.register(res, "ercot", None, "HB_NORTH", False) == {"status": "quiet"}
    assert res.entries == {}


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
