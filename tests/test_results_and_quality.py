"""The results registry behind RESULTS.md, and the data quality checks."""
from datetime import date

import pandas as pd
import pytest

from ppf import clean, results


def test_registered_number_appears_in_results_markdown_with_its_source(tmp_path):
    res = results.Results(tmp_path / "results.json")
    res.add("nyiso.spikes.intervals", 1234, "1,234", source="ppf.spikes.flag")
    md = res.to_markdown()
    assert "`nyiso.spikes.intervals`" in md and "1,234" in md and "ppf.spikes.flag" in md


def test_registering_the_same_key_with_a_different_value_fails(tmp_path):
    res = results.Results(tmp_path / "results.json")
    res.add("k", 1.0, "1.0", source="s")
    res.add("k", 1.0, "1.0", source="s")
    with pytest.raises(ValueError):
        res.add("k", 2.0, "2.0", source="s")


def test_results_round_trip_through_disk(tmp_path):
    res = results.Results(tmp_path / "results.json")
    res.add("a.b", 0.25, "25%", source="s", note="share")
    res.save()
    again = results.Results.load(tmp_path / "results.json")
    assert again.text("a.b") == "25%"
    assert again.value("a.b") == 0.25


def test_missing_key_raises_a_clear_error(tmp_path):
    res = results.Results(tmp_path / "results.json")
    with pytest.raises(KeyError, match="not in RESULTS"):
        res.text("nope")


def test_markdown_is_sorted_so_reruns_produce_identical_files(tmp_path):
    a = results.Results(tmp_path / "a.json")
    a.add("z.one", 1, "1", source="s"); a.add("a.two", 2, "2", source="s")
    b = results.Results(tmp_path / "b.json")
    b.add("a.two", 2, "2", source="s"); b.add("z.one", 1, "1", source="s")
    assert a.to_markdown() == b.to_markdown()


@pytest.mark.parametrize("value,expected", [(1234567, "1,234,567"), (12, "12")])
def test_integer_format(value, expected):
    assert results.fmt_int(value) == expected


@pytest.mark.parametrize("value,decimals,expected", [(0.1234, 1, "12.3%"), (0.5, 0, "50%"), (0.00042, 2, "0.04%")])
def test_percent_format(value, decimals, expected):
    assert results.fmt_pct(value, decimals) == expected


@pytest.mark.parametrize("value,decimals,expected", [(1234.5, 0, "$1,235"), (-3.456, 2, "-$3.46"), (42.0, 2, "$42.00")])
def test_dollar_format(value, decimals, expected):
    assert results.fmt_usd(value, decimals) == expected


def five_min(day="2022-07-01", zone="Z", n=288):
    start = pd.Timestamp(day, tz="America/New_York").tz_convert("UTC")
    ts = pd.date_range(start, periods=n, freq="5min")
    return pd.DataFrame({"zone": zone, "ts_utc": ts, "lbmp": 30.0, "losses": 1.0, "congestion": 2.0})


def test_complete_day_has_no_missing_intervals():
    out = clean.find_missing_intervals(five_min(), "America/New_York", 5, ["Z"], date(2022, 7, 1), date(2022, 7, 1))
    assert out.empty


def test_missing_intervals_are_counted_per_zone_day():
    df = five_min().drop(index=[10, 11, 12])
    out = clean.find_missing_intervals(df, "America/New_York", 5, ["Z"], date(2022, 7, 1), date(2022, 7, 1))
    assert out.iloc[0]["missing"] == 3 and out.iloc[0]["found"] == 285


def test_a_wholly_absent_day_is_reported():
    out = clean.find_missing_intervals(five_min(), "America/New_York", 5, ["Z"], date(2022, 7, 1), date(2022, 7, 2))
    assert len(out) == 1 and out.iloc[0]["missing"] == 288


def test_fallback_day_expects_300_intervals():
    df = five_min("2022-11-06", n=300)
    out = clean.find_missing_intervals(df, "America/New_York", 5, ["Z"], date(2022, 11, 6), date(2022, 11, 6))
    assert out.empty


def test_identical_duplicates_are_not_conflicts_but_differing_ones_are():
    df = pd.concat([five_min().iloc[:3], five_min().iloc[[0]], five_min().iloc[[1]].assign(lbmp=99.0)])
    out = clean.find_duplicates(df, ["zone", "ts_utc"], ["lbmp"]).sort_values("ts_utc").reset_index(drop=True)
    assert len(out) == 2
    assert list(out["conflict"]) == [False, True]


def test_deduplication_keeps_the_last_row_in_file_order():
    df = pd.concat([five_min().iloc[:2], five_min().iloc[[1]].assign(lbmp=99.0)], ignore_index=True)
    out = clean.drop_duplicates(df, ["zone", "ts_utc"])
    assert len(out) == 2 and out["lbmp"].iloc[-1] == 99.0


def test_extreme_prices_are_listed_on_both_sides_and_nothing_is_clipped():
    df = five_min().iloc[:4].copy()
    df["lbmp"] = [999.99, 1000.0, -1000.0, 2500.0]
    out = clean.find_extreme_prices(df)
    assert sorted(out["lbmp"]) == [-1000.0, 1000.0, 2500.0]
    assert df["lbmp"].max() == 2500.0


def test_energy_disagreement_beyond_rounding_is_flagged():
    a = five_min(zone="A").iloc[:2]
    b = five_min(zone="B").iloc[:2].copy()
    b.loc[b.index[1], "lbmp"] = 30.5
    out = clean.find_energy_disagreement(pd.concat([a, b]))
    assert len(out) == 1 and out["spread"].iloc[0] == pytest.approx(0.5)


def test_hourly_comparison_flags_only_hours_beyond_tolerance():
    fm = five_min().iloc[:24].copy()
    fm.loc[fm.index[12:], "lbmp"] = 60.0
    hours = pd.DataFrame({"zone": "Z", "ts_utc": [fm["ts_utc"].iloc[0], fm["ts_utc"].iloc[12]],
                          "lbmp": [30.5, 75.0]})
    out = clean.compare_hourly(fm, hours)
    assert len(out) == 1 and out["diff"].iloc[0] == pytest.approx(-15.0)


def test_a_gap_of_exactly_three_cents_is_within_rounding():
    a = five_min(zone="A").iloc[:1]
    b = five_min(zone="B").iloc[:1].copy()
    b["lbmp"] = 30.03
    assert clean.find_energy_disagreement(pd.concat([a, b])).empty


@pytest.mark.parametrize("raw,expected", [
    ("temp_bin=>=85", "temp_bin.ge85"), ("temp_bin=<20", "temp_bin.lt20"), ("-3 to -1", "-3_to_-1"),
    (">3", "gt3"), ("hour_block=16-20", "hour_block.16-20"), ("highest quarter", "highest_quarter"),
])
def test_result_key_slugs_are_readable(raw, expected):
    assert results.slug(raw) == expected


def test_formats_never_show_negative_zero():
    assert results.fmt_pct(-0.0001, 1) == "0.0%"
    assert results.fmt_usd(-0.001, 2) == "$0.00"
    assert results.fmt_num(-0.01, 1) == "0.0"


def test_results_files_use_unix_line_endings_on_every_platform(tmp_path):
    res = results.Results(tmp_path / "results.json")
    res.add("a.b", 1, "1", source="s")
    res.add("a.c", 2, "2", source="s")
    res.save()
    md = res.write_markdown(tmp_path / "RESULTS.md")
    assert b"\r" not in (tmp_path / "results.json").read_bytes()
    assert b"\r" not in md.read_bytes()


def test_results_file_bytes_do_not_depend_on_the_order_numbers_were_registered(tmp_path):
    one, two = results.Results(tmp_path / "one.json"), results.Results(tmp_path / "two.json")
    for key, value in (("a.b", 1), ("z.y", 2), ("m.n", 3)):
        one.add(key, value, str(value), source="s")
    for key, value in (("m.n", 3), ("a.b", 1), ("z.y", 2)):
        two.add(key, value, str(value), source="s")
    one.save()
    two.save()
    assert (tmp_path / "one.json").read_bytes() == (tmp_path / "two.json").read_bytes()


def test_exact_halves_round_away_from_zero_the_way_the_browser_rounds_them():
    from ppf.results import fmt_int, fmt_num, fmt_pct, fmt_usd
    assert fmt_num(152.25, 1) == "152.3"          # a count of quarter-hours lands on exact halves
    assert fmt_num(0.125, 2) == "0.13"
    assert fmt_usd(-0.125, 2) == "-$0.13"
    assert fmt_usd(2.5, 0) == "$3"
    assert fmt_pct(0.5, 0) == "50%"
    assert fmt_int(2.5) == "3" and fmt_int(1234.5) == "1,235"


def test_rounding_leaves_ordinary_values_and_negative_zero_alone():
    from ppf.results import fmt_num, fmt_usd
    assert fmt_num(152.24, 1) == "152.2" and fmt_num(152.26, 1) == "152.3"
    assert fmt_usd(47.664, 2) == "$47.66"
    assert fmt_num(-0.04, 1) == "0.0" and fmt_usd(-0.001, 2) == "$0.00"


def test_live_numbers_are_listed_with_the_study_numbers(tmp_path):
    study = results.Results(tmp_path / "results.json")
    study.add("markets.q6.window_days", 1634, "1,634", source="ppf.compare.analyze")
    study.save()
    live = results.Results(tmp_path / "live.json")
    live.add("live.spp.avg_rt", 31.5, "$31.50", source="ppf.yesterday.day_summary")
    live.save()
    both = results.load_all(tmp_path / "results.json", tmp_path / "live.json")
    assert both.text("markets.q6.window_days") == "1,634" and both.text("live.spp.avg_rt") == "$31.50"
    assert "`live.spp.avg_rt`" in both.to_markdown()


def test_the_registries_load_without_a_live_file(tmp_path):
    study = results.Results(tmp_path / "results.json")
    study.add("a.b.c", 1, "1", source="s")
    study.save()
    assert list(results.load_all(tmp_path / "results.json", tmp_path / "missing.json").entries) == ["a.b.c"]


def test_a_key_in_both_registries_is_refused(tmp_path):
    for name in ("results.json", "live.json"):
        res = results.Results(tmp_path / name)
        res.add("live.spp.avg_rt", 31.5, "$31.50", source="s")
        res.save()
    with pytest.raises(ValueError, match="both"):
        results.load_all(tmp_path / "results.json", tmp_path / "live.json")


def test_saving_the_merged_registry_is_refused(tmp_path):
    study = results.Results(tmp_path / "results.json")
    study.save()
    with pytest.raises(ValueError):
        results.load_all(tmp_path / "results.json", tmp_path / "live.json").save()


def test_numbers_about_causes_are_printed_in_a_file_for_each_market(tmp_path):
    res = results.Results(tmp_path / "results.json")
    res.add("nyiso.q1.spikes", 5, "5", source="s")
    res.add("causes.nyiso.e01.size", 34210.4, "$34,210", source="s")
    res.add("causes.nyiso.e01.l1.range", [9.12345678, 20.0], "$9 to $20", source="s")
    res.add("causes.spp.e01.size", 79750.0, "$79,750", source="s")
    main = res.write_markdown(tmp_path / "RESULTS.md").read_text(encoding="utf-8")
    assert "`nyiso.q1.spikes`" in main and "causes.nyiso.e01" not in main
    assert "(results/causes_nyiso.md)" in main and "(results/causes_spp.md)" in main
    mine = (tmp_path / "results" / "causes_nyiso.md").read_text(encoding="utf-8")
    assert "## causes.nyiso.e01" in mine and "9.12346 to 20" in mine and "spp" not in mine


def test_the_files_on_causes_are_named_as_a_list_a_person_would_write(tmp_path):
    res = results.Results(tmp_path / "results.json")
    link = lambda m: f"[results/causes_{m}.md](results/causes_{m}.md)"        # noqa: E731
    for market, said in (("nyiso", f"they are in {link('nyiso')}."), ("spp", f"they are in {link('nyiso')} and {link('spp')}."),
                         ("caiso", f"they are in {link('caiso')}, {link('nyiso')} and {link('spp')}.")):
        res.add(f"causes.{market}.e01.size", 1.0, "$1", source="s")
        assert said in res.to_markdown()


def test_every_printed_results_file_is_small_enough_for_github_to_show():
    from ppf import config
    for path in [config.RESULTS_MD, *(config.ROOT / "results").glob("*.md")]:
        assert path.stat().st_size < 512 * 1024, path.name
