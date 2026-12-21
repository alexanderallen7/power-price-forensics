"""The site build: numbers must come from the results registry, and the build must be repeatable."""
import hashlib

import pytest

from ppf import sitebuild
from ppf.results import Results


@pytest.fixture
def res(tmp_path):
    r = Results(tmp_path / "results.json")
    r.add("a.count", 1234, "1,234", source="s", note="1234 things counted on 12 days")
    r.add("a.share", 0.26, "26%", source="s")
    return r


def page(body):
    return f"<html><head><title>t</title><style>.x{{width:10px}}</style></head><body>{body}<script>var a = 12345;</script></body></html>"


def test_registered_number_in_its_span_passes(res):
    html = page(f"<p>We counted {sitebuild.number_span(res, 'a.count')} spikes.</p>")
    assert sitebuild.check_html(html, res) == []


def test_number_span_carries_the_registered_text(res):
    assert sitebuild.number_span(res, "a.share") == '<span class="n" data-k="a.share">26%</span>'


def test_unregistered_key_cannot_be_rendered(res):
    with pytest.raises(KeyError):
        sitebuild.number_span(res, "a.missing")


def test_bare_number_in_prose_fails_the_check(res):
    problems = sitebuild.check_html(page("<p>We counted 987 spikes.</p>"), res)
    assert len(problems) == 1 and "987" in problems[0]


def test_bare_dollar_amount_and_percent_fail_the_check(res):
    problems = sitebuild.check_html(page("<p>Prices hit $4,500 in 31% of hours.</p>"), res)
    assert len(problems) == 2


def test_span_whose_text_was_edited_by_hand_fails(res):
    html = page('<p><span class="n" data-k="a.share">27%</span></p>')
    problems = sitebuild.check_html(html, res)
    assert len(problems) == 1 and "a.share" in problems[0]


def test_span_with_an_unknown_key_fails(res):
    problems = sitebuild.check_html(page('<p><span class="n" data-k="nope">5</span></p>'), res)
    assert len(problems) == 1 and "nope" in problems[0]


def test_registered_note_can_be_quoted_whole(res):
    html = page(f"<td>{sitebuild.note_span(res, 'a.count')}</td>")
    assert sitebuild.check_html(html, res) == []


@pytest.mark.parametrize("text", [
    "From 2021 through 2025.", "Each 5-minute interval.", "A 23-hour day and a 25-hour day.", "Around 5 p.m. or 7:15 a.m.",
    "Phase 2 adds six markets.", "See Q3 in the plan.", "A 95% interval.", "Posted on 2026-12-20.", "Report P-24A and EIA-930.",
    "The window opens on February 10 and closes on December 26.", "Spike hours per 1,000 hours.", "Of every 1,000 hours.",
])
def test_structural_numbers_are_allowed(res, text):
    assert sitebuild.check_html(page(f"<p>{text}</p>"), res) == []


@pytest.mark.parametrize("text", ["Prices rose 10 times in February.", "A rate per 2,000 hours.", "February 300 megawatts."])
def test_numbers_near_a_date_or_a_rate_are_still_checked(res, text):
    assert sitebuild.check_html(page(f"<p>{text}</p>"), res) != []


def test_numbers_inside_scripts_styles_and_example_boxes_are_ignored(res):
    html = page('<div class="example"><p>Say a plant sells 100 MWh at $30.</p></div>')
    assert sitebuild.check_html(html, res) == []


def test_markdown_check_accepts_registered_numbers_and_rejects_others(res):
    assert sitebuild.check_text("We counted 1,234 spikes, 26% of them in 2022.", res) == []
    problems = sitebuild.check_text("We counted 1,235 spikes.", res)
    assert len(problems) == 1 and "1,235" in problems[0]


def test_markdown_check_reads_a_comma_after_a_number_as_punctuation(res):
    assert sitebuild.check_text("The count was 1,234, and 26% of them came in 2022.", res) == []
    problems = sitebuild.check_text("The count was 1,235, and it rose.", res)
    assert len(problems) == 1 and "1,235" in problems[0]


def test_em_dashes_are_reported(res):
    assert sitebuild.style_problems("Prices rose \u2014 sharply.") != []
    assert sitebuild.style_problems("Prices rose sharply.") == []


def test_unsupported_market_claims_are_reported(res):
    assert sitebuild.style_problems("The model beats the market.") != []


def _digest(folder):
    h = hashlib.sha256()
    for f in sorted(folder.rglob("*")):
        if f.is_file():
            h.update(f.relative_to(folder).as_posix().encode())
            h.update(f.read_bytes())
    return h.hexdigest()


def make_site(root, body):
    (root / "templates").mkdir(parents=True)
    (root / "assets").mkdir()
    (root / "data").mkdir()
    (root / "assets" / "site.css").write_text("body{}")
    (root / "data" / "d.json").write_text("{}")
    (root / "templates" / "base.html").write_text(
        "<html><head><title>{{ title }}</title></head><body>{% block main %}{% endblock %}</body></html>")
    (root / "templates" / "index.html").write_text('{% extends "base.html" %}{% block main %}' + body + "{% endblock %}")
    return root


def test_build_fails_when_a_page_cites_a_number_that_is_not_registered(tmp_path, res):
    src = make_site(tmp_path / "site", "<p>There were 5,555 spikes.</p>")
    with pytest.raises(sitebuild.SiteError, match="5,555"):
        sitebuild.build(res, src=src, out=tmp_path / "out", pages=[("index.html", "Home")])


def test_build_fails_when_a_template_asks_for_a_missing_key(tmp_path, res):
    src = make_site(tmp_path / "site", "<p>{{ r('a.gone') }}</p>")
    with pytest.raises(KeyError):
        sitebuild.build(res, src=src, out=tmp_path / "out", pages=[("index.html", "Home")])


def test_build_copies_assets_and_data_and_writes_pages(tmp_path, res):
    src = make_site(tmp_path / "site", "<p>{{ r('a.count') }} spikes.</p>")
    out = tmp_path / "out"
    sitebuild.build(res, src=src, out=out, pages=[("index.html", "Home")])
    assert "1,234" in (out / "index.html").read_text()
    assert (out / "assets" / "site.css").exists() and (out / "data" / "d.json").exists()
    assert (out / ".nojekyll").exists()


def test_same_inputs_build_the_same_site(tmp_path, res):
    src = make_site(tmp_path / "site", "<p>{{ r('a.count') }} spikes, {{ r('a.share') }}.</p>")
    sitebuild.build(res, src=src, out=tmp_path / "one", pages=[("index.html", "Home")])
    sitebuild.build(res, src=src, out=tmp_path / "two", pages=[("index.html", "Home")])
    assert _digest(tmp_path / "one") == _digest(tmp_path / "two")


def test_ordered_keys_puts_named_checks_first_and_keeps_the_rest(res):
    res.add("q.rt.zeta", 1, "1", source="s")
    res.add("q.rt.alpha", 2, "2", source="s")
    res.add("q.rt.mid", 3, "3", source="s")
    res.add("q.da.alpha", 4, "4", source="s")
    assert sitebuild.ordered_keys(res, "q.rt.", ["mid", "zeta"]) == ["q.rt.mid", "q.rt.zeta", "q.rt.alpha"]


def test_tree_version_changes_when_any_file_changes(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "x.js").write_text("one")
    before = sitebuild.tree_version(tmp_path / "a")
    assert before == sitebuild.tree_version(tmp_path / "a")
    (tmp_path / "a" / "x.js").write_text("two")
    assert sitebuild.tree_version(tmp_path / "a") != before


def test_built_pages_link_assets_with_the_content_version(tmp_path, res):
    src = make_site(tmp_path / "site", '<p>{{ r("a.count") }}</p><script src="assets/app.js?v={{ v }}"></script>')
    sitebuild.build(res, src=src, out=tmp_path / "out", pages=[("index.html", "Home")])
    version = sitebuild.tree_version(src / "assets", src / "data")
    assert f"assets/app.js?v={version}" in (tmp_path / "out" / "index.html").read_text()


def test_long_text_entries_are_allowed_to_wrap(res):
    res.add("a.detail", "x", "2025-05-27 (11 zones, up to 51 missing); 2023-11-16 (11 zones)", source="s")
    span = sitebuild.number_span(res, "a.detail")
    assert 'class="n long"' in span
    assert sitebuild.check_html(page(f"<p>{span}</p>"), res) == []


def test_check_text_ignores_numbers_inside_fenced_code(res):
    text = "Run it:\n\n```\npython -m ppf serve   # http://127.0.0.1:8377\n```\n\nWe counted 1,234 spikes.\n"
    assert sitebuild.check_text(text, res) == []


def test_check_text_still_checks_prose_after_a_fence_closes(res):
    text = "```\nports 8377\n```\n\nWe counted 987 spikes.\n"
    problems = sitebuild.check_text(text, res)
    assert len(problems) == 1 and "987" in problems[0]


def test_sentence_ending_in_a_clock_time_gets_one_period():
    html = '<p>Load peaked on <span class="n" data-k="k">February 14 at 7:00 p.m.</span>. Then it fell.</p>'
    assert sitebuild.tidy(html) == '<p>Load peaked on <span class="n" data-k="k">February 14 at 7:00 p.m.</span> Then it fell.</p>'
    kept = '<p>At <span class="n" data-k="k">7:00 p.m.</span>, load peaked at <span class="n" data-k="j">69,692</span>.</p>'
    assert sitebuild.tidy(kept) == kept


def test_a_count_out_of_a_total_reads_naturally_when_it_is_all_or_none(res):
    res.add("b.total", 7, "7", source="s")
    res.add("b.all", 7, "7", source="s")
    res.add("b.some", 4, "4", source="s")
    res.add("b.none", 0, "0", source="s")
    span = sitebuild.number_span
    assert sitebuild.count_span(res, "b.all", "b.total") == f"all {span(res, 'b.all')}"
    assert sitebuild.count_span(res, "b.some", "b.total") == f"{span(res, 'b.some')} of the {span(res, 'b.total')}"
    assert sitebuild.count_span(res, "b.none", "b.total") == f"none of the {span(res, 'b.total')}"
    for key in ("b.all", "b.some", "b.none"):                     # every form still passes the number check
        assert sitebuild.check_html(page(f"<p>It held in {sitebuild.count_span(res, key, 'b.total')} markets.</p>"), res) == []
