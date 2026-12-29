"""Notes written by hand, one Markdown file each in notes/.

A note is named by its date, such as notes/2027-01-04.md, and starts with a line like "# Title". The page
that shows them is built only once there is one. A number in a note has to be in RESULTS or in a fact sheet
that `python -m ppf brief` wrote to notes/facts. A note that fails this is left off the page and named in
the log, so a slip in a note never stops the daily update. A test fails on it too.
"""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd
from markupsafe import Markup

from . import config
from .results import Results


def _problems(text: str, res: Results, facts: str) -> list[str]:
    from . import sitebuild
    known = set(sitebuild.NUMBER.findall(facts))
    loose = [p for p in sitebuild.check_text(text, res) if p.split("'")[1] not in known]
    dashes = [name for needle, name in sitebuild.BANNED if needle in text.lower() and name != "en dash"]
    return [p.replace("is not from RESULTS", "is not in RESULTS or a fact sheet") for p in loose] + dashes


def _day(name: str) -> pd.Timestamp | None:
    try:
        return pd.to_datetime(name, format="%Y-%m-%d")
    except ValueError:
        return None


def read(folder: Path | None = None, res: Results | None = None, log=print) -> list[dict]:
    """The notes that can be shown, the newest first."""
    from . import sitebuild
    folder = Path(folder or config.NOTES)
    res = res or sitebuild.load_all()
    facts = "\n".join(f.read_text(encoding="utf-8") for f in sorted((folder / "facts").glob("*.md")))
    out = []
    for path in sorted(folder.glob("*.md"), reverse=True):
        if path.stem.lower() == "readme":
            continue
        day, text = _day(path.stem), path.read_text(encoding="utf-8")
        wrong = _problems(text, res, facts)
        try:
            title, body = sitebuild.split_title(sitebuild.render_markdown(path))
        except sitebuild.SiteError:
            wrong.append('it has no title: start it with a line like "# Title"')
        if day is None:
            wrong.insert(0, "name it by its date, such as 2027-01-04.md")
        if wrong:
            log(f"  notes/{path.name} is not on the site: {'; '.join(wrong)}")
            continue
        body = re.sub(r"(</?h)([2-5])>", lambda m: f"{m[1]}{int(m[2]) + 1}>", str(body))        # the note's title is a second-level heading here
        out.append({"id": path.stem, "date": f"{day:%B} {day.day}, {day.year}", "title": title, "body": Markup(body)})
    return out
