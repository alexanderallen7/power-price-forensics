"""The command line: one command per step, and sequences that run the steps in a safe order."""
import pytest

from ppf import cli


def test_phase1_runs_every_new_york_step_in_dependency_order():
    steps = cli.expand("phase1")
    assert steps == ["panel", "nyiso", "results", "sitedata", "figures", "site", "readme"]


def test_phase2_builds_the_market_table_before_comparing_and_writing():
    steps = cli.expand("phase2")
    assert steps == ["markets", "compare", "cases", "results", "sitedata", "figures", "site", "readme"]


def test_phase3_fits_then_scores_then_trades():
    steps = cli.expand("phase3")
    assert steps == ["model", "benchmark", "backtest", "results", "sitedata", "figures", "site", "readme"]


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
    assert steps[9:] == cli.OUTPUTS
    assert len(steps) == len(set(steps))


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


@pytest.mark.parametrize("relative", ["README.md", "docs/README.template.md", ".github/workflows/ci.yml"])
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
