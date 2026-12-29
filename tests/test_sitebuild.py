"""The site build: numbers must come from the results registry, and the build must be repeatable."""
import hashlib

import pytest

from ppf import causes_study, sitebuild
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


def test_a_link_to_a_monitors_report_comes_from_the_list_and_stays_inside_it():
    link = sitebuild.report_page("CA-2022-Q4", 5)
    assert link.startswith("https://www.caiso.com/documents/2022-fourth-quarter-report") and link.endswith(".pdf#page=5")
    with pytest.raises(sitebuild.SiteError):
        sitebuild.report_page("CA-2022-Q9", 5)          # no such report
    with pytest.raises(sitebuild.SiteError):
        sitebuild.report_page("CA-2022-Q4", 500)        # it has 109 pages


def test_registered_note_can_be_quoted_whole(res):
    html = page(f"<td>{sitebuild.note_span(res, 'a.count')}</td>")
    assert sitebuild.check_html(html, res) == []


@pytest.mark.parametrize("text", [
    "From 2021 through 2025.", "Each 5-minute interval.", "A 23-hour day and a 25-hour day.", "Around 5 p.m. or 7:15 a.m.",
    "Phase 2 adds six markets.", "See Q3 in the plan.", "A 95% interval.", "Posted on 2026-12-20.", "Report P-24A and EIA-930.",
    "The window opens on February 10 and closes on December 26.", "Spike hours per 1,000 hours.", "Of every 1,000 hours.",
    "The job runs at 15:30 UTC.", "Inside the 5% to 95% range.", "Prices at SP-15, NP-15 and ZP-26.",
    "Charts are drawn with D3 and loaded as d3.",
])
def test_structural_numbers_are_allowed(res, text):
    assert sitebuild.check_html(page(f"<p>{text}</p>"), res) == []


@pytest.mark.parametrize("text", ["Prices rose 10 times in February.", "A rate per 2,000 hours.", "February 300 megawatts.",
                                  "It fell 5% to 95% of its level.", "About 15:30 hours.", "Unit XP-15."])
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


# The "Yesterday" page is rebuilt by the daily job, so its template has to hold in every state the store can be in.

def _live_registry(markets: dict[str, dict]) -> Results:
    from ppf import results as registry
    res = registry.Results.load()                       # the study's numbers, as committed
    res.drop_prefix("live.")
    for key, flags in markets.items():
        k = f"live.{key}"
        for name, text in (("day", "December 20, 2026"), ("avg_rt", "$31.50"), ("avg_da", "$30.25"), ("n_spikes", "2"),
                           ("top_price", "$412.07"), ("top_where", "North Hub"), ("top_hour", "6:00 p.m.")):
            res.add(f"{k}.{name}", text, text, source="s")
        if flags["scored"]:
            for name, text in (("day_hours", "48"), ("day_mae_da", "$9.10"), ("day_mae_model", "$10.02"), ("day_change", "+10.1%"),
                               ("day_direction", "58.3%")):
                res.add(f"{k}.{name}", text, text, source="s")
        if flags["tallied"]:
            for name, text in (("tally_first", "June 23, 2025"), ("tally_days", "540"), ("tally_span", "547"), ("tally_mae_da", "$12.00"),
                               ("tally_mae_model", "$13.50"), ("tally_change", "+12.5%"), ("tally_days_lower", "201"),
                               ("tally_cover90", "84.0%"), ("tally_on_the_day", "3")):
                res.add(f"{k}.{name}", text, text, source="s")
        if flags["has_skill"]:
            res.add(f"{k}.tally_bss", "-1.9%", "-1.9%", source="s")
    if markets:
        for name, text in (("summary.top_price", "$412.07"), ("summary.top_where", "North Hub"), ("summary.top_market", "SPP")):
            res.add(f"live.{name}", text, text, source="s")
        res.add("live.summary.spike_markets", 1, "1", source="s")
    res.add("live.markets_updated", len(markets), str(len(markets)), source="s")
    res.add("live.updated", "x", "December 21, 2026 at 15:30 UTC", source="s")
    for name, text in (("all.n", "52,000"), ("all.worst_share", "99.82%"), ("replay.identical", "290,000"), ("replay.n", "290,000"),
                       ("cutoff.days", "30"), ("cutoff.identical", "5,000"), ("cutoff.n", "5,000")):
        if f"livecheck.{name}" not in res.entries:
            res.add(f"livecheck.{name}", text, text, source="s")
    return res


def _live_context(markets: dict[str, dict], top_is_spike: bool = True) -> dict:
    rows = [{"key": key, "name": key.upper(), "region": "Somewhere", "clock": "Central", "reference": "SP-15",
             "day": "2026-12-20", "day_text": "December 20, 2026", "rt_version": flags.get("rt_version", "first"),
             "error": flags.get("error"), "top_is_spike": top_is_spike, "made_utc": None, "change": 0.125,
             "study_change": 0.13, "chart": {}, "months": [], **{f: flags[f] for f in ("scored", "tallied", "has_skill")}}
            for key, flags in markets.items()]
    summary = {"top_market": "spp", "top_is_spike": top_is_spike, "spike_markets": 1} if rows else None
    return {"updated_utc": "2026-12-21T15:30:00Z", "summary": summary, "markets": rows,
            "not_updated": [{"key": "pjm", "name": "PJM", "reason": "Needs a free account."}]}


FULL = {"scored": True, "tallied": True, "has_skill": True}


@pytest.mark.parametrize("markets", [
    {},                                                                     # the store has never been built
    {"spp": FULL},
    {"spp": FULL, "caiso": {"scored": False, "tallied": True, "has_skill": True}},      # no forecast for the latest day
    {"spp": {"scored": False, "tallied": False, "has_skill": False}},                   # prices but no forecast at all
    {"nyiso": FULL, "ercot": {**FULL, "error": "RuntimeError: 503"}},                   # one operator could not be read
])
def test_the_yesterday_page_builds_in_every_state_of_the_store(tmp_path, markets):
    from ppf import config
    built = sitebuild.build(_live_registry(markets), src=config.SITE_SRC, out=tmp_path / "out",
                            pages=[("yesterday.html", "Yesterday")], context={"live": _live_context(markets)}, log=lambda _: None)
    html = (tmp_path / "out" / "yesterday.html").read_text(encoding="utf-8")
    assert built == ["yesterday.html"]
    assert ("No market has a complete day" in html) == (not markets)
    for key in markets:
        assert f'id="m-{key}"' in html


def test_the_yesterday_page_says_so_when_there_was_no_spike(tmp_path):
    from ppf import config
    markets = {"spp": FULL}
    sitebuild.build(_live_registry(markets), src=config.SITE_SRC, out=tmp_path / "out", pages=[("yesterday.html", "Yesterday")],
                    context={"live": _live_context(markets, top_is_spike=False)}, log=lambda _: None)
    html = (tmp_path / "out" / "yesterday.html").read_text(encoding="utf-8")
    assert "No market that updates had a price spike" in html


def test_a_market_that_could_not_be_read_is_named_on_the_page(tmp_path):
    from ppf import config
    markets = {"spp": FULL, "ercot": {**FULL, "error": "RuntimeError: 503 for a url"}}
    sitebuild.build(_live_registry(markets), src=config.SITE_SRC, out=tmp_path / "out", pages=[("yesterday.html", "Yesterday")],
                    context={"live": _live_context(markets)}, log=lambda _: None)
    html = (tmp_path / "out" / "yesterday.html").read_text(encoding="utf-8")
    assert "could not read the files for ERCOT" in html
    assert "503" not in html                               # the raw error stays in the store, not on the page


def test_the_yesterday_page_is_about_the_four_markets_whose_files_may_be_republished(tmp_path):
    from ppf import config
    markets = {"spp": FULL}
    sitebuild.build(_live_registry(markets), src=config.SITE_SRC, out=tmp_path / "out", pages=[("yesterday.html", "Yesterday")],
                    context={"live": _live_context(markets)}, log=lambda _: None)
    html = (tmp_path / "out" / "yesterday.html").read_text(encoding="utf-8")
    assert "preliminary" not in html and "six markets" not in html.lower()
    assert "NYISO, ERCOT, SPP and CAISO" in html


def test_the_daily_page_is_in_the_navigation():
    assert ("yesterday.html", "Yesterday") in sitebuild.PAGES


# --------------------------------------------------------------------------------------------- navigation and head

def _real_base(tmp_path, res, page="markets.html", title="Seven markets"):
    """A one-line page built on the site's real base template."""
    from ppf import config
    src = tmp_path / "site"
    (src / "templates").mkdir(parents=True)
    (src / "assets").mkdir()
    for name in ("base.html", "_parts.html"):
        (src / "templates" / name).write_text((config.SITE_SRC / "templates" / name).read_text(encoding="utf-8"), encoding="utf-8")
    (src / "templates" / page).write_text(
        '{% extends "base.html" %}{% from "_parts.html" import in_short %}'
        "{% block description %}What the page says.{% endblock %}"
        "{% block main %}<h1>Title</h1>{% call in_short() %}<p>Plain sentence.</p>{% endcall %}{% endblock %}", encoding="utf-8")
    sitebuild.build(res, src=src, out=tmp_path / "out", pages=[(page, title)], context={}, log=lambda _: None)
    return (tmp_path / "out" / page).read_text(encoding="utf-8")


def test_the_menu_has_seven_entries_and_names_every_page_once():
    tops = [entry[0] if isinstance(entry[1], str) else entry[0] for entry in sitebuild.NAV]
    assert [e[1] if isinstance(e[1], str) else e[0] for e in sitebuild.NAV] == [
        "Home", "Yesterday", "Findings", "Case studies", "Model", "Explorer", "About"]
    assert len(tops) == 7
    listed = [p for entry in sitebuild.NAV for p in ([entry] if isinstance(entry[1], str) else entry[1])]
    assert sorted(listed) == sorted(sitebuild.PAGES)
    groups = {entry[0]: [label for _, label in entry[1]] for entry in sitebuild.NAV if not isinstance(entry[1], str)}
    assert groups == {"Findings": ["Why prices spiked", "Seven markets", "New York study"],
                      "Case studies": ["Long Island, June 2025", "SPP, December 2026", "Winter Storm Uri", "Winter Storm Elliott"],
                      "Model": ["Forecast model", "Trading test"], "About": ["Primer", "Methods"]}


def test_a_page_marks_itself_and_its_group_in_the_menu(tmp_path, res):
    html = _real_base(tmp_path, res)
    assert '<a href="markets.html" aria-current="page">Seven markets</a>' in html
    assert html.count('aria-current="page"') == 1
    assert 'class="group current"' in html
    assert '<button class="menu-button" type="button" aria-expanded="false" aria-controls="site-nav">Menu</button>' in html


def test_every_page_carries_link_preview_tags_and_an_icon(tmp_path, res):
    html = _real_base(tmp_path, res)
    url = sitebuild.SITE["url"]
    for tag in ('<meta property="og:title" content="Seven markets | Power Price Forensics">',
                '<meta property="og:description" content="What the page says.">',
                f'<meta property="og:url" content="{url}markets.html">',
                f'<meta property="og:image" content="{url}assets/preview.png">',
                '<meta property="og:image:width" content="1200">', '<meta property="og:image:height" content="630">',
                '<meta name="twitter:card" content="summary_large_image">',
                f'<meta name="twitter:image" content="{url}assets/preview.png">',
                '<meta name="twitter:title" content="Seven markets | Power Price Forensics">',
                '<meta name="description" content="What the page says.">',
                '<link rel="icon" href="assets/favicon.svg" type="image/svg+xml">'):
        assert tag in html, tag


def test_the_in_short_box_sits_under_the_title(tmp_path, res):
    html = _real_base(tmp_path, res)
    assert '<h1>Title</h1><div class="in-short"><p class="in-short-label">In short</p><p>Plain sentence.</p></div>' in html.replace("\n", "")


def test_every_page_template_has_an_in_short_box_right_after_its_title():
    import re
    from ppf import config
    for name, _ in sitebuild.PAGES:
        source = (config.SITE_SRC / "templates" / name).read_text(encoding="utf-8")
        if "{% extends \"case.html\" %}" in source:
            source = (config.SITE_SRC / "templates" / "case.html").read_text(encoding="utf-8")
        assert re.search(r"</h1>\s*\{% call in_short\(\) %\}", source), name


def test_a_documents_title_is_split_from_its_body():
    from markupsafe import Markup
    title, body = sitebuild.split_title(Markup("<h1>A short <em>primer</em></h1>\n<p>Text.</p>"))
    assert title == "A short primer" and str(body) == "<p>Text.</p>"
    with pytest.raises(sitebuild.SiteError):
        sitebuild.split_title(Markup("<p>No title.</p>"))


def test_a_details_toggle_can_carry_an_anchor(tmp_path, res):
    from ppf import config
    src = tmp_path / "site"
    (src / "templates").mkdir(parents=True)
    (src / "assets").mkdir()
    for name in ("base.html", "_parts.html"):
        (src / "templates" / name).write_text((config.SITE_SRC / "templates" / name).read_text(encoding="utf-8"), encoding="utf-8")
    (src / "templates" / "methods.html").write_text(
        '{% extends "base.html" %}{% from "_parts.html" import details %}{% block main %}<h1>Title</h1>'
        '{% call details("the rule", id="rule") %}<p>Folded.</p>{% endcall %}'
        '{% call details("the rest") %}<p>Also folded.</p>{% endcall %}{% endblock %}', encoding="utf-8")
    sitebuild.build(res, src=src, out=tmp_path / "out", pages=[("methods.html", "Methods")], context={}, log=lambda _: None)
    html = (tmp_path / "out" / "methods.html").read_text(encoding="utf-8")
    assert '<details class="more" id="rule"><summary>Details: the rule</summary>' in html
    assert '<details class="more"><summary>Details: the rest</summary>' in html


def test_every_page_can_list_the_sources_and_their_terms(tmp_path, res):
    from ppf import facts
    src = tmp_path / "site"
    (src / "templates").mkdir(parents=True)
    (src / "assets").mkdir()
    (src / "templates" / "methods.html").write_text(
        "<html><body><table>{% for s in sources %}<tr><td>{{ s.name }}</td><td>{{ s.used_for }}</td><td>{{ s.terms }}</td>"
        '<td><a href="{{ s.link }}">terms</a></td></tr>{% endfor %}</table><p>Read on {{ terms_read }}.</p></body></html>', encoding="utf-8")
    sitebuild.build(res, src=src, out=tmp_path / "out", pages=[("methods.html", "Methods")], context={}, log=lambda _: None)
    html = (tmp_path / "out" / "methods.html").read_text(encoding="utf-8")
    for source in facts.SOURCES:
        assert f"<td>{source.name}</td>" in html and source.link in html
    assert "Bars reproducing, distributing or making derivative works" in html       # MISO's line, as the plan records it
    assert f"Read on {facts.TERMS_READ}." in html


# --------------------------------------------------------------------------------------------- why prices spiked

def test_a_name_with_digits_must_be_one_the_study_wrote(res):
    words = sitebuild.words_in({"lines": [{"label": "Dunwoodie to Shore Road, 345 kV"}], "notes": {"a": "the Dunwoodie cable"}})
    assert words == {"dunwoodie to shore road, 345 kv", "the dunwoodie cable"}
    good = sitebuild.term_span("Dunwoodie to Shore Road, 345 kV")
    assert sitebuild.check_html(page(f"<p>{good}</p>"), res, words) == []
    start = sitebuild.term_span(sitebuild.capital("the Dunwoodie cable"))
    assert sitebuild.check_html(page(f"<p>{start}</p>"), res, words) == []                      # a sentence may start with one
    assert "is not in site/data/causes" in sitebuild.check_html(page(f"<p>{sitebuild.term_span('Leeds, 345 kV')}</p>"), res, words)[0]
    assert "345" in sitebuild.check_html(page("<p>Dunwoodie to Shore Road, 345 kV</p>"), res, words)[0]     # and never outside its span


def test_a_page_of_a_report_can_be_cited_but_a_count_of_pages_is_a_number(res):
    assert sitebuild.check_html(page("<p>The report, page 154</p>"), res) == []
    assert sitebuild.check_html(page("<p>It has 154 pages.</p>"), res)


@pytest.fixture(scope="module")
def whole_site(tmp_path_factory):
    """Every page, built the way the daily job builds them: from committed files alone."""
    from ppf import config, results
    out = tmp_path_factory.mktemp("site") / "out"
    sitebuild.build(results.load_all(), src=config.SITE_SRC, out=out, context=sitebuild.default_context(), log=lambda _: None)
    return {name: (out / name).read_text(encoding="utf-8") for name, _ in sitebuild.PAGES}


@pytest.fixture(scope="module")
def causes_pages(whole_site):
    return {name: whole_site[name] for name in ("causes.html", "longisland.html", "sppspike.html")}


def plain_text(html: str) -> str:
    """What a reader sees of a page, on one line."""
    import re
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.S)
    return " ".join(re.sub(r"<[^>]+>", "", html).split())


def test_every_link_to_a_place_on_a_page_finds_it(whole_site):
    import re
    lost = [(name, f"{target}#{place}") for name, html in whole_site.items()
            for target, place in re.findall(r'href="([\w.-]*)#([\w-]+)"', html)
            if f'id="{place}"' not in whole_site.get(target or name, "")]
    assert lost == []


def test_the_trading_page_links_to_the_box_with_the_hour_of_day_chart(whole_site):
    import re
    assert 'href="model.html#one"' in whole_site["trading.html"]
    box = re.search(r'<details class="more" id="one">.*?</details>', whole_site["model.html"], re.S).group()
    assert "Average gap by hour of day" in box


def test_a_page_says_there_are_two_cables_before_it_uses_the_short_name(whole_site):
    from ppf import config
    full, used = "one of the two cables from westchester to long island (dunwoodie to shore road", set()
    for name, text in {**{n: plain_text(h) for n, h in whole_site.items()}, "README.md": (config.ROOT / "README.md").read_text(encoding="utf-8")}.items():
        text = text.lower()
        assert "the cable from westchester" not in text and "the westchester cable" not in text and "the city's system" not in text, name
        if "the dunwoodie cable" in text:
            used.add(name)
            assert -1 < text.find(full) < text.find("the dunwoodie cable"), name
    assert {"causes.html", "longisland.html", "README.md"} <= used


@pytest.mark.parametrize("first,second", [("causes.nyiso.list.needs", "causes.nyiso.list.typical.market-wide"),
                                          ("causes.nyiso.monitor.agree", "causes.nyiso.monitor.typical_agree")])
def test_each_second_count_stands_next_to_the_first_and_never_alone(whole_site, first, second):
    from ppf import config
    texts = {**whole_site, "README.md": (config.ROOT / "docs" / "README.template.md").read_text(encoding="utf-8")}
    has = lambda key: {name for name, text in texts.items() if f'"{key}"' in text or f"'{key}'" in text}        # noqa: E731
    assert has(first) == has(second) >= {"index.html", "causes.html", "README.md"}


def test_an_events_card_gives_its_typical_zone_when_more_than_one_spiked(causes_pages):
    import re
    from ppf import results
    res, words = results.load_all(), sitebuild.causes_context()["causes"]
    place = {"nyiso": "zone", "caiso": "hub", "ercot": "location"}
    for market in causes_study.MARKETS:
        told = 0
        for e in words[market]["events"]:
            card = plain_text(re.search(rf'<details class="event" id="{market}-{e["id"]}">.*?</details>', causes_pages["causes.html"], re.S).group())
            several = market in causes_study.TYPICAL and res.value(f"causes.{market}.{e['id']}.locations") > 1
            assert (f"At the typical {place.get(market)} of the" in card) == several, e["id"]
            if several:
                told += 1
                says = "gives the same answer" if e["typical"] == e["kind"] else f"counts as {e['typical']}"
                assert says in card, e["id"]
        assert told == (res.value(f"causes.{market}.list.several") if market in causes_study.TYPICAL else 0)


def cards(html: str, market: str, text=plain_text):
    """Each event of a market's list with the text of its card."""
    import re
    for e in sitebuild.causes_context()["causes"][market]["events"]:
        yield e, text(re.search(rf'<details class="event" id="{market}-{e["id"]}">.*?</details>', html, re.S).group())


def test_every_big_event_has_a_card_and_an_unexplained_one_says_so(causes_pages):
    import re
    html = causes_pages["causes.html"]
    for market, words in ((m, sitebuild.causes_context()["causes"][m]) for m in causes_study.MARKETS):
        for e in words["events"]:
            card = re.search(rf'<details class="event" id="{market}-{e["id"]}">.*?</details>', html, re.S).group()
            by_second = e["verdict"] == "not explained" and bool((e["second"] or {}).get("settled"))
            by_iso = e["verdict"] == "not explained" and not by_second and bool((e.get("iso") or {}).get("limits"))
            assert ("Not explained by public data" in card) == (e["verdict"] == "not explained" and not by_iso and not by_second), e["id"]
            assert ("Not settled by this study" in card) == ("by California ISO's account" in card) == by_iso, e["id"]
            assert ("Not settled by the main method" in card) == (", by a second reading" in card) == by_second, e["id"]
            assert ("Every location paid more" in card) == (e["kind"] == "market-wide" and e["everywhere"]), e["id"]
            assert (">The shared part of the price</span>" in card) == (e["kind"] == "market-wide" and not e["everywhere"]), e["id"]
            assert ("is a likely trigger" in card) == e["likely"], e["id"]
            assert "not checked" not in card and "for seven days" not in card, e["id"]
            assert "What the market monitor said" in card and "How sure this is" in card


def test_a_texas_card_with_a_local_part_gives_the_limits_ercots_report_on_the_month_names(causes_pages):
    told = {True: 0, False: 0}
    for e, card in cards(causes_pages["causes.html"], "ercot"):
        assert ("What ERCOT's report on that month said" in card) == ("month" in e) == (e["kind"] != "market-wide"), e["id"]
        if "month" not in e:
            continue
        assert "; ".join(x["label"] for x in e["month"]["limits"]) + ". " in card and f"Its report, page {e['month']['page']}" in card, e["id"]
        assert ("The line with the most dollars here is a different one." in card) == (not e["month"]["same"] and bool(e["lines"])), e["id"]
        assert ("No line here carried enough to compare." in card) == (not e["lines"]), e["id"]
        told[e["month"]["same"]] += 1
    assert told == {True: 12, False: 10}
    for market in ("nyiso", "spp", "caiso"):
        assert not any("What ERCOT's report" in card for _, card in cards(causes_pages["causes.html"], market))


def test_limits_with_too_few_days_are_not_called_more_lines(causes_pages):
    """A limit is a line and the failure it's guarded against, so the same line can be weighed for one and too rare for another."""
    told = {True: 0, False: 0}
    for market in causes_study.MARKETS:
        for e, card in cards(causes_pages["causes.html"], market):
            assert ("too few days to weigh" in card) == bool(e["rare"]) and "more lines were at their limit" not in card, (market, e["id"])
            assert ("counts as a separate limit for each failure it's guarded against" in card) == bool(e.get("rare_again")), (market, e["id"])
            assert ("its row leaves out what it added here" in card) == bool(e.get("rare_again")), (market, e["id"])
            told[bool(e.get("rare_again"))] += bool(e["rare"])
    assert all(told.values())


def test_two_limits_that_cant_be_told_apart_are_said_to_share_a_figure(causes_pages, whole_site):
    told = 0
    for market in causes_study.MARKETS:
        for e, card in cards(causes_pages["causes.html"], market):
            pairs = [x for x in e["lines"] if x.get("pair")]
            assert ("the two limits in one row had their highest costs at the same times" in card) == bool(pairs), (market, e["id"])
            assert all(" and " in x["label"] for x in pairs)
            told += bool(pairs)
    assert told
    assert "Costs that correlate at 0.95 or more, in either direction, count as one" in plain_text(whole_site["methods.html"])


def test_a_card_says_when_the_other_lines_could_stand_in_for_the_named_one(causes_pages):
    from ppf import results
    res = results.load_all()
    for market in causes_study.MARKETS:
        told = 0
        for e, card in cards(causes_pages["causes.html"], market):
            assert ("left out, the fit still comes to" in card) == bool(e.get("stand_in")), (market, e["id"])
            told += bool(e.get("stand_in"))
        assert told == res.value(f"causes.{market}.list.stand_in") and told + res.value(f"causes.{market}.list.needed") == res.value(f"causes.{market}.list.named"), market


def test_the_farthest_miss_of_a_first_line_is_the_same_in_each_market():
    """Two pages give one figure for all three."""
    from ppf import results
    res = results.load_all()
    assert len({res.text(f"causes.{market}.list.second.first_past") for market in causes_study.SECOND}) == 1


def test_a_row_says_when_a_second_line_carried_a_third_of_the_charge_too(causes_pages):
    from ppf import results
    res = results.load_all()
    for market in causes_study.MARKETS:
        told = 0
        for e, card in cards(causes_pages["causes.html"], market):
            assert (", and a second line" in card) == bool(e.get("shared")), (market, e["id"])
            told += bool(e.get("shared"))
        assert told == res.value(f"causes.{market}.list.shared"), market


def test_a_texas_card_gives_what_ercot_added_in_dollars(causes_pages):
    import re
    from ppf import results
    res, told = results.load_all(), {"reserve": 0, "reliability": 0}
    for e in sitebuild.causes_context()["causes"]["ercot"]["events"]:
        card = plain_text(re.search(rf'<details class="event" id="ercot-{e["id"]}">.*?</details>', causes_pages["causes.html"], re.S).group())
        for name, says in (("reserve", "ERCOT's charge for scarce reserves in those hours"), ("reliability", "ERCOT's reliability adder in those hours")):
            key = f"causes.ercot.{e['id']}.{name}_charge"
            assert (says in card) == (key in res.entries), (e["id"], name)
            assert key not in res.entries or res.text(key) in card
            told[name] += key in res.entries
    assert told["reliability"] == 50 > told["reserve"]                  # the charge for reserves ended on December 5, 2025


def test_a_card_says_every_location_paid_more_only_when_the_least_affected_one_did(causes_pages):
    """The page once said it of all 27 events that are market-wide at New York's typical zone. One of them had a zone well below its usual price."""
    from ppf import results
    res, words = results.load_all(), sitebuild.causes_context()["causes"]
    for market in causes_study.MARKETS:
        for e in words[market]["events"]:
            assert e["everywhere"] == (res.value(f"causes.{market}.{e['id']}.least") > 0), (market, e["id"])
    assert not next(e for e in words["nyiso"]["events"] if res.text(f"causes.nyiso.{e['id']}.date") == "June 8, 2022")["everywhere"]


def test_a_card_says_so_when_the_count_by_the_least_affected_location_would_call_it_something_else(causes_pages):
    import re
    from ppf import results
    res, words = results.load_all(), sitebuild.causes_context()["causes"]
    for market in causes_study.MARKETS:
        kinds = {"local": 0, "both": 0, "market-wide": 0}
        for e in words[market]["events"]:
            card = plain_text(re.search(rf'<details class="event" id="{market}-{e["id"]}">.*?</details>', causes_pages["causes.html"], re.S).group())
            other = e["against_least"]
            assert other != e["kind"] and (f"of the rise was local, and that would count as {other}." in card) == ("Why the counts differ" in card) == bool(other), e["id"]
            kinds[other or e["kind"]] += 1
        assert kinds == {kind: res.value(f"causes.{market}.list.gap.{kind}") for kind in kinds}


def test_a_card_says_so_when_the_highest_hour_alone_was_of_another_kind(causes_pages):
    for market in causes_study.MARKETS:
        for e, card in cards(causes_pages["causes.html"], market):
            other = e["peak_kind"]
            assert other != e["kind"] and ("In the highest hour alone," in card) == bool(other), (market, e["id"])
            assert not other or (f"which would count as {other}." in card), (market, e["id"])


def test_a_table_of_lines_says_what_its_ranges_and_signs_mean(causes_pages):
    from ppf import results
    res, seen = results.load_all(), {"unsure": 0, "minus": 0, "empty": 0}
    for market in causes_study.MARKETS:
        for e, card in cards(causes_pages["causes.html"], market):
            lines, dated = e["lines"], e["kind"] != "market-wide"
            unsure, minus = (any(x.get(k) for x in lines) for k in ("unsure", "minus"))
            assert ("A range that reaches zero means the line may have added nothing." in card) == unsure, (market, e["id"])
            assert ("A minus sign means the limit on that line held the price here down." in card) == minus, (market, e["id"])
            assert (f"No line it could weigh added as much as {res.text('rules.causes.unsure')} of the charge." in card) == (dated and not lines), (market, e["id"])
            assert (f"each under {res.text('rules.causes.unsure')} of the charge" in card) == e["others"] and "small or uncertain" not in card, (market, e["id"])
            seen = {"unsure": seen["unsure"] + unsure, "minus": seen["minus"] + minus, "empty": seen["empty"] + (dated and not lines)}
    assert all(seen.values())


def test_a_named_line_comes_with_how_sure_the_fit_is_and_who_led_the_highest_hour(causes_pages):
    from ppf import results
    res, others = results.load_all(), 0
    for market in causes_study.MARKETS:
        for e, card in cards(causes_pages["causes.html"], market):
            named, k = e["verdict"] in ("firm", "leans on nearby days"), f"causes.{market}.{e['id']}."
            what = "pair" if named and e["lines"][0].get("pair") else "line"
            assert (f"and the named {what} had the most dollars in {res.text(k + 'lead')} of them." in card if named else "had the most dollars in" not in card), (market, e["id"])
            assert ("In the highest hour itself another line led." in card) == bool(e["peak_line"]), (market, e["id"])
            others += bool(e["peak_line"])
            if e["peak_line"]:
                assert res.text(k + "peak_first") in card and res.text(k + "peak_charge") in card
                assert ("has a range that reaches zero there" in card) == e["peak_line"]["unsure"], (market, e["id"])
            if "top_fail" in e:
                assert ("has a range that reaches zero. It had a cost on" in card) == (e["top_fail"] == "range"), (market, e["id"])
                assert ("carries less than a third of the charge" in card) == (e["top_fail"] in ("share", "none")), (market, e["id"])
    assert others


def test_the_second_reading_is_told_apart_from_the_planned_answer(causes_pages):
    from ppf import results
    res, told = results.load_all(), set()
    for market in causes_study.MARKETS:
        for e, card in cards(causes_pages["causes.html"], market):
            second, k = e["second"], f"causes.{market}.{e['id']}."
            assert ("second reading" in card) == (second is not None), (market, e["id"])
            if second is None:
                continue
            if not second["settled"]:
                said = "settles on no line either." if e["verdict"] == "not explained" else "couldn't settle on a line here."
            elif e["verdict"] == "not explained":
                said = f"It puts {res.text(k + 'second.dollars')} on that line, against a charge of {res.text(k + 'second.charge')}."
            else:
                assert second["same"], (market, e["id"])
                first = f"one of the two limits in the first row on top: {second['plain'] or second['label']}" if e["lines"][0].get("pair") else "the same line first"
                said = f"puts {first}, at {res.text(k + 'second.dollars')} against a charge of {res.text(k + 'second.charge')}."
            when = "set before Texas's results" if market == "ercot" else "added after the results"
            assert said in card and f"A second reading of the same files, {when}," in card, (market, e["id"])
            told.add((second["settled"], e["verdict"] == "not explained"))
    assert len(told) == 4                                    # every way of putting it is on the page somewhere


def test_a_card_whose_parts_dont_add_up_to_the_rise_says_so(causes_pages):
    from ppf import results
    res, n = results.load_all(), 0
    for market in causes_study.MARKETS:
        for e, card in cards(causes_pages["causes.html"], market):
            k = f"causes.{market}.{e['id']}."
            off = abs(res.value(k + "shared_above") + res.value(k + "congestion_above") - res.value(k + "size")) >= 0.01 * res.value(k + "size")
            assert ("each part is measured from its own usual level" in card) == off, (market, e["id"])
            n += off
    assert n == 31


def test_the_filter_on_the_list_has_an_option_for_every_kind_of_answer(causes_pages):
    import re
    html = causes_pages["causes.html"]
    options = set(re.findall(r'<option value="(\w+)">', re.search(r'<select id="f-sure">.*?</select>', html, re.S).group()))
    assert options == set(re.findall(r'data-sure="(\w*)"', html)) and "second" in options


def test_a_new_outage_is_called_likely_by_the_voltages_the_check_counts(causes_pages):
    """The check counts any circuit of 138 kV or more, and the page once said "at that voltage"."""
    from ppf import results
    res, listed = results.load_all(), 0
    for e, card in cards(causes_pages["causes.html"], "nyiso"):
        listed += bool(e["out"])
        assert (f"a circuit of {res.text('rules.causes.kv')} kV or more went out in" in card) == bool(e["out"]) and "at that voltage" not in card, e["id"]
    assert listed


def test_a_check_with_too_few_earlier_days_gives_its_value_and_no_verdict(causes_pages):
    import re
    from ppf import results
    res, words = results.load_all(), sitebuild.causes_context()["causes"]
    few = [(m, e["id"], c["check"]) for m in causes_study.MARKETS for e in words[m]["events"] for c in e["checks"] if c.get("few")]
    assert few
    for market, event, check in few:
        card = re.search(rf'<details class="event" id="{market}-{event}">.*?</details>', causes_pages["causes.html"], re.S).group()
        row = next(r for r in re.findall(r"<tr>.*?</tr>", card, re.S) if "Too few earlier days to compare" in r)
        assert res.text(f"causes.{market}.{event}.{check}.value") in plain_text(row) and "Yes" not in plain_text(row) and "No" not in plain_text(row)


@pytest.mark.parametrize("market", ["nyiso", "spp", "caiso", "ercot"])
def test_a_card_gives_the_dated_cause_or_a_passage_about_those_days_and_says_so_when_there_is_neither(causes_pages, market):
    from ppf import results
    value, kinds = lambda x: results.load_all().value(f"causes.{market}.context.{x}"), {"dated": 0, "events": 0, "unread": 0, "none": 0}
    listed = list(cards(causes_pages["causes.html"], market, str))
    for e, card in listed:
        said = "dated" if e["monitor"] else "events" if "context" in e else "unread" if e.get("unread") else "none"
        kinds[said] += 1
        area = said == "events" and e["kind"] == "market-wide" and e["context"][0]["about"] == "area"
        assert not ("context" in e and (e["monitor"] or e.get("unread"))) and ("also" not in e or e["monitor"]), e["id"]
        assert ("This is what they say about the days, month, season or year around them:" in card) == (said == "events" and not area), e["id"]
        assert ("This is what they say about lines in its area around then, though this study counts the spike as market-wide:" in card) == area, e["id"]
        assert ("was out when these were read" in card) == (said == "unread"), e["id"]
        assert ("This study found nothing in its reports on why prices rose in these hours." in card) == (said == "none"), e["id"]
        shown = [*e.get("context", []), *e.get("also", [])]
        assert all(x["link"] in card for x in [*e["monitor"], *shown]), e["id"]
        assert card.count("It names the line with the most dollars here.") == sum(x["same"] for x in shown), e["id"]
        assert "found nothing about these hours" not in card
    assert kinds == {k: value(k) for k in kinds} and sum(kinds.values()) == 50
    assert value("local") == sum("context" in e and e["kind"] != "market-wide" for e, _ in listed)


def test_the_lines_the_texas_monitor_names_in_passages_are_counted_on_the_cards(causes_pages):
    from ppf import results
    res, page = results.load_all(), plain_text(causes_pages["causes.html"])
    same = [e for e, card in cards(causes_pages["causes.html"], "ercot") if "It names the line with the most dollars here." in card]
    assert all(e["kind"] != "market-wide" for e in same) and any("also" in e for e in same)
    assert res.value("causes.ercot.context.same") == len(same)
    assert res.value("causes.ercot.context.named_same") == sum(e["verdict"] != "not explained" for e in same)
    assert f"For {res.text('causes.ercot.context.named_same')} of the {res.text('causes.ercot.list.named')} events with a named line, a passage about that month or that year names the same one" in page
    assert "the monitor's reports can't say whether" not in page


def test_no_page_defines_market_wide_as_every_location_paying_more(whole_site):
    from ppf import config
    texts = {**{n: plain_text(h) for n, h in whole_site.items()}, "README.md": (config.ROOT / "README.md").read_text(encoding="utf-8")}
    for name, text in texts.items():
        assert "meaning every location paid more" not in text and "every location paying more" not in text, name
        assert "every location pays" not in text and "both hubs pay" not in text, name          # the shared part moves with an average over the market


def test_the_event_the_method_was_built_on_links_to_its_replay_and_counts_in_no_score(causes_pages):
    html, words = causes_pages["causes.html"], sitebuild.causes_context()["causes"]
    worked = [e["id"] for m in causes_study.MARKETS for e in words[m]["events"] if e["worked"]]
    assert len(worked) == 3 and html.count("counts in no score") == len(worked)                # June 23, 24 and 25, 2025
    assert html.count('<a href="longisland.html">See this one minute by minute</a>') == 1
    assert "left out of every score" in causes_pages["longisland.html"] and "left out of every score" in causes_pages["sppspike.html"]


def test_no_page_about_causes_claims_proof_or_blame(causes_pages):
    for name, html in causes_pages.items():
        assert "proved" not in html and "proof" not in html, name
        assert "nothing here says" in html and "did anything wrong" in html, name


# The line under the table that says why the day's highest hour was what it was.

WIDE = {"kind": "market-wide", "shared_above": 912.0, "congestion_above": 18.0, "congestion": 18.4, "reserves": True, "named": False, "lines": [],
        "fails": [], "top_fail": None}
CABLE = {"kind": "local", "shared_above": -4.2, "congestion_above": 508.4, "congestion": 509.1, "reserves": False, "named": True, "r2": 0.81, "predicted": 512.0,
         "matched": 1.0, "matched_charge": 509.1, "fails": [], "top_fail": None,
         "lines": [{"line": "DUNWODIE 345 SHORE_RD 345 1 | 25091", "together": [], "dollars": 389.4, "low": 341.8, "high": 431.2}]}


def why_text(tmp_path, market: str, answer: dict | None, zone: str = "LONGIL", spike: bool = True) -> str:
    """The sentence the page prints for one market, through the whole path: registered, built and checked."""
    import re
    from ppf import causes_live, config
    markets = {market: FULL}
    res, context = _live_registry(markets), _live_context(markets, top_is_spike=spike)
    given = None if answer is None else {"day": "2026-12-20", "status": "explained", **answer}
    context["markets"][0]["why"] = causes_live.register(res, market, given, zone, spike)
    sitebuild.build(res, src=config.SITE_SRC, out=tmp_path / "out", pages=[("yesterday.html", "Yesterday")], context={"live": context}, log=lambda _: None)
    html = (tmp_path / "out" / "yesterday.html").read_text(encoding="utf-8")
    line = re.search(rf'<li id="why-{market}">(.*?)</li>', html, re.S).group(1)
    return " ".join(re.sub(r"<[^>]+>", "", line).split())


def test_the_plain_name_comes_first_and_the_operators_second(tmp_path):
    text = why_text(tmp_path, "nyiso", CABLE)
    assert "This was a local spike." in text
    assert "Congestion on Long Island was $508 above its usual level, and the part of the price every location shares was $4 below its usual level." in text
    assert "One of the two cables from Westchester to Long Island (Dunwoodie to Shore Road, 345 kV) accounted for $389 of the $509 congestion charge, with a range of $342 to $431." in text


def test_the_second_line_of_a_sentence_uses_the_cables_short_name_once_it_was_introduced(tmp_path):
    landing = {"line": "LAKSUCSS 138 SHORE_RD 138 1 | 25145", "together": [], "dollars": 65.0, "low": 20.0, "high": 90.0}
    text = why_text(tmp_path, "nyiso", {**CABLE, "lines": [*CABLE["lines"][:1], landing]})
    assert "A line inland from where the Dunwoodie cable lands (Lake Success to Shore Road, 138 kV) accounted for $65." in text


def test_a_line_estimated_above_the_whole_charge_is_said_to_account_for_all_of_it(tmp_path):
    text = why_text(tmp_path, "nyiso", {**CABLE, "congestion": 350.0, "matched_charge": 350.0})
    assert "accounted for all of the $350 congestion charge. The estimate is $389, with a range of $342 to $431." in text


def test_a_market_wide_spike_talks_of_a_shortage_only_when_reserve_prices_were_high(tmp_path):
    short = why_text(tmp_path, "spp", WIDE, "North Hub")
    assert "This was a market-wide spike. The part of the price every location shares was $912 above its usual level" in short and "short of spare power" in short
    calm = why_text(tmp_path, "spp", {**WIDE, "reserves": False}, "North Hub")
    assert "short of spare power" not in calm and "Reserve prices were not unusually high" in calm
    unknown = why_text(tmp_path, "spp", {**WIDE, "reserves": None}, "North Hub")
    assert "short of spare power" not in unknown and "reserve price" in unknown.lower()


@pytest.mark.parametrize("low, said", [(True, "Operating reserves, the spare power held ready, were unusually low for the demand in the same hour."),
                                       (False, "Operating reserves were not unusually low."), (None, "There were no reserve figures to check for that hour.")])
def test_california_is_told_by_the_reserves_it_held_and_never_called_short(tmp_path, low, said):
    text = why_text(tmp_path, "caiso", {**WIDE, "reserves": low}, "SP-15")
    assert said in text and "Reserve prices" not in text and "short of spare power" not in text
    assert "congestion at SP-15 was $18 above its usual level" in text


def test_a_limit_set_for_an_outage_is_named_as_one_on_the_daily_page(tmp_path):
    outage = {"line": "OMS_19695948_DEV_RDB_ALIS | Base Case", "together": [], "dollars": 389.4, "low": 341.8, "high": 431.2}
    text = why_text(tmp_path, "caiso", {**CABLE, "lines": [outage]}, "SP-15")
    assert "A limit set for an outage (OMS_19695948_DEV_RDB_ALIS) accounted for $389 of the $509 congestion charge" in text


@pytest.mark.parametrize("fails, top_fail, said", [
    (["close"], None, "the lines at their limit add up to $81 against a congestion charge of $509"),
    (["paired"], None, "usable line costs cover only 50% of that hour"),
    (["fit"], None, "R-squared 0.45"),
    (["top"], "share", "no single line carried a third of the charge"),
    (["top"], "range", "the range on the leading line reaches zero"),
    (["market"], None, "fits that see only the days before have explained too little of this market's congestion to name a line")])
def test_a_day_that_misses_the_bar_is_called_not_explained_and_says_why(tmp_path, fails, top_fail, said):
    text = why_text(tmp_path, "nyiso", {**CABLE, "named": False, "lines": [], "fails": fails, "top_fail": top_fail, "predicted": 81.0, "r2": 0.45,
                                        "matched": 0.5 if fails == ["paired"] else 1.0})
    assert "not explained by public data" in text and said in text
    assert "accounted for" not in text


def test_an_hour_spps_line_file_has_a_gap_in_is_said_to_have_one(tmp_path):
    """SPP's hours are used whole or not at all, so one missing interval of twelve would read as costs for 0% of the hour."""
    text = why_text(tmp_path, "spp", {**CABLE, "named": False, "lines": [], "fails": ["close", "top", "paired"], "top_fail": "range", "matched": 0.0}, "South Hub")
    assert "not explained by public data: SPP's file of line costs leaves out part of that hour." in text and "0%" not in text


def test_quiet_days_missing_files_and_markets_not_covered_each_get_their_own_line(tmp_path):
    assert "There was no price spike on December 20, 2026." in why_text(tmp_path, "nyiso", None, spike=False)
    assert "could not be read" in why_text(tmp_path, "nyiso", None)
    assert "could not be read" in why_text(tmp_path, "ercot", None, "HB_NORTH")
    assert "There was no price spike" in why_text(tmp_path, "ercot", None, "HB_NORTH", spike=False)


def test_a_texas_spike_names_its_line_by_the_rule_the_other_markets_have(tmp_path):
    line = {"line": "50__A JEWET 345 BBSES 345", "together": [], "dollars": 610.0, "low": 540.0, "high": 700.0}
    local = {**CABLE, "congestion_above": 900.0, "congestion": 902.0, "matched_charge": 902.0, "lines": [line]}
    text = why_text(tmp_path, "ercot", local, "LZ_WEST")
    assert "This was a local spike. Congestion in the West zone was $900 above its usual level" in text
    assert "A line between Dallas and Houston (Jewett to Big Brown, 345 kV) accounted for $610 of the $902 congestion charge, with a range of $540 to $700." in text
    missed = why_text(tmp_path, "ercot", {**local, "named": False, "lines": [], "fails": ["top"], "top_fail": "share"}, "LZ_WEST")
    assert "not explained by public data: no single line carried a third of the charge" in missed


def test_a_high_reserve_price_in_texas_is_given_in_dollars_and_not_read_as_a_shortage(tmp_path):
    """High for the month can be a few cents there."""
    text = why_text(tmp_path, "ercot", {**WIDE, "reserve": 0.544}, "HB_NORTH")
    assert "Reserve prices were unusually high for the month in the same hour, at $0.54." in text and "short of spare power" not in text
    calm = why_text(tmp_path, "ercot", {**WIDE, "reserve": 0.2, "reserves": False}, "HB_NORTH")
    assert "Reserve prices were not unusually high." in calm


def test_a_store_written_before_explanations_existed_still_builds(tmp_path):
    from ppf import config
    sitebuild.build(_live_registry({"spp": FULL}), src=config.SITE_SRC, out=tmp_path / "out", pages=[("yesterday.html", "Yesterday")],
                    context={"live": _live_context({"spp": FULL})}, log=lambda _: None)
    assert 'id="why-spp"' not in (tmp_path / "out" / "yesterday.html").read_text(encoding="utf-8")
