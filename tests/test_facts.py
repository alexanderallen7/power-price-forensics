"""What the project is made of: the source table with each source's terms, and the counts on the home page."""
import json

import pytest

from ppf import facts
from ppf.results import Results


def test_every_source_says_what_it_is_used_for_and_what_its_terms_allow():
    names = [s.name for s in facts.SOURCES]
    assert names == ["NYISO", "ERCOT", "SPP", "CAISO", "EIA", "Open-Meteo", "Potomac Economics", "PJM", "MISO", "ISO-NE"]
    for s in facts.SOURCES:
        assert s.used_for and s.terms and s.link.startswith("https://"), s.name
        assert s.terms.endswith(".") and "\u2014" not in s.terms


def test_operators_whose_terms_bar_republishing_are_marked_not_read():
    by_name = {s.name: s for s in facts.SOURCES}
    assert [n for n, s in by_name.items() if not s.read] == ["PJM", "MISO", "ISO-NE"]
    assert all((s.gives == "nothing") == (not s.read) for s in facts.SOURCES)
    for name in ("PJM", "MISO", "ISO-NE"):
        assert "EIA" in by_name[name].used_for


def test_the_readme_names_the_sources_the_counted_rows_come_from():
    from ppf import config
    line = next(x for x in (config.ROOT / "README.md").read_text(encoding="utf-8").splitlines() if " million rows** of prices" in x)
    assert "fuel mix from NYISO, ERCOT, SPP, CAISO and EIA, stored" in line and "which makes 6 public sources of data" in line


def test_each_source_that_is_read_gives_rows_or_other_data_or_reports():
    """The row count has never held the temperatures, so it can't be said to come from Open-Meteo."""
    gives = lambda what: [s.name for s in facts.SOURCES if s.gives == what]        # noqa: E731
    assert gives("rows") == ["NYISO", "ERCOT", "SPP", "CAISO", "EIA"]
    assert gives("data") == ["Open-Meteo"]
    assert gives("reports") == ["Potomac Economics"]


@pytest.mark.parametrize("dataset,source", [("nyiso/da", "NYISO"), ("nyiso/eia_da_hr_zones", "EIA"), ("us/eia930", "EIA"), ("caiso/eia_rt_5min_zones", "EIA"),
                                            ("spp/reprice_rt", "SPP"), ("ercot/rt15", "ERCOT"), ("caiso/rt5m", "CAISO"), ("spp/lines_hourly", "SPP")])
def test_a_dataset_belongs_to_the_source_its_files_came_from(dataset, source):
    assert facts.source_of(dataset) == source


def test_rows_are_counted_from_the_stores_manifest(tmp_path):
    manifest = {"nyiso/da/year=2021/month=01/part.parquet": {"rows": 100, "sha256": "a"},
                "nyiso/da/year=2021/month=02/part.parquet": {"rows": 50, "sha256": "b"},
                "us/eia930/year=2021/month=01/part.parquet": {"rows": 7, "sha256": "c"}}
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest))
    assert facts.store_counts(path) == {"rows": 157, "partitions": 3, "datasets": 2, "sources": {"NYISO", "EIA"}}


def test_amendments_are_counted_from_the_plans_log():
    text = ("## Amendment log\n\n| Date | Section | Change | Reason | Before or after results |\n|---|---|---|---|---|\n"
            "| 2026-12-18 | Q3 | x | y | After. Post hoc. |\n| 2026-12-19 | Q6 | x | y | Before |\n"
            "| 2026-12-20 | Q6 | x | y | Before any comparison result, after seeing the quality log. |\n"
            "| 2026-12-22 | Q10 | x | y | After seeing results. |\n")
    assert facts.amendments(text) == {"total": 4, "after": 2, "before": 2}


def test_tests_are_counted_by_asking_pytest_what_it_would_run(tmp_path):
    (tmp_path / "test_two.py").write_text(
        "import pytest\n\ndef test_a():\n    pass\n\n@pytest.mark.parametrize('n', [1, 2, 3])\ndef test_b(n):\n    pass\n")
    assert facts.count_tests(tmp_path) == 4


def test_register_writes_the_counts_the_home_page_shows(tmp_path):
    res = Results(tmp_path / "results.json")
    res.add("nyiso.q1.spikes", 5, "5", "s")
    facts.register(res, counts={"rows": 33_377_222, "partitions": 900, "datasets": 44, "sources": {"NYISO", "ERCOT", "SPP", "CAISO", "EIA"}}, raw_files=8812, tests=700,
                   plan={"total": 27, "after": 14, "before": 13})
    assert res.text("build.rows") == "33,377,222" and res.text("build.rows_millions") == "33.4"
    assert res.text("build.tests") == "700" and res.text("build.raw_files") == "8,812"
    assert res.value("build.sources") == len(facts.SOURCES) and res.value("build.sources_read") == 7
    assert res.value("build.sources_data") == 6 and res.value("build.sources_rows") == 5       # the seventh gives reports
    assert res.text("build.amendments") == "27" and res.text("build.amendments_after") == "14"
    assert res.value("build.numbers") == 1                # the study's numbers, not counting these


def test_a_row_count_from_a_source_not_listed_for_it_stops_the_build(tmp_path):
    counts = {"rows": 1, "partitions": 1, "datasets": 1, "sources": {"NYISO", "ERCOT", "SPP", "EIA", "CAISO", "Open-Meteo"}}
    with pytest.raises(ValueError, match="Open-Meteo"):
        facts.register(Results(tmp_path / "results.json"), counts=counts, raw_files=1, tests=1, plan={"total": 1, "after": 0, "before": 1})


def test_registered_number_count_leaves_out_the_daily_numbers_and_itself(tmp_path):
    res = Results(tmp_path / "results.json")
    for key in ("nyiso.a", "markets.b", "live.c", "build.old"):
        res.add(key, 1, "1", "s")
    facts.register(res, counts={"rows": 1, "partitions": 1, "datasets": 1, "sources": {"NYISO", "ERCOT", "SPP", "CAISO", "EIA"}}, raw_files=1, tests=1,
                   plan={"total": 1, "after": 0, "before": 1})
    assert res.value("build.numbers") == 2
    assert "build.old" not in res.entries


def test_store_counts_skip_the_manifests_notes_on_source_files(tmp_path):
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({
        "nyiso/da/year=2021/month=01/part.parquet": {"rows": 100, "sha256": "a"},
        "source:nyiso/2021_da.zip": {"partitions": ["nyiso/da/year=2021/month=01/part.parquet"], "source_sha256": "b"},
    }), encoding="utf-8")
    assert facts.store_counts(path) == {"rows": 100, "partitions": 1, "datasets": 1, "sources": {"NYISO"}}


def test_tests_are_counted_when_the_projects_settings_make_pytest_quieter(tmp_path):
    (tmp_path / "pytest.ini").write_text("[pytest]\naddopts = -q\n")
    (tmp_path / "test_two.py").write_text("def test_a():\n    pass\n\ndef test_b():\n    pass\n")
    (tmp_path / "test_one.py").write_text("def test_c():\n    pass\n")
    assert facts.count_tests(tmp_path) == 3


def test_rows_of_the_line_files_are_counted_from_the_files_themselves(tmp_path):
    import pandas as pd

    from ppf import store
    store.write_partition("nyiso", "lines", 2026, 1, pd.DataFrame({"a": range(5)}), tmp_path)
    store.write_partition("nyiso", "rt5m", 2026, 1, pd.DataFrame({"a": range(99)}), tmp_path)        # already in the main manifest
    store.write_partition("spp", "lines_hourly", 2026, 1, pd.DataFrame({"a": range(7)}), tmp_path)
    (tmp_path / "spp" / "lines_hourly_day").mkdir(parents=True)
    pd.DataFrame({"a": range(2)}).to_parquet(tmp_path / "spp" / "lines_hourly_day" / "20261227.parquet")
    assert facts.causes_counts(tmp_path) == {"rows": 14, "partitions": 3, "datasets": 2, "sources": {"NYISO", "SPP"}}
