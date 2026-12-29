"""The weekly notes: a Markdown file dropped in notes/ is all it takes, and no file means no page."""
import pytest

from ppf import config, notes, sitebuild
from ppf.results import Results

NOTE = """# A quiet week with one bad evening

New York's highest hour was **$412** on Tuesday, and the lines could account for 80% of it.

## What I couldn't explain

SPP's hour on Friday.
"""


@pytest.fixture
def res(tmp_path):
    r = Results(tmp_path / "results.json")
    r.add("a.price", 412.07, "$412", source="s")
    r.add("a.share", 0.8, "80%", source="s")
    return r


def folder(tmp_path, **files):
    where = tmp_path / "notes"
    where.mkdir(exist_ok=True)
    for name, text in files.items():
        (where / name.replace("__", "/")).parent.mkdir(exist_ok=True)
        (where / name.replace("__", "/")).write_text(text, encoding="utf-8")
    return where


def built(res, tmp_path, where, said=None):
    found = notes.read(where, res, (said if said is not None else []).append)
    sitebuild.build(res, src=config.SITE_SRC, out=tmp_path / "out", pages=[("primer.html", "Primer")],
                    context={"primer": "", "primer_title": "Primer", "notes": found}, log=lambda _: None)
    return tmp_path / "out"


def test_with_no_note_there_is_no_page_and_nothing_in_the_menu(res, tmp_path):
    out = built(res, tmp_path, folder(tmp_path, **{"README.md": "How to add a note."}))
    assert not (out / "notes.html").exists()
    assert "notes.html" not in (out / "primer.html").read_text(encoding="utf-8")
    assert notes.read(tmp_path / "nowhere", res) == []


def test_dropping_in_one_file_makes_the_page_and_its_place_in_the_menu(res, tmp_path):
    out = built(res, tmp_path, folder(tmp_path, **{"2027-01-04.md": NOTE}))
    html = (out / "notes.html").read_text(encoding="utf-8")
    assert "A quiet week with one bad evening" in html and "January 4, 2027" in html and 'id="2027-01-04"' in html
    assert "<strong>$412</strong>" in html and "<h3>What I couldn" in html and html.count("<h1>") == 1
    assert '<a href="notes.html">Notes</a>' in (out / "primer.html").read_text(encoding="utf-8")


def test_the_newest_note_comes_first(res, tmp_path):
    where = folder(tmp_path, **{"2027-01-04.md": "# One\n\nText.", "2027-01-18.md": "# Three\n\nText.", "2027-01-11.md": "# Two\n\nText."})
    assert [n["title"] for n in notes.read(where, res)] == ["Three", "Two", "One"]


def test_a_note_with_a_number_from_nowhere_is_left_off_and_named_and_the_rest_is_built(res, tmp_path):
    said = []
    where = folder(tmp_path, **{"2027-01-04.md": NOTE, "2027-01-11.md": "# Wrong\n\nIt reached $999."})
    out = built(res, tmp_path, where, said)
    html = (out / "notes.html").read_text(encoding="utf-8")
    assert "A quiet week" in html and "$999" not in html
    assert len(said) == 1 and "2027-01-11.md" in said[0] and "$999" in said[0]


def test_a_number_from_a_fact_sheet_is_fine(res, tmp_path):
    where = folder(tmp_path, **{"2027-01-11.md": "# Right\n\nIt reached $999 for 3 hours.", "facts__2027-01-04.md": "SPP's peak was $999. It lasted 3 hours."})
    assert [n["title"] for n in notes.read(where, res)] == ["Right"]


@pytest.mark.parametrize("name, text, why", [
    ("first-note.md", NOTE, "name it by its date"), ("2027-01-04.md", "No title here.", "has no title"),
    ("2027-01-04.md", "# Title\n\nPrices jumped \u2014 again.", "em dash"), ("2027-02-30.md", NOTE, "name it by its date")])
def test_each_slip_is_named_in_plain_words(res, tmp_path, name, text, why):
    said = []
    assert notes.read(folder(tmp_path, **{name: text}), res, said.append) == []
    assert len(said) == 1 and name in said[0] and why in said[0]


def test_every_note_in_the_repository_can_be_shown():
    said = []
    notes.read(config.NOTES, sitebuild.load_all(), said.append)
    assert said == []
