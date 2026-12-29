"""Build the static site and refuse any number that is not in the results registry.

Rules enforced on every built page:
  - a number in prose must sit in a span produced by r('key'), and the span's text must equal the
    registered text for that key;
  - a name or a note that may hold digits, such as a line's name, must sit in a span produced by
    t(text), and the text must be one that ppf.causes_report wrote to site/data/causes;
  - any other number in visible text must be structural (a year, "5-minute", a clock time) or sit
    inside an element with class "example", or "written" for a note, which ppf.notes checks itself;
  - no em dashes, and no claim that anything beats the market.
Charts are drawn in the browser from JSON written by ppf.sitedata, which reads the same tables.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from html.parser import HTMLParser
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from markupsafe import Markup, escape

from . import config, facts, monitors
from . import notes as written
from .results import Results, load_all

# The menu: a page, or a group of pages under one name.
NAV = [
    ("index.html", "Home"),
    ("yesterday.html", "Yesterday"),
    ("Findings", [("causes.html", "Why prices spiked"), ("markets.html", "Seven markets"), ("nyiso.html", "New York study")]),
    ("Case studies", [("longisland.html", "Long Island, June 2025"), ("sppspike.html", "SPP, December 2026"),
                      ("uri.html", "Winter Storm Uri"), ("elliott.html", "Winter Storm Elliott")]),
    ("Model", [("model.html", "Forecast model"), ("trading.html", "Trading test")]),
    ("explorer.html", "Explorer"),
    ("About", [("primer.html", "Primer"), ("methods.html", "Methods")]),
]
PAGES = [page for entry in NAV for page in ([entry] if isinstance(entry[1], str) else entry[1])]
NOTES = ("notes.html", "Notes")         # in the menu after "Yesterday", and only once a note exists
SITE = {
    "name": "Power Price Forensics",
    "author": "Alex Allen",
    "repo": "https://github.com/alexanderallen7/power-price-forensics",
    "url": "https://alexanderallen7.github.io/power-price-forensics/",
    "preview_alt": "The highest 5-minute electricity price in any New York zone on each day from 2021 to 2025, with its tallest spikes labeled.",
}

# Numbers that describe the structure of the data or the document, not a result.
ALLOWED = [
    r"\b\d{4}-\d{2}-\d{2}\b",                      # ISO dates
    r"\b20[12]\d\b",                               # years
    r"\b\d{1,2}(?::\d{2})? ?(?:a\.m\.|p\.m\.)",     # clock times
    r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December) \d{1,2}\b",  # dates
    r"\bper 1,000 hours\b", r"\bevery 1,000 hours\b",   # the unit of a spike rate
    r"\b5-minute\b", r"\b15-minute\b",
    r"\b(?:23|24|25)[- ]hours?\b",
    r"\bPhases? \d\b", r"\bQ\d{1,2}\b", r"\b[SHR]\d\b",
    r"\b95% interval", r"\b95% confidence",
    r"\bP-\d+[A-Z]?\b", r"\bEIA-930\b", r"\bERA5\b", r"\bCC BY 4\.0\b", r"\b[dD]3\b", r"\bOrder 831\b",
    r"\b3\.11\b",                                  # Python version in rerun instructions
    r"\b\d{1,2}:\d{2} UTC\b",                      # the time of day the daily job runs
    r"\b5% to 95% range\b",                        # the name of the model's range
    r"\b[SNZ]P-\d{2}\b",                           # CAISO's three trading hubs
    r"\bpage \d+\b",                              # a page of a report
]
NUMBER = re.compile(r"-?\$?\d[\d,]*(?:\.\d+)?%?")
BANNED = [("\u2014", "em dash"), ("\u2013", "en dash"), ("beats the market", "claim"), ("beat the market", "claim"),
          ("beats vegas", "claim")]


class SiteError(Exception):
    pass


def number_span(res: Results, key: str) -> Markup:
    text = str(res.text(key))
    cls = "n" if len(text) <= 24 else "n long"          # short figures never break across lines
    return Markup(f'<span class="{cls}" data-k="{escape(key)}">{escape(text)}</span>')


def count_span(res: Results, key: str, total_key: str) -> Markup:
    """A count out of a total, as a reader would say it: "all 7", "4 of the 7" or "none of the 7"."""
    count, total = res.value(key), res.value(total_key)
    if count == total:
        return Markup("all ") + number_span(res, key)
    if count == 0:
        return Markup("none of the ") + number_span(res, total_key)
    return number_span(res, key) + Markup(" of the ") + number_span(res, total_key)


def note_span(res: Results, key: str) -> Markup:
    return Markup(f'<span class="n long" data-note="{escape(key)}">{escape(res._get(key)["note"])}</span>')


def term_span(text: str) -> Markup:
    return Markup(f'<span class="term">{escape(text)}</span>')


def words_in(content) -> set[str]:
    """Every piece of text in a file of words, in lower case: a page may start a sentence with one."""
    if isinstance(content, str):
        return {content.lower()}
    inside = content.values() if isinstance(content, dict) else content if isinstance(content, list) else ()
    return set().union(*(words_in(x) for x in inside))


def capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _strip_allowed(text: str) -> str:
    for pattern in ALLOWED:
        text = re.sub(pattern, " ", text)
    return text


class _Walker(HTMLParser):
    """Collects visible text outside number spans, and each number span with its key."""

    VOID = {"br", "img", "hr", "meta", "link", "input", "source", "col", "wbr", "area", "base", "embed", "track"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, str]] = []      # (tag, mode)
        self.loose: list[str] = []
        self.spans: list[dict] = []
        self.terms: list[str] = []

    def _mode(self) -> str:
        for _, mode in reversed(self.stack):
            if mode != "text":
                return mode
        return "text"

    def handle_starttag(self, tag, attrs):
        if tag in self.VOID:
            return
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        mode = "text"
        if tag in ("script", "style", "svg", "template"):
            mode = "skip"
        elif "example" in classes or "written" in classes:
            mode = "skip"
        elif tag == "span" and "n" in classes:
            mode = "span"
            self.spans.append({"key": a.get("data-k"), "note": a.get("data-note"), "text": ""})
        elif tag == "span" and "term" in classes:
            mode = "term"
            self.terms.append("")
        self.stack.append((tag, mode))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        mode = self._mode()
        if mode == "text":
            self.loose.append(data)
        elif mode == "span":
            self.spans[-1]["text"] += data
        elif mode == "term":
            self.terms[-1] += data


def check_html(html: str, res: Results, words: set[str] = frozenset()) -> list[str]:
    walker = _Walker()
    walker.feed(html)
    problems = [f"text {term[:60]!r} is not in site/data/causes" for term in walker.terms if term.lower() not in words]
    for span in walker.spans:
        key = span["key"] or span["note"]
        if key not in res.entries:
            problems.append(f"span cites {key!r}, which is not in RESULTS")
            continue
        expected = res.entries[key]["note"] if span["note"] else res.entries[key]["text"]
        if span["text"] != expected:
            problems.append(f"span for {key} shows {span['text']!r}, RESULTS has {expected!r}")
    for chunk in walker.loose:
        for token in NUMBER.findall(_strip_allowed(chunk)):
            problems.append(f"number {token!r} is not from RESULTS (in: {chunk.strip()[:70]!r})")
    return problems


def check_text(text: str, res: Results) -> list[str]:
    """For Markdown such as the README: every number must match a registered text or be structural."""
    known = set()
    for entry in res.entries.values():
        known.update(NUMBER.findall(str(entry["text"])))
    problems = []
    fenced = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if fenced or line.startswith("    ") or line.lstrip().startswith(("![", "|---")):
            continue
        for token in NUMBER.findall(_strip_allowed(re.sub(r"`[^`]*`|\]\([^)]*\)", " ", line))):
            token = token.rstrip(",")  # a comma after the last digit is punctuation
            if token not in known and token.strip("$%") not in known:
                problems.append(f"number {token!r} is not from RESULTS (in: {line.strip()[:70]!r})")
    return problems


def style_problems(text: str) -> list[str]:
    low = text.lower()
    return [f"{name}: {needle!r}" for needle, name in BANNED if needle in low]


def ordered_keys(res: Results, prefix: str, first: list[str]) -> list[str]:
    """Registry keys under a prefix: the named ones first, in that order, then any others by name."""
    found = [k for k in res.entries if k.startswith(prefix)]
    rank = {name: i for i, name in enumerate(first)}
    return sorted(found, key=lambda k: (rank.get(k[len(prefix):], len(first)), k))


def causes_context(src: Path | None = None) -> dict:
    """The words that go with the numbers on causes, by file."""
    folder = Path(src or config.SITE_SRC) / "data" / "causes"
    found = {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in sorted(folder.glob("*.json"))}
    return {"causes": found}


# New York's rules for its markets. Section 2.18 names the reference point of its prices and 17.1.4 sets what a line over its limit costs.
NY_TARIFF = "https://nyisoviewer.etariff.biz/ViewerDocLibrary/MasterTariffs/9FullTariffNYISOMST.pdf"
# California's. The tariff's section 27.4.3.2.2 sets what a line let over its limit costs, and the ISO's training on Order 831 says when that doubles.
CA_TARIFF = "https://www.caiso.com/documents/section-27-california-iso-markets-and-processes-as-of-may-1-2026.pdf#page=15"
CA_HIGHER_CAP = "https://www.caiso.com/documents/presentation-ferc-order-831-import-bidding-market-parameters-training-apr-28-2021.pdf#page=34"


def report_page(report: str, page: int) -> str:
    """The address of a page of a monitor's report, from the project's own list of them."""
    listed = monitors.reports().set_index("report")
    if report not in listed.index or not 1 <= page <= int(listed.loc[report, "pages"]):
        raise SiteError(f"no page {page} of a report called {report!r}")
    return f"{listed.loc[report, 'link']}#page={page}"


def environment(res: Results, src: Path) -> Environment:
    env = Environment(loader=FileSystemLoader(str(src / "templates")), undefined=StrictUndefined,
                      autoescape=True, trim_blocks=True, lstrip_blocks=True, keep_trailing_newline=True)
    env.globals.update(r=lambda key: number_span(res, key), note=lambda key: note_span(res, key),
                       of=lambda key, total: count_span(res, key, total),
                       has=lambda key: key in res.entries, site=SITE, sources=facts.SOURCES, terms_read=facts.TERMS_READ,
                       terms_read_again=facts.TERMS_READ_AGAIN,
                       keys=lambda prefix: [k for k in res.entries if k.startswith(prefix)],
                       ordered=lambda prefix, first: ordered_keys(res, prefix, first),
                       r_value=res.value, t=term_span, report_page=report_page, tariff=NY_TARIFF, ca_tariff=CA_TARIFF,
                       ca_higher_cap=CA_HIGHER_CAP)
    env.filters["cap"] = lambda text: Markup(capital(text)) if isinstance(text, Markup) else capital(text)
    return env


def render_markdown(path: Path) -> Markup:
    import markdown
    return Markup(markdown.markdown(path.read_text(encoding="utf-8"), extensions=["tables", "md_in_html", "sane_lists"]))


def split_title(html: Markup) -> tuple[str, Markup]:
    """A rendered document's first heading as plain text, and the document without it."""
    found = re.match(r"\s*<h1>(.*?)</h1>\s*", str(html), flags=re.S)
    if not found:
        raise SiteError("the document has no title")
    return re.sub(r"<[^>]+>", "", found.group(1)), Markup(str(html)[found.end():])


def tree_version(*folders: Path) -> str:
    """Short hash of every file under the folders. Asset links carry it so browsers drop stale copies."""
    h = hashlib.sha256()
    for folder in folders:
        for f in sorted(p for p in Path(folder).rglob("*") if p.is_file()):
            h.update(f.relative_to(folder).as_posix().encode())
            h.update(f.read_bytes())
    return h.hexdigest()[:10]


def tidy(html: str) -> str:
    """A sentence that ends in "a.m." or "p.m." takes no second period."""
    return re.sub(r"(?<=[ap]\.m\.</span>)\.(?=\s|<)", "", html)


def live_context(src: Path | None = None) -> dict:
    """What the daily job last wrote for the "Yesterday" page: which markets updated and for which day."""
    path = Path(src or config.SITE_SRC) / "data" / "live" / "yesterday.json"
    if not path.exists():
        return {"updated_utc": None, "markets": [], "not_updated": []}
    return json.loads(path.read_text(encoding="utf-8"))


def menu(notes: list[dict]) -> list:
    """The menu, with the page of notes in it once there is a note."""
    return [*NAV[:2], NOTES, *NAV[2:]] if notes else NAV


def default_context() -> dict:
    title, body = split_title(render_markdown(config.ROOT / "docs" / "primer.md"))
    return {"primer": body, "primer_title": title, "live": live_context(), "notes": written.read(), **causes_context()}


def build(res: Results | None = None, src: Path | None = None, out: Path | None = None,
          pages: list[tuple[str, str]] | None = None, context: dict | None = None, log=print) -> list[str]:
    res = res or load_all()
    src, out = Path(src or config.SITE_SRC), Path(out or config.SITE_OUT)
    if pages is None and context is None:
        context = default_context()
    notes = (context or {}).get("notes") or []
    pages = (pages or PAGES) + [NOTES] * bool(notes)
    env = environment(res, src)
    version = tree_version(src / "assets", src / "data")
    words = words_in((context or {}).get("causes", {})) | words_in([m.get("why") for m in ((context or {}).get("live") or {}).get("markets", [])])
    rendered, problems = {}, []
    for name, title in pages:
        html = tidy(env.get_template(name).render(title=title, page=name, pages=pages, nav=menu(notes), v=version, **(context or {})))
        rendered[name] = html
        for p in check_html(html, res, words) + style_problems(html):
            problems.append(f"{name}: {p}")
    if problems:
        raise SiteError("site build refused:\n  " + "\n  ".join(problems))
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for folder in ("assets", "data"):
        if (src / folder).exists():
            shutil.copytree(src / folder, out / folder)
    for name, html in rendered.items():
        (out / name).write_text(html, encoding="utf-8", newline="\n")
    (out / ".nojekyll").write_text("", encoding="utf-8", newline="\n")
    log(f"site: {len(rendered)} pages written to {out}")
    return list(rendered)
