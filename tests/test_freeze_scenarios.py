"""The command that checks the scripted moves and freezes the five scenarios."""

import json
from pathlib import Path

from crisis_oil.freeze_scenarios import main
from test_scripted import GOOD, M1, S, source

REAL = str(Path(__file__).resolve().parents[1] / "notes" / "real-crises.md")


def args(tmp_path, scripts=None):
    return ["--source", str(source(tmp_path, scripts)), "--scenario-dir", str(tmp_path / "s"),
            "--real-crises", REAL]


def test_by_default_it_checks_and_reports_and_writes_nothing(tmp_path, capsys):
    assert main(args(tmp_path)) == 0
    out = capsys.readouterr().out
    for name in GOOD:
        assert name in out
    assert "ok" in out and "report only" in out and not (tmp_path / "s").exists()


def test_the_report_shows_seed_resolves_reports_and_resolution_for_each_pattern(tmp_path, capsys):
    main(args(tmp_path))
    out = capsys.readouterr().out
    assert "seed" in out and "resolves" in out and "focal_trader" in out and "conflict" in out


def test_freeze_writes_the_five_files(tmp_path, capsys):
    assert main(args(tmp_path) + ["--freeze"]) == 0
    assert len(list((tmp_path / "s").glob("*.json"))) == 5
    assert capsys.readouterr().out.count("froze") == 5


def test_an_invalid_script_is_listed_and_nothing_is_written_even_with_freeze(tmp_path, capsys):
    bad = {**GOOD, "sustained rhetoric": [M1, S, S, S]}
    assert main(args(tmp_path, bad) + ["--freeze"]) == 1
    err = capsys.readouterr().err
    assert "sustained rhetoric" in err and "fits no pattern" in err
    assert not (tmp_path / "s").exists()


def test_refreezing_is_refused_with_exit_1(tmp_path, capsys):
    main(args(tmp_path) + ["--freeze"])
    assert main(args(tmp_path) + ["--freeze"]) == 1
    assert "frozen" in capsys.readouterr().err
