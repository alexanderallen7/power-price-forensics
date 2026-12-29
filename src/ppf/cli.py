"""Command line entry point: `python -m ppf <command>`."""
from __future__ import annotations

import argparse
import time
from datetime import date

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


def cmd_inputs(args) -> None:
    from . import extend
    extend.ingest()


def cmd_window(args) -> None:
    from . import extend
    from .results import Results
    res = Results.load()
    extend.build(res)
    extend.analyze(res)
    res.save()


def cmd_fit(args) -> None:
    from . import model
    only, force = getattr(args, "market", None), getattr(args, "force", False)
    model.run(only=[m for m in only if m in model.markets_in(model.MAIN)] if only else None, force=force, window=model.MAIN)
    model.run(only=only, force=force, variant=model.EXPLORE)


def cmd_score(args) -> None:
    from . import benchmark
    from .results import Results
    res = Results.load()
    benchmark.run_main(res)
    benchmark.run_explore(res)
    res.save()


def cmd_livebuild(args) -> None:
    from . import livebuild
    livebuild.build()


def cmd_livecheck(args) -> None:
    from . import livebuild
    from .results import Results
    res = Results.load()
    livebuild.check(res)
    res.save()


def cmd_linestore(args) -> None:
    from . import livebuild
    livebuild.build_causes(only=getattr(args, "market", None))


def cmd_collect(args) -> None:
    from .ingest import ercot_reports
    ercot_reports.collect()


def cmd_archive(args) -> None:
    from .ingest import ercot_archive
    try:
        ercot_archive.survey(ercot_archive.Archive(ercot_archive.account()))
    except (ercot_archive.NotSetUp, ercot_archive.Refused) as exc:
        raise SystemExit(str(exc))


def cmd_daily(args) -> None:
    from . import causes_live, live, yesterday
    from .ingest import daily, ercot_reports, http
    from .results import Results
    files, study = daily.Files(http.Cache(config.RAW)), Results.load()
    live.update(files=files)
    why = causes_live.run(files, study=study, texas=ercot_reports.PublicPage())
    for market in live.MARKETS:
        made = live.forecast(market)
        if made:
            print(f"  {market}: forecast stored for {', '.join(f'{d:%Y-%m-%d}' for d in made[-3:])}"
                  + (f" and {len(made) - 3} earlier days" if len(made) > 3 else ""))
    res = Results(config.LIVE_JSON)
    yesterday.run(res, study=study, why=why)
    res.save()


def cmd_brief(args) -> None:
    from . import brief, sitebuild
    from .ingest import daily, http
    brief.write(args.week, daily.Files(http.Cache(config.RAW)), study=sitebuild.load_all())


def _causes_markets(args) -> list[str]:
    """The markets a step of the study of causes runs for: the ones asked for, or all of them."""
    from . import causes_study
    only = getattr(args, "market", None)
    return [m for m in causes_study.MARKETS if not only or m in only]


def cmd_lines(args) -> None:
    from . import causes_data
    from .ingest import http
    cache = http.Cache(config.RAW)
    for market in _causes_markets(args):
        causes_data.run(market, cache)


def cmd_linefit(args) -> None:
    from . import causes_study
    for market in _causes_markets(args):
        causes_study.fit(market)


def cmd_explain(args) -> None:
    from . import causes_study
    for market in _causes_markets(args):
        causes_study.explain(market)


def cmd_causes(args) -> None:
    from . import causes_cases, causes_report
    from .results import Results
    res = Results.load()
    words = causes_report.register(res)
    causes_report.write(words, causes_cases.run(res))
    res.save()


def cmd_facts(args) -> None:
    from . import facts
    from .results import Results
    res = Results.load()
    facts.register(res)
    res.save()
    print(f"build counts: {res.text('build.rows')} rows, {res.text('build.tests')} tests, {res.text('build.numbers')} study numbers")


def cmd_results(args) -> None:
    from . import results
    res = results.load_all()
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
    figures.build_preview()
    figures.build_icons()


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
    "inputs": (cmd_inputs, "download the extension's extra inputs: later New York load, EIA-930 demand and past temperature forecasts"),
    "window": (cmd_window, "build the four-market table through the last complete month and rerun the comparison on it"),
    "fit": (cmd_fit, "fit the four-market window's models and the exploratory model (skips markets already current)"),
    "score": (cmd_score, "score both against the day-ahead price and register the numbers"),
    "lines": (cmd_lines, "download and parse what the study of causes reads: line costs, outages, reserve prices, flows and logs"),
    "linefit": (cmd_linefit, "fit how each line's cost moves each location's price, day by day (Q14)"),
    "explain": (cmd_explain, "explain the 50 biggest price events in each market and compare them with the monitors' reports (Q13 to Q16)"),
    "causes": (cmd_causes, "register the numbers on causes and write the words that go with them"),
    "livebuild": (cmd_livebuild, "build the live store: the study's prices, then every operator day and forecast since"),
    "livecheck": (cmd_livecheck, "check the operators' daily files against the study's copy and register the numbers"),
    "linestore": (cmd_linestore, "build what the daily explanations read: SPP's and California's line costs since June 2026 and the Texas days saved here"),
    "collect": (cmd_collect, "save ERCOT's reports on each dispatch run before its public page drops them"),
    "archive": (cmd_archive, "sign in to ERCOT's archive with the account in .env and say how far back its reports go"),
    "brief": (cmd_brief, "write a one-page fact sheet for a week to notes/facts: its three biggest events and what can be said about them"),
    "daily": (cmd_daily, "fetch the newest days, explain the highest hour, store today's forecast and recompute the live numbers"),
    "facts": (cmd_facts, "count the rows, files, tests and plan amendments the home page reports, and register them"),
    "results": (cmd_results, "write RESULTS.md from the registry"),
    "sitedata": (cmd_sitedata, "write the pre-aggregated JSON the site draws from"),
    "figures": (cmd_figures, "draw the static figures in docs/figures/ from the site data"),
    "site": (cmd_site, "build the static site into _site/ and check every number against RESULTS"),
    "readme": (cmd_readme, "write README.md from its template and check every number against RESULTS"),
    "serve": (cmd_serve, "serve _site/ locally for a look"),
}

# Commands that run other commands, in order. A phase is added to "all" when it is built.
OUTPUTS = ["facts", "results", "sitedata", "figures", "site", "readme"]
SEQUENCES = {
    "phase1": (["panel", "nyiso"] + OUTPUTS, "the New York study end to end, from stored data to site and README"),
    "phase2": (["markets", "compare", "cases"] + OUTPUTS,
               "the seven-market comparison and the two storm case studies, then site and README"),
    "phase3": (["model", "benchmark", "backtest"] + OUTPUTS,
               "the forecasting models, their benchmark and the paper trading test, then site and README"),
    "phase4": (["livebuild", "livecheck", "daily"] + OUTPUTS,
               "the live store, its checks and one daily run, then site and README"),
    "phase5": (["inputs", "window", "fit", "score"] + OUTPUTS,
               "the extension: the four-market window through the last complete month, its model scores and the exploratory model"),
    "phase6": (["lines", "linefit", "explain", "causes"] + OUTPUTS,
               "why prices spiked: the line costs, their fit, the biggest events and the monitors' reports, then site and README"),
    "refresh": (["daily", "results", "site"],
                "what the scheduled job runs: one daily run, then RESULTS.md and the site"),
    "all": (["ingest", "panel", "nyiso", "markets", "compare", "cases", "model", "benchmark", "backtest",
             "inputs", "window", "fit", "score", "lines", "linefit", "explain", "causes"] + OUTPUTS,
            "download anything missing, then rebuild everything"),
}


def expand(name: str) -> list[str]:
    """The single commands a name stands for, in the order they run."""
    if name in SEQUENCES:
        return [step for part in SEQUENCES[name][0] for step in expand(part)]
    if name not in COMMANDS:
        raise KeyError(name)
    return [name]


def check_the_account(steps: list[str], args) -> None:
    """ERCOT's archive is the one source that needs an account. A run that will read it says so before it starts, and not
    after hours of other steps."""
    if "lines" not in steps or "ercot" not in (getattr(args, "market", None) or ["ercot"]):
        return
    from . import causes_data
    from .ingest import ercot_archive, ercot_past, http
    if not any(ercot_past.missing(http.Cache(config.RAW), causes_data.months()).values()):
        return
    try:
        ercot_archive.account()
    except ercot_archive.NotSetUp as exc:
        raise SystemExit(f"{exc}. Texas's line costs come from ERCOT's archive, which needs a free account. The README says how to set it up. "
                         "Every step before lines runs without it, and so does lines for the other markets, with --market")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="ppf", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name, (_, help_text) in list(COMMANDS.items()) + [(k, (None, v[1])) for k, v in SEQUENCES.items()]:
        cmd = sub.add_parser(name, help=help_text)
        if name in ("model", "fit"):
            cmd.add_argument("--market", action="append", help="fit only this market (may be repeated)")
            cmd.add_argument("--force", action="store_true", help="refit even if the stored forecasts are current")
        if name in ("lines", "linefit", "explain", "phase6", "linestore"):
            cmd.add_argument("--market", action="append", help="run only this market and leave the others' tables as they are (may be repeated)")
        if name == "brief":
            cmd.add_argument("--week", type=date.fromisoformat, required=True, help="any day of the week, as YYYY-MM-DD")
        if name == "model":
            cmd.add_argument("--variant", choices=["prices", "full"], help="fit only this set of inputs")
    args = parser.parse_args(argv)
    steps = expand(args.command)
    check_the_account(steps, args)
    for step in steps:
        started = time.time()
        COMMANDS[step][0](args)
        print(f"{step}: done in {time.time() - started:.0f}s")
    return 0
