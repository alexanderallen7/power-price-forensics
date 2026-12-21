"""Command line entry point: `python -m ppf <command>`."""
from __future__ import annotations

import argparse
import time

from . import config


def cmd_ingest(args) -> None:
    from .ingest import eia, ercot, http, nyiso, sync, weather
    cache = http.Cache(config.RAW)
    first, last = config.WARMUP_START.year, config.END.year
    nyiso.ingest(cache, config.WARMUP_START, config.END)
    weather.ingest_nyiso(cache, first, last, first_month=config.WARMUP_START.month)
    print("eia:")
    sync.run(cache, eia.sources(first, last), pause=0.3)
    print("ercot:")
    sync.run(cache, ercot.sources(first, last, warmup_year=first), pause=1.0)


def cmd_panel(args) -> None:
    from . import nyiso_study
    from .results import Results
    res = Results.load()
    nyiso_study.build(res)
    res.save()


def cmd_nyiso(args) -> None:
    from . import nyiso_study
    from .results import Results
    res = Results.load()
    nyiso_study.analyze(res)
    res.save()


def cmd_results(args) -> None:
    from .results import Results
    res = Results.load()
    path = res.write_markdown()
    print(f"{len(res.entries)} numbers written to {path.name}")


def cmd_sitedata(args) -> None:
    from . import sitedata
    sitedata.build()


def cmd_site(args) -> None:
    from . import sitebuild
    sitebuild.build()


def cmd_figures(args) -> None:
    from . import figures
    figures.build()


def cmd_readme(args) -> None:
    from . import readme
    readme.build()


def cmd_serve(args) -> None:
    import functools
    import http.server
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(config.SITE_OUT))
    print("serving _site at http://127.0.0.1:8377 (Ctrl+C to stop)")
    http.server.ThreadingHTTPServer(("127.0.0.1", 8377), handler).serve_forever()


COMMANDS = {
    "ingest": (cmd_ingest, "download and parse source data (cached)"),
    "panel": (cmd_panel, "build the NYISO analysis tables and the data quality log"),
    "nyiso": (cmd_nyiso, "run the NYISO study (Q1 to Q4) and register its numbers"),
    "results": (cmd_results, "write RESULTS.md from the registry"),
    "sitedata": (cmd_sitedata, "write the pre-aggregated JSON the site draws from"),
    "figures": (cmd_figures, "draw the static figures in docs/figures/ from the site data"),
    "site": (cmd_site, "build the static site into _site/ and check every number against RESULTS"),
    "readme": (cmd_readme, "write README.md from its template and check every number against RESULTS"),
    "serve": (cmd_serve, "serve _site/ locally for a look"),
}

# Commands that run other commands, in order. A phase is added to "all" when it is built.
SEQUENCES = {
    "phase1": (["panel", "nyiso", "results", "sitedata", "figures", "site", "readme"],
               "the New York study end to end, from stored data to site and README"),
    "all": (["ingest", "phase1"], "download anything missing, then rebuild everything"),
}


def expand(name: str) -> list[str]:
    """The single commands a name stands for, in the order they run."""
    if name in SEQUENCES:
        return [step for part in SEQUENCES[name][0] for step in expand(part)]
    if name not in COMMANDS:
        raise KeyError(name)
    return [name]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="ppf", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name, (_, help_text) in list(COMMANDS.items()) + [(k, (None, v[1])) for k, v in SEQUENCES.items()]:
        sub.add_parser(name, help=help_text)
    args = parser.parse_args(argv)
    for step in expand(args.command):
        started = time.time()
        COMMANDS[step][0](args)
        print(f"{step}: done in {time.time() - started:.0f}s")
    return 0
