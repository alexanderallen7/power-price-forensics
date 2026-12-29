"""Why prices spiked (docs/plan.md, section 10): events, kinds and the bar for naming a line."""
import numpy as np
import pandas as pd
import pytest

from ppf import causes, clean, weights


def hours(start, prices, zone="LONGIL", usual=50.0):
    ts = pd.date_range(start, periods=len(prices), freq="h", tz="America/New_York").tz_convert("UTC")
    rt = np.array(prices, dtype=float)
    return pd.DataFrame({"zone": zone, "ts_utc": ts, "rt": rt, "baseline": usual, "rt_spike": rt >= 200})


# --- events ---------------------------------------------------------------------------------

def test_one_quiet_hour_does_not_split_an_event_and_two_do():
    ev = causes.find("nyiso", hours("2022-07-01 10:00", [300, 40, 300, 40, 40, 300]))
    assert ev.table["hours"].tolist() == [2, 1]
    assert ev.table["size"].tolist() == [500.0, 250.0]


def test_size_is_dollars_above_usual_over_spike_hours_only():
    ev = causes.find("nyiso", hours("2022-07-01 10:00", [250, 100, 400]))
    assert ev.table["size"].iloc[0] == (250 - 50) + (400 - 50)
    assert ev.table["peak"].iloc[0] == 400


def test_events_that_share_an_hour_are_one_and_the_largest_gives_the_headline():
    """A long day at a high price outranks one hour at a very high one."""
    long_day, one_hour = hours("2022-07-01 10:00", [400] * 5), hours("2022-07-01 14:00", [1500], zone="WEST")
    ev = causes.find("nyiso", pd.concat([long_day, one_hour]))
    assert len(ev.table) == 1
    row = ev.table.iloc[0]
    assert (row["zone"], row["locations"], row["size"], row["peak"]) == ("LONGIL", 2, 1750.0, 400.0)
    assert ev.of(row["event"])["zone"].nunique() == 2


def test_events_hours_apart_at_different_places_stay_apart():
    ev = causes.find("nyiso", pd.concat([hours("2022-07-01 10:00", [400]), hours("2022-07-01 11:00", [500], zone="WEST")]))
    assert len(ev.table) == 2 and ev.table["zone"].tolist() == ["WEST", "LONGIL"]


def test_a_location_can_bridge_two_events_of_another():
    a = hours("2022-07-01 10:00", [400, 40, 40, 40, 300])
    b = hours("2022-07-01 10:00", [210] * 5, zone="WEST")
    ev = causes.find("nyiso", pd.concat([a, b]))
    assert len(ev.table) == 1
    assert ev.table[["zone", "hours", "size"]].iloc[0].tolist() == ["WEST", 5, 800.0]
    head = ev.hours[ev.hours["headline"]]
    assert set(head["zone"]) == {"WEST"} and len(head) == 5


def test_a_locations_size_adds_up_all_of_its_spike_hours_in_the_event():
    """Long Island spiked twice while the west stayed up in between. Neither part is as large as the west's five hours, and both together are."""
    a = hours("2022-07-01 10:00", [900, 40, 40, 40, 1000])
    b = hours("2022-07-01 10:00", [290] * 5, zone="WEST")
    ev = causes.find("nyiso", pd.concat([a, b]))
    assert ev.table[["zone", "hours", "size", "peak"]].iloc[0].tolist() == ["LONGIL", 2, 1800.0, 1000.0]
    assert ev.table["event"].iloc[0] == "nyiso-20220701-10"
    assert ev.table["end_utc"].iloc[0] - ev.table["start_utc"].iloc[0] == pd.Timedelta(hours=5)
    head = ev.hours[ev.hours["headline"]]
    assert set(head["zone"]) == {"LONGIL"} and len(head) == 2 and head["run"].nunique() == 2


def test_ids_are_unique_and_use_the_market_clock():
    ev = causes.find("nyiso", pd.concat([hours("2022-07-01 22:00", [400]), hours("2022-07-02 22:00", [500])]))
    assert sorted(ev.table["event"]) == ["nyiso-20220701-22", "nyiso-20220702-22"]


# --- kinds ----------------------------------------------------------------------------------

@pytest.mark.parametrize("share,kind", [(0.0, "market-wide"), (0.25, "market-wide"), (0.26, "both"), (0.74, "both"),
                                        (0.75, "local"), (1.4, "local"), (-0.3, "market-wide"), (np.nan, "unknown")])
def test_kind_follows_the_local_share(share, kind):
    assert causes.kind_of(share) == kind


def parts(rows, shared, congestion):
    return pd.DataFrame({"zone": rows["zone"], "ts_utc": rows["ts_utc"], "energy": shared, "losses": 0.0, "shared": shared,
                         "congestion": congestion, "usual_shared": 45.0, "usual_congestion": 5.0})


def test_each_part_is_measured_above_its_own_usual_level():
    rows = hours("2022-07-01 10:00", [250, 450])
    out = causes.kinds(causes.find("nyiso", rows), parts(rows, [145.0, 145.0], [105.0, 305.0])).iloc[0]
    assert out["shared_above"] == 200 and out["congestion_above"] == 400
    assert out["local_share"] == pytest.approx(2 / 3) and out["kind"] == "both" and out["kind_thirds"] == "local"


def test_every_run_of_spike_hours_can_be_split_and_not_only_the_headline():
    """The monitors often write about a place that was not the event's most expensive one."""
    rows = pd.concat([hours("2022-07-01 10:00", [250, 450]), hours("2022-07-01 11:00", [300], zone="WEST")])
    ev = causes.find("nyiso", rows)
    p = pd.concat([parts(rows[rows["zone"] == "LONGIL"], [145.0, 145.0], [105.0, 305.0]),
                   parts(rows[rows["zone"] == "WEST"], [295.0], [5.0])])
    west = ev.hours[ev.hours["zone"] == "WEST"]
    assert len(ev.table) == 1 and west["run"].nunique() == 1
    out = causes.split(ev.hours, p, "run").set_index("run")
    assert out.loc[west["run"].iloc[0], "kind"] == "market-wide"
    assert sorted(out["kind"]) == ["both", "market-wide"]


def test_an_event_missing_a_part_of_an_hour_is_not_classed():
    rows = hours("2022-07-01 10:00", [250, 450])
    p = parts(rows, [145.0, 145.0], [105.0, 305.0]).iloc[:1]
    assert causes.kinds(causes.find("nyiso", rows), p)["kind"].iloc[0] == "unknown"


# --- the second count, at the typical location ------------------------------------------------

def three_zones():
    """Long Island is the headline and nearly all congestion. The other two paid more for what everyone shares."""
    rows = {"LONGIL": hours("2022-07-01 10:00", [850, 850]), "WEST": hours("2022-07-01 10:00", [250], zone="WEST"),
            "NORTH": hours("2022-07-01 11:00", [250], zone="NORTH")}
    ev = causes.find("nyiso", pd.concat(rows.values()))
    return ev, rows, pd.concat([parts(rows["LONGIL"], [205.0, 205.0], [645.0, 645.0]), parts(rows["WEST"], [245.0], [5.0]),
                                parts(rows["NORTH"], [205.0], [45.0])])


def test_the_second_count_takes_the_middle_share_of_the_zones_that_spiked():
    ev, _, p = three_zones()
    first, second = causes.kinds(ev, p).iloc[0], causes.typical(ev.hours, p).iloc[0]
    assert ev.table["zone"].tolist() == ["LONGIL"] and first["kind"] == "local"
    assert second["event"] == first["event"] and second["zones"] == 3
    assert second["local_share"] == pytest.approx(40 / 200) and second["kind"] == "market-wide"     # shares of 0, 0.2 and 0.8
    assert second["most_congested"] == "LONGIL"


def test_a_zone_counts_once_over_all_of_its_spike_hours():
    """Long Island has two runs in one event, bridged by the west. It is one zone out of two, and both runs count."""
    a = hours("2022-07-01 10:00", [450, 40, 40, 40, 250])
    b = hours("2022-07-01 10:00", [250] * 5, zone="WEST")
    ev = causes.find("nyiso", pd.concat([a, b]))
    spiked = a[a["rt_spike"]]
    p = pd.concat([parts(spiked, [45.0, 245.0], [405.0, 5.0]), parts(b, [245.0] * 5, [5.0] * 5)])
    assert ev.hours.loc[ev.hours["zone"] == "LONGIL", "run"].nunique() == 2
    second = causes.typical(ev.hours, p).iloc[0]
    assert second["zones"] == 2 and second["local_share"] == pytest.approx((400 / 600 + 0) / 2)


def test_an_event_with_one_zone_is_the_same_in_both_counts():
    rows = hours("2022-07-01 10:00", [250, 450])
    ev, p = causes.find("nyiso", rows), parts(rows, [145.0, 145.0], [105.0, 305.0])
    first, second = causes.kinds(ev, p).iloc[0], causes.typical(ev.hours, p).iloc[0]
    assert (second["zones"], second["kind"]) == (1, first["kind"]) and second["local_share"] == first["local_share"]


def test_an_event_is_not_classed_a_second_time_when_a_zone_is_missing_a_part():
    ev, _, p = three_zones()
    second = causes.typical(ev.hours, p[p["zone"] != "WEST"]).iloc[0]
    assert np.isnan(second["local_share"]) and second["kind"] == "unknown"


def test_the_zone_with_the_most_congestion_need_not_be_the_headline():
    """The west rose less in all and by more in congestion."""
    a, b = hours("2022-07-01 10:00", [850]), hours("2022-07-01 10:00", [650], zone="WEST")
    ev = causes.find("nyiso", pd.concat([a, b]))
    second = causes.typical(ev.hours, pd.concat([parts(a, [605.0], [245.0]), parts(b, [205.0], [445.0])])).iloc[0]
    assert ev.table["zone"].tolist() == ["LONGIL"] and second["most_congested"] == "WEST"


def test_no_zone_is_the_most_congested_when_two_are_level():
    """As when a cold snap lifts every zone and none has any congestion."""
    a, b = hours("2022-07-01 10:00", [850]), hours("2022-07-01 10:00", [650], zone="WEST")
    ev = causes.find("nyiso", pd.concat([a, b]))
    second = causes.typical(ev.hours, pd.concat([parts(a, [845.0], [5.0]), parts(b, [645.0], [5.0])])).iloc[0]
    assert second["zones"] == 2 and second["most_congested"] is None and second["kind"] == "market-wide"


# --- the location that rose the least ---------------------------------------------------------

def test_the_least_affected_location_is_read_over_the_headlines_spike_hours():
    """Over Long Island's two spike hours the west rose by $100 and the north fell by $30. What came later does not count."""
    rows = pd.concat([hours("2022-07-01 10:00", [850, 850]), hours("2022-07-01 10:00", [150, 50, 950], zone="WEST"),
                      hours("2022-07-01 10:00", [40, 30, 50], zone="NORTH")])
    got = causes.least(causes.find("nyiso", rows), rows).iloc[0]
    assert (got["event"], got["least"], got["least_rise"]) == ("nyiso-20220701-10", "NORTH", -30.0)
    assert got["gap"] == pytest.approx(1 + 30 / 1600) and got["gap_kind"] == "local"


@pytest.mark.parametrize("other, gap, kind", [(650.0, 0.25, "market-wide"), (450.0, 0.5, "both"), (250.0, 0.75, "local")])
def test_the_gap_is_the_share_of_the_rise_that_another_place_was_spared(other, gap, kind):
    rows = pd.concat([hours("2022-07-01 10:00", [850]), hours("2022-07-01 10:00", [other], zone="WEST")])
    got = causes.least(causes.find("nyiso", rows), rows).iloc[0]
    assert got["gap"] == pytest.approx(gap) and got["gap_kind"] == kind


def test_a_location_without_a_price_in_every_hour_is_not_the_least_affected():
    a = hours("2022-07-01 10:00", [850, 850])
    short = pd.concat([a, hours("2022-07-01 10:00", [60], zone="WEST")])
    alone = causes.least(causes.find("nyiso", short), short).iloc[0]
    assert alone["least"] is None and np.isnan(alone["gap"]) and alone["gap_kind"] == "unknown"
    rows = pd.concat([short, hours("2022-07-01 10:00", [80, 80], zone="NORTH")])
    assert causes.least(causes.find("nyiso", rows), rows).iloc[0]["least"] == "NORTH"


def test_an_event_is_set_against_one_other_place_at_a_time():
    """The west was spared a tenth of the rise and the north nine tenths. The capital is missing an hour, so it isn't used."""
    rows = pd.concat([hours("2022-07-01 10:00", [850, 850]), hours("2022-07-01 10:00", [770, 770], zone="WEST"), hours("2022-07-01 10:00", [130, 130], zone="NORTH"),
                      hours("2022-07-01 10:00", [60], zone="CAPITL"), hours("2022-07-05 10:00", [850])])
    got = causes.one_other(causes.find("nyiso", rows), rows).set_index("event")
    assert got.loc["nyiso-20220701-10"].to_dict() == {"local": 0.5, "both": 0.0, "market-wide": 0.5}
    assert got.loc["nyiso-20220705-10"].isna().all()                        # nothing to set it against


# --- where congestion is measured from ----------------------------------------------------------

def hub_parts(weights, first="2022-01-01", last="2024-12-31 23:00"):
    """Hourly prices at three places that move on their own, and the energy part an operator makes from them with these weights."""
    ts = pd.date_range(first, last, freq="6h", tz="UTC")
    rng = np.random.default_rng(3)
    price = pd.DataFrame({z: 40 + 160 * rng.random(len(ts)) for z in weights}, index=ts)
    energy = sum(w * price[z] for z, w in weights.items())
    return pd.concat([pd.DataFrame({"zone": z, "ts_utc": ts, "price": price[z].to_numpy(), "energy": energy.to_numpy()}) for z in weights], ignore_index=True), price


def test_how_much_each_place_counts_in_the_shared_part_is_found():
    parts, price = hub_parts({"LONGIL": 0.0, "WEST": 0.3, "NORTH": 0.7})
    got = causes.reference(parts)
    assert got.weights.round(6).to_dict() == {"LONGIL": 0.0, "NORTH": 0.7, "WEST": 0.3}
    later = price[price.index >= "2024-01-01"]
    apart = later.max(axis=1) - later.min(axis=1)
    assert got.miss == pytest.approx(0, abs=1e-6) and got.apart == pytest.approx(apart[apart > 50].median())


def test_the_weights_are_fit_on_earlier_hours_and_judged_on_later_ones():
    """The reference moves in 2024. The weights stay those of the years before, and the miss shows it."""
    before, _ = hub_parts({"LONGIL": 0.5, "WEST": 0.5}, last="2023-12-31 18:00")
    after, price = hub_parts({"LONGIL": 0.9, "WEST": 0.1}, first="2024-01-01")
    got = causes.reference(pd.concat([before, after]))
    assert got.weights.round(6).to_dict() == {"LONGIL": 0.5, "WEST": 0.5}
    gap = (price["LONGIL"] - price["WEST"]).abs()
    assert got.miss == pytest.approx(0.4 * gap[gap > 50].median())


def test_events_that_hit_one_part_of_the_market_and_nowhere_else_are_counted_by_kind():
    """The second spike reached the west too, and the third was in the west alone."""
    rows = pd.concat([hours("2022-07-01 10:00", [850]), hours("2022-07-02 10:00", [850]), hours("2022-07-02 10:00", [700], zone="WEST"),
                      hours("2022-07-03 10:00", [850], zone="WEST"), hours("2022-07-04 10:00", [850])])
    found = causes.find("nyiso", rows)
    kinds = pd.DataFrame({"event": [f"nyiso-2022070{d}-10" for d in (1, 2, 3, 4)], "kind": ["local", "both", "market-wide", "both"]})
    assert causes.alone(found, kinds, ("LONGIL",)) == {"local": 1, "both": 1, "market-wide": 0}
    assert causes.alone(found, kinds, ("LONGIL", "WEST")) == {"local": 1, "both": 2, "market-wide": 1}
    assert causes.alone(found, kinds, ("NORTH",)) == {"local": 0, "both": 0, "market-wide": 0}


# --- lines ----------------------------------------------------------------------------------

LINES = {"CABLE | 1 | BASE CASE": 0.9, "FEEDER | 2 | LOSS OF X": -0.25, "STUB | 3 | BASE CASE": 0.03}


def fits(noise=0.0, drop=0.0, break_day=None, twin=False, n_days=110, seed=3, lines=LINES, costs=(1000.0, -200.0, 1000.0)):
    """A made-up grid with two intervals an hour. Long Island's congestion comes from three lines, or from `lines`."""
    rng = np.random.default_rng(seed)
    ts = pd.date_range("2022-05-01", periods=n_days * 48, freq="30min", tz="America/New_York").tz_convert("UTC")
    on = rng.random((len(ts), len(lines))) < 0.3
    cost = pd.DataFrame(rng.exponential(60 if lines is LINES else 20, (len(ts), len(lines))) * on, index=ts, columns=list(lines))
    if lines is LINES:
        cost["FEEDER | 2 | LOSS OF X"] *= -1
    day = pd.Series(clean.local_parts(ts.to_series(), "America/New_York")["local_date"].to_numpy(), index=ts)
    event = (day == pd.Timestamp("2022-06-24")) & (ts.tz_convert("America/New_York").hour.isin([17, 18]))
    cost.loc[event.to_numpy(), list(lines)] = list(costs)
    y = pd.DataFrame({"LONGIL": cost @ pd.Series(lines), "WEST": 0.0}, index=ts) + noise * rng.normal(size=(len(ts), 2))
    if break_day is not None:
        y.loc[event.to_numpy(), "LONGIL"] *= break_day
    long = cost.rename_axis("stamp").reset_index().melt(id_vars="stamp", var_name="constraint", value_name="cost")
    long = long[long["cost"] != 0]
    if twin:
        long = pd.concat([long, long[long["constraint"].str.startswith("CABLE")].assign(constraint="SISTER | 9 | BASE CASE")])
    keep = np.ones(len(ts), dtype=bool)
    if drop:
        keep = ~(event.to_numpy() & (np.arange(len(ts)) % 100 < drop * 100))
        first = np.flatnonzero(event.to_numpy())
        keep = np.ones(len(ts), dtype=bool)
        keep[first[:int(drop * len(first))]] = False
    panel = weights.build_panel(y[keep], long, day[keep])
    predicted = {k: weights.predictions(panel, 5, k) for k in ("main", "week", "forward")}
    spike = pd.DatetimeIndex(sorted(set(ts[event.to_numpy()].floor("h"))))
    actual = float(y.loc[event.to_numpy(), "LONGIL"].sum() / 2)
    return causes.Fits("nyiso", panel, 5, predicted, per_hour=2), spike, actual


def test_dollars_by_line_and_the_unexplained_part_add_up_to_the_charge():
    f, spike, actual = fits(noise=2.0)
    out = causes.explain_lines(f, "LONGIL", spike, actual, resamples=200)
    assert sum(e["dollars"] for e in out["entries"]) == pytest.approx(out["predicted"])
    assert out["predicted"] + out["unexplained"] == pytest.approx(actual)


def test_the_line_that_moved_the_price_is_named_and_not_the_costliest():
    """The stub costs as much as the cable and moves the price thirty times less."""
    f, spike, actual = fits(noise=2.0)
    out = causes.explain_lines(f, "LONGIL", spike, actual, resamples=200)
    assert out["passes"] and out["top"]["lines"] == ["CABLE | 1"]
    assert out["top"]["dollars"] == pytest.approx(2 * 900, rel=0.02)
    feeder = next(e for e in out["entries"] if e["lines"] == ["FEEDER | 2"])
    assert feeder["dollars"] > 0        # a negative cost times a negative weight raises the price
    assert causes.verdict(out, causes.explain_lines(f, "LONGIL", spike, actual, "week", 200)) == "firm"


def late(f, spike, cost):
    """Another cost for the cable in the second hour of the event. The fit never sees that day."""
    d = f.panel.days[f.panel.where[pd.Timestamp("2022-06-24")]]
    at, cable = d.stamps.floor("h") == spike[1], list(f.panel.names[d.cols]).index("CABLE | 1 | BASE CASE")
    d.Y[at, 0] += (cost - d.X[at, cable]) * 0.9
    d.X[at, cable] = cost


def test_the_line_that_led_the_event_need_not_lead_its_highest_hour():
    f, spike, actual = fits(noise=2.0)
    late(f, spike, 10.0)
    out = causes.explain_lines(f, "LONGIL", spike, actual, resamples=200, peak=spike[1])
    assert out["top"]["lines"] == ["CABLE | 1"] and out["top"]["peak"] == pytest.approx(9, abs=0.5)
    first = max(out["entries"], key=lambda e: e["peak"])
    assert first["lines"] == ["FEEDER | 2"] and first["peak"] == pytest.approx(50, abs=2) and first["peak_low"] < first["peak"] < first["peak_high"]
    assert out["peak_actual"] == pytest.approx(9 + 50 + 30, abs=5)


def test_an_hour_that_could_not_be_paired_has_no_dollars_of_its_own():
    f, spike, actual = fits(noise=2.0, drop=0.5)                        # the first of the two hours is gone
    out = causes.explain_lines(f, "LONGIL", spike, actual, resamples=50, peak=spike[0])
    assert np.isnan(out["peak_actual"]) and all(np.isnan(e["peak"]) for e in out["entries"])


def test_how_many_days_a_line_was_seen_on_and_how_often_it_leads_the_redraws():
    f, spike, actual = fits(noise=2.0)
    out = causes.explain_lines(f, "LONGIL", spike, actual, resamples=200)
    assert out["days"] == len(weights.days_used(f.panel, pd.Timestamp("2022-06-24"))) and out["top"]["days"] == out["days"]
    assert [e["lead"] for e in out["entries"]] == [1.0, 0.0, 0.0]


@pytest.mark.parametrize("change,failed", [
    (dict(noise=400.0), "fit"),                 # weights that do not hold up on other days
    (dict(noise=2.0, break_day=2.0), "close"),  # a charge the lines cannot reach
    (dict(noise=2.0, drop=0.75), "paired"),     # most of the event could not be matched
])
def test_below_the_bar_nothing_is_explained(change, failed):
    f, spike, actual = fits(**change)
    out = causes.explain_lines(f, "LONGIL", spike, actual, resamples=200)
    assert not out["checks"][failed] and not out["passes"]
    assert causes.verdict(out, None) == "not explained"
    assert out["predicted"] + out["unexplained"] == pytest.approx(actual)      # the numbers are shown anyway


def test_the_worst_day_is_the_one_with_the_most_squared_error_and_the_fit_is_scored_without_it():
    f, _, _ = fits(noise=2.0)
    before = causes.location_scores(f, "main").query("span == '2022 on' and zone == 'all'").iloc[0]
    bad = f.panel.where[pd.Timestamp("2022-07-04")]
    f.predicted["main"][bad] = f.predicted["main"][bad] + 500.0           # one day's weights went wrong
    broken = causes.location_scores(f, "main").query("span == '2022 on' and zone == 'all'").iloc[0]
    out = causes.worst_day(f)
    assert out["day"] == pd.Timestamp("2022-07-04") and out["share"] > 0.9
    assert broken["r2"] < 0 < out["r2"] == pytest.approx(before["r2"], abs=0.01)
    kept = [i for i in range(len(f.panel.days)) if i != bad]
    actual, guess = (np.vstack([rows[i] for i in kept]) for rows in ([d.Y for d in f.panel.days], f.predicted["main"]))
    assert out["r2"] == pytest.approx(weights.score(actual, guess)["r2"], abs=1e-9)


def test_a_market_whose_fit_is_weak_names_no_line():
    f, spike, actual = fits(noise=2.0)
    f.names_lines = False
    assert not causes.explain_lines(f, "LONGIL", spike, actual, resamples=50)["passes"]


def test_lines_the_fit_cannot_tell_apart_are_one_entry():
    f, spike, actual = fits(noise=2.0, twin=True)
    out = causes.explain_lines(f, "LONGIL", spike, actual, resamples=100)
    assert sorted(out["entries"][0]["lines"]) == ["CABLE | 1", "SISTER | 9"]
    assert out["entries"][0]["dollars"] == pytest.approx(1800, rel=0.02)


def test_the_range_of_a_long_event_is_as_wide_as_its_days_together():
    """Neighboring days are fit on nearly the same window, so their errors move together. Drawing each
    day's resamples on its own would let them cancel and make the range too narrow."""
    f, _, _ = fits(noise=40.0)
    whole = lambda d: pd.date_range(d, periods=24, freq="h", tz="America/New_York").tz_convert("UTC")
    first, second = whole("2022-06-08"), whole("2022-06-09")
    width = lambda h: (lambda e: e["high"] - e["low"])(next(
        e for e in causes.explain_lines(f, "LONGIL", h, 0.0, resamples=400)["entries"] if e["lines"] == ["CABLE | 1"]))
    assert width(first.append(second)) > 0.9 * (width(first) + width(second))


def test_leaning_on_nearby_days_is_said_when_only_the_stricter_fit_fails():
    good = {"passes": True, "top": {"lines": ["CABLE | 1"]}}
    assert causes.verdict(good, {"passes": False, "top": None}) == "leans on nearby days"
    assert causes.verdict(good, {"passes": True, "top": {"lines": ["FEEDER | 2"]}}) == "leans on nearby days"
    assert causes.verdict(good, {"passes": True, "top": {"lines": ["CABLE | 1"]}}) == "firm"


def test_the_shortcut_is_counted_where_congestion_is_large():
    f, _, _ = fits(noise=0.0)
    table = causes.shortcut(f).set_index("zone")
    assert table.loc["LONGIL", "n"] >= 4 and table.loc["WEST", "n"] == 0
    assert table.loc["LONGIL", "same"] < table.loc["LONGIL", "n"]


def test_the_other_lines_are_added_up_again_with_the_named_one_left_out():
    """The cable carries the event, and the other two can't make up for it. A twin that is always full with it can."""
    f, spike, actual = fits(noise=2.0)
    assert causes.without(f, "LONGIL", spike, ["STUB | 3"]) == pytest.approx(actual, rel=0.05)
    assert causes.without(f, "LONGIL", spike, ["CABLE | 1"]) < 0.5 * actual              # not zero, because chance overlaps lend them some of it
    f, spike, actual = fits(noise=2.0, twin=True)
    assert causes.without(f, "LONGIL", spike, ["CABLE | 1"]) == pytest.approx(actual, rel=0.05)
    assert causes.without(f, "LONGIL", spike, ["CABLE | 1", "SISTER | 9"]) < 0.5 * actual              # a pair goes together


def counted(event, effect):
    """The costliest line against the one that moved the price most, in four half hours of a made-up grid with these costs."""
    f, spike, _ = fits(costs=event, lines=effect)
    table = causes.shortcut(f).set_index("zone").loc["LONGIL"]
    at = f.panel.days[f.panel.where[pd.Timestamp("2022-06-24")]]
    return int(table["same"]), int(table["n"]), int((at.Y[:, 0] >= causes.SHORTCUT_FROM).sum())


def test_a_tie_for_the_highest_cost_counts_when_one_of_the_tied_lines_moved_the_price():
    """Costs at a cap tie often, and the file's order says nothing about which of the lines mattered."""
    tied = {"A STUB | 3 | BASE CASE": 0.03, "CABLE | 1 | BASE CASE": 0.9}
    assert counted([1000.0, 1000.0], tied) == (4, 4, 4)
    assert counted([1000.01, 1000.0], tied) == (0, 4, 4)             # a cent apart is no tie
    assert counted([1000.0, 1000.0, 1200.0], tied | {"Z STUB | 4 | BASE CASE": 0.02})[0] == 0            # tied below the highest


def test_a_line_at_its_limit_for_two_failures_is_one_line():
    """The cable costs most for one failure and moves the price most for another. Naming it is right either way."""
    assert counted([1000.0, 900.0], {"CABLE | 1 | BASE CASE": 0.05, "CABLE | 1 | LOSS OF X": 0.9}) == (4, 4, 4)
    split = {"CABLE | 1 | BASE CASE": 0.5, "CABLE | 1 | LOSS OF X": 0.5, "FEEDER | 2 | BASE CASE": 0.6}
    assert counted([900.0, 900.0, 1000.0], split) == (0, 4, 4)       # the cable's two parts add up to more than the feeder's one


def test_scores_come_by_location_and_year_and_leave_out_days_outside_the_window():
    f, _, _ = fits(noise=1.0)
    s = causes.location_scores(f, "main").set_index(["span", "zone"])
    assert s.loc[("2022", "LONGIL"), "share"] > 0.9
    assert s.loc[("2022 on", "all"), "n"] == sum(len(d.stamps) for d in f.panel.days)


# --- dispatch runs that are not all as long ---------------------------------------------------

def uneven(f):
    """The same made-up grid with its half hours cut where ERCOT might cut them: the first is in force for 50 minutes of each hour."""
    for d in f.panel.days:
        late = np.arange(len(d.stamps)) % 2 == 1
        hour = d.stamps.floor("h")
        d.stamps = pd.DatetimeIndex(np.where(late, (hour + pd.Timedelta(minutes=50)).values, hour.values), tz="UTC")
        d.until = np.where(late, (hour + pd.Timedelta(hours=1)).values, (hour + pd.Timedelta(minutes=50)).values)
    return f


def test_an_hours_dollars_are_averaged_by_how_long_each_run_was_in_force():
    f, spike, _ = fits(noise=2.0)
    f = uneven(f)
    d = f.panel.days[f.panel.where[pd.Timestamp("2022-06-24")]]
    at = d.stamps.floor("h") == spike[0]
    cable = list(f.panel.names[d.cols]).index("CABLE | 1 | BASE CASE")
    long, short = np.flatnonzero(at)                                     # in force for 50 minutes and for 10
    d.X[long, cable], d.Y[long, 0] = 4000.0, 4000 * 0.9 + 50 + 30
    out = causes.explain_lines(f, "LONGIL", spike[:1], 0.0, resamples=50, peak=spike[0])
    assert out["actual_paired"] == pytest.approx((50 * 3680 + 10 * d.Y[short, 0]) / 60) and out["peak_actual"] == pytest.approx(out["actual_paired"])
    assert out["top"]["dollars"] == pytest.approx((50 * 3600 + 10 * 900) / 60, rel=0.02) and out["top"]["peak"] == pytest.approx(out["top"]["dollars"])
    assert out["share_paired"] == pytest.approx(1.0) and out["checks"]["paired"]


def test_a_missing_run_is_missed_for_as_long_as_it_was_in_force():
    f, spike, actual = fits(noise=2.0)
    f = uneven(f)
    d = f.panel.days[f.panel.where[pd.Timestamp("2022-06-24")]]
    first = np.flatnonzero(d.stamps.floor("h") == spike[0])[0]
    keep = np.arange(len(d.stamps)) != first
    d.stamps, d.until, d.Y, d.X = d.stamps[keep], d.until[keep], d.Y[keep], d.X[keep]
    out = causes.explain_lines(f, "LONGIL", spike[:1], actual, resamples=50)
    assert out["share_paired"] == pytest.approx(10 / 60) and not out["checks"]["paired"]
