"""README.md, rendered from docs/README.template.md so every number in it comes from the results registry."""
from __future__ import annotations

import re
from pathlib import Path

from jinja2 import Environment, StrictUndefined

from . import config, sitebuild
from .results import Results

TEMPLATE = config.ROOT / "docs" / "README.template.md"
LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)\)")


def render(res: Results, template: Path | None = None) -> str:
    """The README text. `r('key')` in the template becomes the registered text for that key."""
    source = Path(template or TEMPLATE).read_text(encoding="utf-8")
    env = Environment(undefined=StrictUndefined, autoescape=False, keep_trailing_newline=True)
    env.globals.update(r=lambda key: str(res.text(key)), site=sitebuild.SITE)
    text = env.from_string(source).render()
    return re.sub(r"(?<=[ap]\.m\.)\.(?=\s|$)", "", text)      # a sentence ending in "a.m." takes no second period


def problems(text: str, res: Results, root: Path) -> list[str]:
    """Numbers that are not registered, banned wording, and links to files that do not exist."""
    found = sitebuild.check_text(text, res) + sitebuild.style_problems(text)
    for target in LINK.findall(text):
        if target.startswith(("http://", "https://", "#", "mailto:")):
            continue
        if not (Path(root) / target.split("#")[0]).exists():
            found.append(f"link to a file that is not there: {target}")
    return found


def build(res: Results | None = None, template: Path | None = None, out: Path | None = None,
          root: Path | None = None, log=print) -> Path:
    """Write README.md, or raise SiteError and write nothing if any check fails."""
    res = res or Results.load()
    root = Path(root or config.ROOT)
    out = Path(out or config.ROOT / "README.md")
    try:
        text = render(res, template)
    except KeyError as err:
        raise sitebuild.SiteError(f"README uses a key that is not in the registry: {err}") from err
    found = problems(text, res, root)
    if found:
        raise sitebuild.SiteError("README not written:\n  " + "\n  ".join(found))
    out.write_text(text, encoding="utf-8", newline="\n")
    log(f"readme: {out.name} written, {len(text.splitlines())} lines")
    return out
