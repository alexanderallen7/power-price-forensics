"""The README is rendered from a template so that every number in it comes from the results registry."""
import re

import pytest

from ppf import config, readme, sitebuild
from ppf.results import Results


@pytest.fixture
def res(tmp_path):
    r = Results(tmp_path / "results.json")
    r.add("a.count", 1234, "1,234", source="s", note="things counted")
    r.add("a.share", 0.26, "26%", source="s")
    return r


def template(tmp_path, text):
    path = tmp_path / "README.template.md"
    path.write_text(text, encoding="utf-8")
    return path


def test_render_puts_registered_text_in_place_of_keys(tmp_path, res):
    path = template(tmp_path, "We counted {{ r('a.count') }} spikes, {{ r('a.share') }} of them at night.\n")
    assert readme.render(res, path) == "We counted 1,234 spikes, 26% of them at night.\n"


def test_render_can_list_the_data_sources_with_their_terms(tmp_path, res):
    path = template(tmp_path, "{% for s in sources %}{{ s.name }}: {{ s.terms }}\n{% endfor %}")
    lines = readme.render(res, path).splitlines()
    assert any(line.startswith("ERCOT: ") for line in lines)
    assert any(line.startswith("MISO: Bars ") for line in lines)


def test_render_words_a_count_out_of_a_total(tmp_path, res):
    res.add("a.total", 4, "4", source="s")
    res.add("a.some", 3, "3", source="s")
    res.add("a.none", 0, "0", source="s")
    path = template(tmp_path, "{{ of('a.total', 'a.total') }} / {{ of('a.some', 'a.total') }} / {{ of('a.none', 'a.total') }}\n")
    assert readme.render(res, path) == "all 4 / 3 of the 4 / none of the 4\n"


def test_render_drops_the_second_period_after_a_clock_time(tmp_path, res):
    res.add("a.when", "2021-02-19T09:00", "February 19 at 9:00 a.m.", source="s")
    path = template(tmp_path, "It ended on {{ r('a.when') }}. Load fell at {{ r('a.when') }} and again later.\n")
    assert readme.render(res, path) == ("It ended on February 19 at 9:00 a.m. "
                                        "Load fell at February 19 at 9:00 a.m. and again later.\n")


def test_render_leaves_markdown_characters_alone(tmp_path, res):
    path = template(tmp_path, "Run `python -m ppf all` & read <RESULTS.md>.\n")
    assert readme.render(res, path) == "Run `python -m ppf all` & read <RESULTS.md>.\n"


def test_build_refuses_a_number_typed_by_hand(tmp_path, res):
    path = template(tmp_path, "We counted 987 spikes.\n")
    with pytest.raises(sitebuild.SiteError, match="987"):
        readme.build(res, template=path, out=tmp_path / "README.md", log=lambda *_: None)
    assert not (tmp_path / "README.md").exists()


def test_build_refuses_a_key_that_is_not_registered(tmp_path, res):
    path = template(tmp_path, "We counted {{ r('a.missing') }} spikes.\n")
    with pytest.raises(sitebuild.SiteError, match="a.missing"):
        readme.build(res, template=path, out=tmp_path / "README.md", log=lambda *_: None)


def test_build_refuses_an_em_dash(tmp_path, res):
    path = template(tmp_path, "Spikes are short \u2014 very short.\n")
    with pytest.raises(sitebuild.SiteError, match="em dash"):
        readme.build(res, template=path, out=tmp_path / "README.md", log=lambda *_: None)


def test_build_refuses_a_link_to_a_file_that_is_not_there(tmp_path, res):
    path = template(tmp_path, "![chart](docs/figures/nope.png)\n")
    with pytest.raises(sitebuild.SiteError, match="nope.png"):
        readme.build(res, template=path, out=tmp_path / "README.md", root=tmp_path, log=lambda *_: None)


def test_build_writes_the_file_when_everything_checks_out(tmp_path, res):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "plan.md").write_text("plan")
    path = template(tmp_path, "We counted {{ r('a.count') }} spikes. See [the plan](docs/plan.md).\n")
    out = readme.build(res, template=path, out=tmp_path / "README.md", root=tmp_path, log=lambda *_: None)
    assert out.read_text(encoding="utf-8") == "We counted 1,234 spikes. See [the plan](docs/plan.md).\n"


# The real README ----------------------------------------------------------------------------

def test_committed_readme_matches_the_template_and_the_registry():
    res = Results.load(config.RESULTS_JSON)
    assert (config.ROOT / "README.md").read_text(encoding="utf-8") == readme.render(res)


def test_committed_readme_passes_its_own_checks():
    res = Results.load(config.RESULTS_JSON)
    assert readme.problems(readme.render(res), res, config.ROOT) == []


def test_committed_readme_has_the_sections_a_reader_needs():
    text = (config.ROOT / "README.md").read_text(encoding="utf-8")
    heads = [h.lower() for h in re.findall(r"^## (.+)$", text, flags=re.M)]
    for want in ("findings", "methods", "limitations", "run it yourself"):
        assert any(want in h for h in heads), want
    assert "docs/figures/hero.png" in text.split("## ")[0]          # hero image sits above the first section


def test_committed_readme_shows_the_market_chart_and_the_storm_replay():
    text = (config.ROOT / "README.md").read_text(encoding="utf-8")
    for want in ("docs/figures/markets_spike_rate.png", "docs/figures/uri_replay.gif",
                 "docs/figures/elliott_day_ahead_by_day.png"):
        assert want in text, want


def test_committed_readme_opens_with_what_it_is_then_findings_then_the_site_link():
    top = (config.ROOT / "README.md").read_text(encoding="utf-8").split("## ")[0]
    assert "whole bankroll" not in top
    assert top.index("million rows") < top.index("- **") < top.index("**Live site:**")


def test_committed_readme_says_which_dates_each_set_of_numbers_covers():
    text = (config.ROOT / "README.md").read_text(encoding="utf-8")
    heads = re.findall(r"^## (.+)$", text, flags=re.M)
    assert "Findings: four markets, January 2021 to November 2026" in heads
    assert "Findings: all seven markets, January 2021 to June 22, 2025" in heads
    assert "PJM, MISO and ISO-NE data ends June 22, 2025" in text


def test_committed_readme_shows_how_it_is_built_and_each_sources_terms():
    text = (config.ROOT / "README.md").read_text(encoding="utf-8")
    assert "## How it's built" in text
    sources = text.split("## Sources")[1]
    for name in ("NYISO", "ERCOT", "SPP", "CAISO", "EIA", "Open-Meteo", "PJM", "MISO", "ISO-NE"):
        assert f"| {name} |" in sources, name
