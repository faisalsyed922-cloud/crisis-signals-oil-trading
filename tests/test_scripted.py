"""Scripted scenarios: moves written by the student from the real crises, checked by the
engine and the classifier, then frozen with seed-drawn resolves and reports."""

import json
from pathlib import Path

import pytest

from crisis_oil.classifier import PATTERN_NAMES, classify
from crisis_oil.crisis import RESOLVES, resolve_crisis
from crisis_oil.scenarios import choose_seed_block, draw_reports, load_scenario, report_value
from crisis_oil.scripted import (ScriptError, draw_scripted_resolves, freeze_scripted,
                                 read_script_source)

REAL = Path(__file__).resolve().parents[1] / "notes" / "real-crises.md"
S, M1, M2 = ("statement", "statement"), ("mobilization", "statement"), ("mobilization", "mobilization")
R1, B1, K1 = ("red_line", "statement"), ("back_down", "statement"), ("strike", "statement")
GOOD = {
    "sustained rhetoric": [S, S, S, S],
    "mobilization then strike": [S, M1, K1, S],
    "red line then retreat": [R1, S, B1, S],
    "prolonged escalation": [M1, R1, M2, S],
    "early de-escalation": [S, B1, S, S],
}
SLUGS = [n.replace(" ", "-") for n in PATTERN_NAMES]


def source(tmp_path, scripts=None, name="moves.json"):
    path = tmp_path / name
    path.write_text(json.dumps({k: [list(m) for m in v] for k, v in (scripts or GOOD).items()}))
    return path


def freeze(tmp_path, scripts=None):
    return freeze_scripted(source_path=source(tmp_path, scripts), scenario_dir=tmp_path / "s",
                           real_crises_path=REAL)


def frozen(tmp_path):
    return [json.loads((tmp_path / "s" / f"{slug}.json").read_text()) for slug in SLUGS]


# ---- reading and validating the source file ----

def test_a_good_source_reads_into_five_scripts_in_pattern_order(tmp_path):
    scripts = read_script_source(source(tmp_path))
    assert list(scripts) == [1, 2, 3, 4, 5]
    assert scripts[2] == [tuple(m) for m in GOOD["mobilization then strike"]]


def test_each_script_must_fit_its_own_pattern_and_only_that_one(tmp_path):
    for name, moves in GOOD.items():
        assert classify(moves) == (PATTERN_NAMES.index(name) + 1,)  # the fixtures themselves
    bad = {**GOOD, "red line then retreat": GOOD["prolonged escalation"]}
    with pytest.raises(ScriptError) as error:
        read_script_source(source(tmp_path, bad))
    assert "red line then retreat" in str(error.value) and "prolonged escalation" in str(error.value)


def test_a_script_that_fits_no_pattern_is_refused(tmp_path):
    bad = {**GOOD, "sustained rhetoric": [M1, S, S, S]}
    with pytest.raises(ScriptError, match="sustained rhetoric.*fits no pattern"):
        read_script_source(source(tmp_path, bad))


@pytest.mark.parametrize("change, message", [
    (lambda d: d.pop("early de-escalation"), "missing.*early de-escalation"),
    (lambda d: d.update({"hostile takeover": [[ "statement", "statement"]] * 4}), "unknown.*hostile takeover"),
    (lambda d: d.update({"sustained rhetoric": [["statement", "statement"]] * 3}), "sustained rhetoric.*4 turns"),
    (lambda d: d.update({"sustained rhetoric": [["statement", "statement"]] * 3 + [["statement"]]}), "sustained rhetoric.*two moves"),
    (lambda d: d.update({"sustained rhetoric": [["statement", "statement"]] * 3 + [["statement", "nuke"]]}), "sustained rhetoric.*nuke"),
])
def test_malformed_sources_name_the_pattern_and_the_fault(tmp_path, change, message):
    raw = {k: [list(m) for m in v] for k, v in GOOD.items()}
    change(raw)
    path = tmp_path / "m.json"
    path.write_text(json.dumps(raw))
    with pytest.raises(ScriptError, match=message):
        read_script_source(path)


def test_every_problem_is_reported_at_once(tmp_path):
    bad = {**GOOD, "sustained rhetoric": [M1, S, S, S], "early de-escalation": [S, S, S, S]}
    with pytest.raises(ScriptError) as error:
        read_script_source(source(tmp_path, bad))
    assert len(error.value.problems) == 2


def test_a_source_that_is_not_json_or_not_an_object_is_refused(tmp_path):
    path = tmp_path / "m.json"
    path.write_text("not json")
    with pytest.raises(ScriptError, match="not valid JSON"):
        read_script_source(path)
    path.write_text("[]")
    with pytest.raises(ScriptError, match="object"):
        read_script_source(path)
    with pytest.raises(ScriptError, match="no such file"):
        read_script_source(tmp_path / "absent.json")


def test_the_engine_accepts_every_script_under_every_pair_of_resolves(tmp_path):
    scripts = read_script_source(source(tmp_path))
    for moves in scripts.values():
        for a in RESOLVES:
            for b in RESOLVES:
                resolve_crisis((a, b), moves)


# ---- resolves drawn by seed ----

def test_scripted_resolves_depend_on_the_seed_only_and_are_half_and_half():
    assert draw_scripted_resolves(7) == draw_scripted_resolves(7)
    assert all(r in RESOLVES for r in draw_scripted_resolves(3))
    first = [draw_scripted_resolves(s)[0] for s in range(1, 2001)]
    second = [draw_scripted_resolves(s)[1] for s in range(1, 2001)]
    assert 0.45 < first.count("determined") / 2000 < 0.55
    assert 0.45 < second.count("determined") / 2000 < 0.55
    both = [draw_scripted_resolves(s) for s in range(1, 2001)]
    assert 0.20 < both.count(("determined", "determined")) / 2000 < 0.30  # independent


def test_the_resolve_draw_is_not_the_report_draw_stream():
    # same seed, but the resolves must not be a copy of the report-correctness draw
    pairs = [(draw_scripted_resolves(s)[0] == "determined", draw_reports(s)["focal_trader"][1])
             for s in range(1, 2001)]
    agree = sum(a == b for a, b in pairs) / 2000
    assert 0.40 < agree < 0.60


# ---- freezing ----

def test_freezing_writes_five_scenarios_with_the_seed_block_and_pattern_order(tmp_path):
    paths = freeze(tmp_path)
    assert [p.name for p in paths] == [f"{s}.json" for s in SLUGS]
    seeds = choose_seed_block()
    records = frozen(tmp_path)
    assert [r["seed"] for r in records] == list(seeds)
    assert [r["pattern"] for r in records] == [1, 2, 3, 4, 5]
    for r in records:
        assert r["origin"] == "scripted" and "crisis" not in r
        assert r["moves"] == [list(m) for m in GOOD[r["pattern_name"]]]
        assert r["resolves"] == list(draw_scripted_resolves(r["seed"]))


def test_reports_follow_the_seed_rule_and_some_are_wrong(tmp_path):
    freeze(tmp_path)
    records = frozen(tmp_path)
    for r in records:
        draw = draw_reports(r["seed"])
        assert {r["reports"][t]["state"] for t in r["reports"]} == {1, 2}
        for trader, rep in r["reports"].items():
            state, correct = draw[trader]
            assert (rep["state"], rep["correct"]) == (state, correct)
            assert rep["value"] == report_value(r["resolves"][state - 1], correct)
    for trader in ("focal_trader", "rival_trader"):
        assert any(not r["reports"][trader]["correct"] for r in records)


def test_each_scenario_carries_its_real_crisis_line_and_source(tmp_path):
    freeze(tmp_path)
    by_pattern = {r["pattern"]: r for r in frozen(tmp_path)}
    assert "Hormuz" in by_pattern[1]["real_crisis"] and "everycrsreport" in by_pattern[1]["source"]
    assert "Taiwan" in by_pattern[4]["real_crisis"]
    assert all(r["real_crisis"] and r["source"] for r in by_pattern.values())


def test_the_match_runner_can_load_a_frozen_scripted_scenario(tmp_path):
    freeze(tmp_path)
    scenario = load_scenario(tmp_path / "s" / "mobilization-then-strike.json")
    assert scenario.name == "mobilization-then-strike"
    assert scenario.moves == [tuple(m) for m in GOOD["mobilization then strike"]]
    assert set(scenario.reports) == {"focal_trader", "rival_trader"}


def test_nothing_is_written_when_a_script_is_invalid(tmp_path):
    bad = {**GOOD, "sustained rhetoric": [M1, S, S, S]}
    with pytest.raises(ScriptError):
        freeze(tmp_path, bad)
    assert not (tmp_path / "s").exists()


def test_a_frozen_scenario_is_never_overwritten_and_nothing_partial_is_written(tmp_path):
    freeze(tmp_path)
    before = {p.name: p.read_text() for p in (tmp_path / "s").glob("*.json")}
    other = {**GOOD, "sustained rhetoric": [S, S, S, ("statement", "mobilization")]}
    with pytest.raises(FileExistsError):
        freeze(tmp_path, other)
    assert {p.name: p.read_text() for p in (tmp_path / "s").glob("*.json")} == before


def test_a_scenario_record_holds_no_private_thought_and_no_generated_crisis_number(tmp_path):
    freeze(tmp_path)
    for r in frozen(tmp_path):
        assert not {"private_thought", "thoughts", "crisis", "raw_reply"} & set(r)
