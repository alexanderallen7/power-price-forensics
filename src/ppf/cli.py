"""Command line entry point: `python -m ppf <command>`."""
from __future__ import annotations

import argparse
import time

from . import config


def cmd_ingest(args) -> None:
    from .ingest import http, nyiso, weather
    cache = http.Cache(config.RAW)
    nyiso.ingest(cache, config.WARMUP_START, config.END)
    weather.ingest_nyiso(cache, config.WARMUP_START.year, config.END.year,
                         first_month=config.WARMUP_START.month)


COMMANDS = {
    "ingest": (cmd_ingest, "download and parse source data (cached)"),
}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="ppf", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name, (_, help_text) in COMMANDS.items():
        sub.add_parser(name, help=help_text)
    args = parser.parse_args(argv)
    started = time.time()
    COMMANDS[args.command][0](args)
    print(f"{args.command}: done in {time.time() - started:.0f}s")
    return 0
