"""The command line: one command per step, and sequences that run the steps in a safe order."""
import pytest

from ppf import cli


def test_phase1_runs_every_new_york_step_in_dependency_order():
    steps = cli.expand("phase1")
    assert steps == ["panel", "nyiso", "facts", "results", "sitedata", "figures", "site", "readme"]


def test_phase2_builds_the_market_table_before_comparing_and_writing():
    steps = cli.expand("phase2")
    assert steps == ["markets", "compare", "cases", "facts", "results", "sitedata", "figures", "site", "readme"]


def test_phase3_fits_then_scores_then_trades():
    steps = cli.expand("phase3")
    assert steps == ["model", "benchmark", "backtest", "facts", "results", "sitedata", "figures", "site", "readme"]


def test_phase4_builds_the_live_store_checks_it_and_then_runs_one_day():
    steps = cli.expand("phase4")
    assert steps == ["livebuild", "livecheck", "daily", "facts", "results", "sitedata", "figures", "site", "readme"]


def test_the_scheduled_refresh_uses_only_what_is_in_the_repository():
    steps = cli.expand("refresh")
    assert steps == ["daily", "results", "site"]
    needs_study_tables = {"ingest", "panel", "nyiso", "markets", "compare", "cases", "model", "benchmark", "backtest",
                          "sitedata", "figures", "livebuild", "livecheck"}
    assert not set(steps) & needs_study_tables


def test_the_daily_run_explains_after_the_prices_are_in_and_reads_texas_from_its_public_page(monkeypatch, tmp_path):
    from ppf import causes_live, config, live, yesterday
    ran = []
    monkeypatch.setattr(config, "LIVE_JSON", tmp_path / "live.json")
    monkeypatch.setattr(live, "update", lambda **kw: ran.append("prices"))
    monkeypatch.setattr(causes_live, "run", lambda files, texas, **kw: ran.append(("why", type(texas).__name__)) or {"spp": "answer"})
    monkeypatch.setattr(live, "forecast", lambda market: ran.append("forecast") if market == "nyiso" else None)
    monkeypatch.setattr(yesterday, "run", lambda res, study, why: ran.append(("page", why)))
    cli.cmd_daily(None)
    assert ran == ["prices", ("why", "PublicPage"), "forecast", ("page", {"spp": "answer"})]


def test_the_daily_job_needs_no_key():
    text = (ROOT / ".github" / "workflows" / "daily-refresh.yml").read_text(encoding="utf-8")
    assert "secrets." not in text and "ERCOT_" not in text


@pytest.mark.parametrize("command,stops", [(["all"], True), (["phase6"], True), (["lines", "--market", "ercot"], True), (["lines", "--market", "spp"], False), (["phase1"], False)])
def test_a_run_that_needs_ercots_archive_says_so_before_it_starts(command, stops, monkeypatch):
    """The fits before it take hours, so the missing account has to come up first."""
    from ppf.ingest import ercot_archive, ercot_past
    ran = []
    for step in cli.COMMANDS:
        monkeypatch.setitem(cli.COMMANDS, step, (lambda args, step=step: ran.append(step), "stub"))
    monkeypatch.setattr(ercot_past, "missing", lambda cache, months: {"limits": [(2021, 1)], "lmp": []})
    monkeypatch.setattr(ercot_archive, "account", lambda: (_ for _ in ()).throw(ercot_archive.NotSetUp("Still empty in .env: ERCOT_PASSWORD")))
    if stops:
        with pytest.raises(SystemExit, match="ERCOT_PASSWORD.*free account"):
            cli.main(command)
        assert not ran
        monkeypatch.setattr(ercot_past, "missing", lambda cache, months: {"limits": [], "lmp": []})         # once the files are held, no account is needed
    cli.main(command)
    assert ran == cli.expand(command[0])


def test_the_study_of_causes_can_be_run_for_one_market(monkeypatch):
    from ppf import causes_data, causes_study
    ran = []
    monkeypatch.setattr(causes_data, "run", lambda market, cache: ran.append(("lines", market)))
    monkeypatch.setattr(causes_study, "fit", lambda market: ran.append(("fit", market)))
    monkeypatch.setattr(causes_study, "explain", lambda market: ran.append(("explain", market)))
    for step in ("causes", *cli.OUTPUTS):
        monkeypatch.setitem(cli.COMMANDS, step, (lambda args: None, "stub"))
    cli.main(["phase6", "--market", "caiso"])
    assert ran == [("lines", "caiso"), ("fit", "caiso"), ("explain", "caiso")]
    ran.clear()
    cli.main(["linefit"])
    assert ran == [("fit", m) for m in causes_study.MARKETS]


def test_one_markets_store_can_be_seeded_without_the_others(monkeypatch):
    from ppf import causes_live, livebuild
    from ppf.ingest import ercot_reports
    did = []
    monkeypatch.setattr(livebuild, "seed_causes", lambda market, first, last, root=None: did.append(market) or 1)
    monkeypatch.setattr(livebuild, "seed_texas", lambda root=None: did.append("ercot's hours") or 1)
    monkeypatch.setattr(causes_live, "collect", lambda market, *a, **k: [])
    monkeypatch.setattr(causes_live, "collect_ercot", lambda *a, **k: did.append("ercot"))
    monkeypatch.setattr(ercot_reports, "SavedFiles", lambda: None)
    cli.main(["linestore", "--market", "caiso"])
    assert did == ["caiso"]
    did.clear()
    cli.main(["linestore"])
    assert did == ["spp", "caiso", "ercot's hours", "ercot"]


def test_the_fact_sheet_takes_a_day_and_refuses_anything_else(monkeypatch, capsys):
    from datetime import date
    seen = []
    monkeypatch.setitem(cli.COMMANDS, "brief", (lambda args: seen.append(args.week), "stub"))
    cli.main(["brief", "--week", "2026-12-23"])
    assert seen == [date(2026, 12, 23)]
    for wrong in (["brief"], ["brief", "--week", "last"]):
        with pytest.raises(SystemExit):
            cli.main(wrong)


def test_rebuilding_the_study_does_not_touch_the_live_store():
    assert not set(cli.expand("all")) & {"livebuild", "livecheck", "linestore", "collect", "daily"}


def test_model_command_takes_markets_and_a_force_flag(monkeypatch):
    seen = {}
    stub = lambda args: seen.update(market=args.market, force=args.force, variant=args.variant)
    monkeypatch.setitem(cli.COMMANDS, "model", (stub, "stub"))
    assert cli.main(["model", "--market", "spp", "--market", "caiso", "--force"]) == 0
    assert seen == {"market": ["spp", "caiso"], "force": True, "variant": None}
    assert cli.main(["model", "--market", "nyiso", "--variant", "prices"]) == 0
    assert seen == {"market": ["nyiso"], "force": False, "variant": "prices"}
    assert cli.main(["model"]) == 0
    assert seen == {"market": None, "force": False, "variant": None}


def test_all_downloads_first_then_runs_every_study_step_once_before_the_outputs():
    steps = cli.expand("all")
    assert steps[0] == "ingest"
    assert steps[1:9] == ["panel", "nyiso", "markets", "compare", "cases", "model", "benchmark", "backtest"]
    assert steps[9:13] == ["inputs", "window", "fit", "score"]
    assert steps[13:17] == ["lines", "linefit", "explain", "causes"]
    assert steps[17:] == cli.OUTPUTS
    assert len(steps) == len(set(steps))


def test_phase5_extends_the_window_then_fits_and_scores_on_it():
    steps = cli.expand("phase5")
    assert steps == ["inputs", "window", "fit", "score", "facts", "results", "sitedata", "figures", "site", "readme"]


def test_phase6_reads_the_line_files_then_fits_then_explains_then_registers():
    steps = cli.expand("phase6")
    assert steps == ["lines", "linefit", "explain", "causes", "facts", "results", "sitedata", "figures", "site", "readme"]
    assert cli.expand("all").index("score") < cli.expand("all").index("lines") and "causes" not in cli.expand("refresh")


def test_fit_command_takes_markets_and_a_force_flag(monkeypatch):
    seen = {}
    monkeypatch.setitem(cli.COMMANDS, "fit", (lambda args: seen.update(market=args.market, force=args.force), "stub"))
    assert cli.main(["fit", "--market", "spp", "--force"]) == 0
    assert seen == {"market": ["spp"], "force": True}


def test_every_step_in_a_sequence_is_a_real_command():
    for name in cli.SEQUENCES:
        assert all(step in cli.COMMANDS for step in cli.expand(name))


def test_numbers_are_registered_before_anything_that_prints_them():
    steps = cli.expand("all")
    for reader in ("results", "site", "readme"):
        for study in ("nyiso", "compare", "cases", "benchmark", "backtest"):
            assert steps.index(study) < steps.index(reader)
    assert steps.index("sitedata") < steps.index("figures") < steps.index("site")


def test_unknown_command_is_rejected():
    with pytest.raises(KeyError):
        cli.expand("nope")
    with pytest.raises(SystemExit):
        cli.main(["nope"])


def test_a_sequence_runs_its_steps_in_order(monkeypatch, capsys):
    ran = []
    for name in cli.COMMANDS:
        monkeypatch.setitem(cli.COMMANDS, name, (lambda args, name=name: ran.append(name), "stub"))
    assert cli.main(["phase1"]) == 0
    assert ran == cli.expand("phase1")
    assert "readme: done" in capsys.readouterr().out


# Commands named in documents and workflows must exist ---------------------------------------

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MENTION = re.compile(r"python -m ppf ([a-z0-9]+)")


def commands_named_in(path: Path) -> set[str]:
    return set(MENTION.findall(path.read_text(encoding="utf-8")))


@pytest.mark.parametrize("relative", ["README.md", "docs/README.template.md", ".github/workflows/ci.yml",
                                      ".github/workflows/daily-refresh.yml"])
def test_every_command_a_file_names_exists(relative):
    named = commands_named_in(ROOT / relative)
    assert named, f"{relative} names no commands"
    known = set(cli.COMMANDS) | set(cli.SEQUENCES)
    assert named <= known, f"{relative} names unknown commands: {sorted(named - known)}"


def test_readme_lists_every_command():
    assert commands_named_in(ROOT / "README.md") == set(cli.COMMANDS) | set(cli.SEQUENCES)


def test_ci_runs_the_tests_and_the_site_build_without_downloading():
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "python -m pytest" in text and "python -m ppf site" in text
    assert "ingest" not in commands_named_in(ROOT / ".github" / "workflows" / "ci.yml")
    assert "all" not in commands_named_in(ROOT / ".github" / "workflows" / "ci.yml")


def test_the_daily_workflow_runs_the_refresh_on_a_schedule_and_saves_what_it_stored():
    text = (ROOT / ".github" / "workflows" / "daily-refresh.yml").read_text(encoding="utf-8")
    assert "schedule:" in text and "cron:" in text and "workflow_dispatch" in text
    assert commands_named_in(ROOT / ".github" / "workflows" / "daily-refresh.yml") == {"refresh"}
    for path in ("live", "site/data/live", "results/live.json", "RESULTS.md"):
        assert path in text, f"the workflow does not commit {path}"
    assert "contents: write" in text


def test_no_workflow_holds_a_key_or_asks_for_a_paid_service():
    for path in (ROOT / ".github" / "workflows").glob("*.yml"):
        text = path.read_text(encoding="utf-8").lower()
        assert "api_key:" not in text and "password" not in text
        assert "runs-on: ubuntu-latest" in text          # the free hosted runner for public repositories


def test_the_build_counts_are_registered_before_the_pages_that_show_them():
    for name in ("phase1", "phase5", "all"):
        steps = cli.expand(name)
        assert steps.index("facts") < steps.index("results") < steps.index("site")
    assert "facts" not in cli.expand("refresh")              # the daily job leaves the study's numbers alone
