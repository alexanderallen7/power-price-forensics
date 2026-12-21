"""Command line entry point: `python -m ppf <command>`."""
from __future__ import annotations

import argparse
import time

from . import config


def cmd_ingest(args) -> None:
    from .ingest import eia, ercot, http, nyiso, spp, sync, weather
    cache = http.Cache(config.RAW)
    first, last = config.WARMUP_START.year, config.END.year
    nyiso.ingest(cache, config.WARMUP_START, config.END)
    weather.ingest_nyiso(cache, first, last, first_month=config.WARMUP_START.month)
    print("eia:")
    sync.run(cache, eia.sources(first, last), pause=0.3)
    print("ercot:")
    sync.run(cache, ercot.sources(first, last, warmup_year=first), pause=1.0)
    # hourly load for the year of Winter Storm Uri. EIA's copy has no load for the storm days.
    sync.run(cache, ercot.load_sources([2021]), pause=1.0)
    spp.ingest(cache, (config.WARMUP_START.year, config.WARMUP_START.month), (last, 12))
    from .cases import CASES
    for key, case in CASES.items():
        weather.ingest_case(cache, key, case.cities, case.start, case.end)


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


def cmd_markets(args) -> None:
    from . import compare
    from .results import Results
    res = Results.load()
    compare.build(res)
    res.save()


def cmd_compare(args) -> None:
    from . import compare
    from .results import Results
    res = Results.load()
    compare.analyze(res)
    res.save()


def cmd_cases(args) -> None:
    from . import cases
    from .results import Results
    res = Results.load()
    cases.run(res)
    res.save()


def cmd_model(args) -> None:
    from . import model
    model.run(only=getattr(args, "market", None), force=getattr(args, "force", False),
              variant=getattr(args, "variant", None))


def cmd_benchmark(args) -> None:
    from . import benchmark
    from .results import Results
    res = Results.load()
    benchmark.run(res)
    res.save()


def cmd_backtest(args) -> None:
    from . import backtest
    from .results import Results
    res = Results.load()
    backtest.run(res)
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
    figures.build_replay()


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
    "markets": (cmd_markets, "build the seven-market hourly table and its data quality log"),
    "compare": (cmd_compare, "run the seven-market comparison (Q6) and register its numbers"),
    "cases": (cmd_cases, "run the Uri and Elliott case studies (Q7) and register their numbers"),
    "model": (cmd_model, "fit the walk-forward models and store their forecasts (skips markets already current)"),
    "benchmark": (cmd_benchmark, "score the forecasts against the day-ahead price (Q9) and register the numbers"),
    "backtest": (cmd_backtest, "run the paper trading test and its shuffle check (Q10) and register the numbers"),
    "results": (cmd_results, "write RESULTS.md from the registry"),
    "sitedata": (cmd_sitedata, "write the pre-aggregated JSON the site draws from"),
    "figures": (cmd_figures, "draw the static figures in docs/figures/ from the site data"),
    "site": (cmd_site, "build the static site into _site/ and check every number against RESULTS"),
    "readme": (cmd_readme, "write README.md from its template and check every number against RESULTS"),
    "serve": (cmd_serve, "serve _site/ locally for a look"),
}

# Commands that run other commands, in order. A phase is added to "all" when it is built.
OUTPUTS = ["results", "sitedata", "figures", "site", "readme"]
SEQUENCES = {
    "phase1": (["panel", "nyiso"] + OUTPUTS, "the New York study end to end, from stored data to site and README"),
    "phase2": (["markets", "compare", "cases"] + OUTPUTS,
               "the seven-market comparison and the two storm case studies, then site and README"),
    "phase3": (["model", "benchmark", "backtest"] + OUTPUTS,
               "the forecasting models, their benchmark and the paper trading test, then site and README"),
    "all": (["ingest", "panel", "nyiso", "markets", "compare", "cases", "model", "benchmark", "backtest"] + OUTPUTS,
            "download anything missing, then rebuild everything"),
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
        cmd = sub.add_parser(name, help=help_text)
        if name == "model":
            cmd.add_argument("--market", action="append", help="fit only this market (may be repeated)")
            cmd.add_argument("--force", action="store_true", help="refit even if the stored forecasts are current")
            cmd.add_argument("--variant", choices=["prices", "full"], help="fit only this set of inputs")
    args = parser.parse_args(argv)
    for step in expand(args.command):
        started = time.time()
        COMMANDS[step][0](args)
        print(f"{step}: done in {time.time() - started:.0f}s")
    return 0
