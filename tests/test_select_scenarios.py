"""The select-and-freeze command and its read-only report, on synthetic crisis files."""

import json

import pytest

from crisis_oil.scenarios import selection_report
from crisis_oil.select_scenarios import main

from test_scenarios import NONE, P1, P2, P3, P4, P5, PATTERN_SLUGS, REAL, pool, put


def build(tmp_path):
    root = tmp_path / "crises"
    pool(root)                        # 1-10 development (all pattern 1), 11 fits none, 12-18
    put(root, 19, P1, failed=True)    # a failed non-development crisis
    put(root, 20, [("strike", "statement")] + P1[1:])  # strike in turn 1: fits no pattern
    return root


def where(tmp_path):
    return ["--crisis-root", str(tmp_path / "crises"),
            "--scenario-dir", str(tmp_path / "scenarios"), "--real-crises", str(REAL)]


def test_the_report_counts_failures_fits_and_strikes(tmp_path):
    report = selection_report(build(tmp_path))
    assert report["total"] == 20
    assert report["failed"] == 1 and report["non_development_failed"] == 1
    assert report["development"] == 10 and report["development_failed"] == 0
    # eligible = complete, non-development, numbered 11 to 60: crises 11 to 18 and 20
    assert report["eligible"] == 9
    assert report["fits"] == {1: 2, 2: 1, 3: 1, 4: 1, 5: 2}
    assert report["fit_none"] == 2          # crisis 11 and the turn-1 strike (crisis 20)
    assert report["strike_any"] == 2        # crisis 14 and crisis 20
    assert report["strike_ends_crisis"] == 2
    assert report["development_strike_any"] == 0
    assert report["unfilled_patterns"] == []


def test_the_report_names_a_pattern_with_no_fit(tmp_path):
    root = build(tmp_path)
    (root / "crisis-016.json").unlink()
    assert selection_report(root)["unfilled_patterns"] == [4]


def test_the_report_never_holds_a_resolve_or_a_resolution(tmp_path):
    text = json.dumps(selection_report(build(tmp_path)))
    for word in ("determined", "bluffing", "concession", "standoff"):
        assert word not in text


def test_without_freeze_it_prints_the_report_and_writes_nothing(tmp_path, capsys):
    build(tmp_path)
    assert main(where(tmp_path)) == 0
    out = capsys.readouterr().out
    assert "1 failed" in out and "report only" in out
    assert "sustained rhetoric: 2" in out and "early de-escalation: 2" in out
    assert "strike" in out
    assert not (tmp_path / "scenarios").exists()
    assert "determined" not in out and "bluffing" not in out


def test_freeze_writes_the_five_scenarios_and_then_refuses_to_run_again(tmp_path, capsys):
    build(tmp_path)
    assert main(where(tmp_path) + ["--freeze"]) == 0
    files = sorted(p.name for p in (tmp_path / "scenarios").glob("*.json"))
    assert files == sorted(f"{s}.json" for s in PATTERN_SLUGS)
    assert main(where(tmp_path) + ["--freeze"]) == 1
    assert "frozen" in capsys.readouterr().err


def test_freeze_with_an_unfilled_pattern_writes_nothing_and_says_which(tmp_path, capsys):
    root = build(tmp_path)
    (root / "crisis-016.json").unlink()
    assert main(where(tmp_path) + ["--freeze"]) == 1
    assert "prolonged escalation" in capsys.readouterr().err
    assert not (tmp_path / "scenarios").exists()
