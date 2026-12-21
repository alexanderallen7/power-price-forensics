"""Build the static site and refuse any number that is not in the results registry.

Rules enforced on every built page:
  - a number in prose must sit in a span produced by r('key'), and the span's text must equal the
    registered text for that key;
  - any other number in visible text must be structural (a year, "5-minute", a clock time) or sit
    inside an element with class "example";
  - no em dashes, and no claim that anything beats the market.
Charts are drawn in the browser from JSON written by ppf.sitedata, which reads the same tables.
"""
from __future__ import annotations

import hashlib
import re
import shutil
from html.parser import HTMLParser
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from markupsafe import Markup, escape

from . import config
from .results import Results

PAGES = [
    ("index.html", "Home"),
    ("markets.html", "Seven markets"),
    ("uri.html", "Winter Storm Uri"),
    ("elliott.html", "Winter Storm Elliott"),
    ("explorer.html", "Spike explorer"),
    ("nyiso.html", "New York study"),
    ("model.html", "Forecast model"),
    ("trading.html", "Trading test"),
    ("primer.html", "Primer"),
    ("methods.html", "Methods"),
]
SITE = {
    "name": "Power Price Forensics",
    "author": "Alex Allen",
    "repo": "https://github.com/alexanderallen7/power-price-forensics",
    "url": "https://alexanderallen7.github.io/power-price-forensics/",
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
    r"\bP-\d+[A-Z]?\b", r"\bEIA-930\b", r"\bERA5\b", r"\bCC BY 4\.0\b", r"\bd3\b", r"\bOrder 831\b",
    r"\b3\.11\b",                                  # Python version in rerun instructions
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
        elif "example" in classes:
            mode = "skip"
        elif tag == "span" and "n" in classes:
            mode = "span"
            self.spans.append({"key": a.get("data-k"), "note": a.get("data-note"), "text": ""})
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


def check_html(html: str, res: Results) -> list[str]:
    walker = _Walker()
    walker.feed(html)
    problems = []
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


def environment(res: Results, src: Path) -> Environment:
    env = Environment(loader=FileSystemLoader(str(src / "templates")), undefined=StrictUndefined,
                      autoescape=True, trim_blocks=True, lstrip_blocks=True, keep_trailing_newline=True)
    env.globals.update(r=lambda key: number_span(res, key), note=lambda key: note_span(res, key),
                       of=lambda key, total: count_span(res, key, total),
                       has=lambda key: key in res.entries, site=SITE,
                       keys=lambda prefix: [k for k in res.entries if k.startswith(prefix)],
                       ordered=lambda prefix, first: ordered_keys(res, prefix, first))
    return env


def render_markdown(path: Path) -> Markup:
    import markdown
    return Markup(markdown.markdown(path.read_text(encoding="utf-8"), extensions=["tables", "md_in_html", "sane_lists"]))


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


def default_context() -> dict:
    return {"primer": render_markdown(config.ROOT / "docs" / "primer.md")}


def build(res: Results | None = None, src: Path | None = None, out: Path | None = None,
          pages: list[tuple[str, str]] | None = None, context: dict | None = None, log=print) -> list[str]:
    res = res or Results.load()
    src, out = Path(src or config.SITE_SRC), Path(out or config.SITE_OUT)
    if pages is None and context is None:
        context = default_context()
    pages = pages or PAGES
    env = environment(res, src)
    version = tree_version(src / "assets", src / "data")
    rendered, problems = {}, []
    for name, title in pages:
        html = tidy(env.get_template(name).render(title=title, page=name, pages=pages, v=version, **(context or {})))
        rendered[name] = html
        for p in check_html(html, res) + style_problems(html):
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
