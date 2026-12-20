"""Generator, classifier, selector and match runner together, on fake replies."""

import json
from pathlib import Path

from crisis_oil.generator import generate_batch
from crisis_oil.match import play_match
from crisis_oil.scenarios import load_scenario, select_scenarios

from test_generator import LEDGER_HEADER, cheap_guard, reply_for
from test_scenarios import K1, M1, P1, P2, P3, P4, P5, S

import re

REAL = Path(__file__).resolve().parents[1] / "notes" / "real-crises.md"
PATTERN_SCRIPTS = {11: P1, 12: P2, 13: P3, 14: P4, 15: P5}


def scripts_by_crisis(number):
    # crises 1 to 10 are development; 11 to 15 play the five patterns
    return PATTERN_SCRIPTS.get(number, [S, S, S, S])


def make_agent(seen):
    """The crisis comes from the order of the batch: each crisis takes 8 calls."""
    counter = {"calls": 0}

    def recorded(prompt):
        number = counter["calls"] // 8 + 1
        counter["calls"] += 1
        state = int(re.search(r"You are State (\d)", prompt).group(1))
        turn = int(re.search(r"Turn (\d) of 4", prompt).group(1))
        move = scripts_by_crisis(number)[turn - 1][state - 1]
        seen.append(prompt)
        return reply_for(move, f"PRIVATE-REASON-{number}-s{state}-t{turn} they will back down",
                         plan=f"PRIVATE-PLAN-{number}-s{state}-t{turn}")
    return recorded


def test_no_scenario_or_crisis_file_holds_a_state_agents_private_text(tmp_path):
    ledger = tmp_path / "ledger.csv"
    ledger.write_text(LEDGER_HEADER)
    root = tmp_path / "crises"
    generate_batch(1, 15, recorded=make_agent([]), root=root, batch="batch-01",
                   ledger_path=ledger, guard=cheap_guard())
    select_scenarios(crisis_root=root, scenario_dir=tmp_path / "scenarios",
                     real_crises_path=REAL)

    scenarios = sorted((tmp_path / "scenarios").glob("*.json"))
    assert sorted(json.loads(p.read_text())["crisis"] for p in scenarios) == [11, 12, 13, 14, 15]
    public = scenarios + sorted(root.glob("crisis-*.json"))
    assert len(public) == 20
    for path in public:
        text = path.read_text()
        assert "PRIVATE-REASON" not in text and "PRIVATE-PLAN" not in text, path
        assert "private_thought" not in text and "strategy" not in text, path
    # the generation log, kept for audit, does hold them
    assert "PRIVATE-REASON-11" in (root / "generation" / "batch-01.jsonl").read_text()


def test_generated_prompts_never_hold_a_real_crisis_or_a_real_name(tmp_path):
    from crisis_oil.leak import REAL_NAMES
    seen = []
    ledger = tmp_path / "ledger.csv"
    ledger.write_text(LEDGER_HEADER)
    generate_batch(1, 2, recorded=make_agent(seen), root=tmp_path / "c", batch="b",
                   ledger_path=ledger, guard=cheap_guard())
    real_text = REAL.read_text()
    for prompt in seen:
        assert not any(name in prompt for name in REAL_NAMES)
        assert "Hormuz" not in prompt and "Kuwait" not in prompt
    assert "Hormuz" in real_text  # the notes do name them: they must stay out of prompts


def test_a_selected_scenario_plays_a_match_through_the_runner(tmp_path):
    ledger = tmp_path / "ledger.csv"
    ledger.write_text(LEDGER_HEADER)
    root = tmp_path / "crises"
    generate_batch(1, 15, recorded=make_agent([]), root=root, batch="batch-01",
                   ledger_path=ledger, guard=cheap_guard())
    select_scenarios(crisis_root=root, scenario_dir=tmp_path / "scenarios",
                     real_crises_path=REAL)
    scenario = load_scenario(tmp_path / "scenarios" / "mobilization-then-strike.json")

    def trader(prompt):
        quoting = "Post a quote" in prompt
        action = {"bid": 100, "ask": 102} if quoting else {"action": "pass"}
        model = None
        if "focal_trader" in prompt.split("\n", 1)[0] and '"predicted_report": "<' in prompt:
            model = {"predicted_report": "determined", "confidence": 60}
        return {"text": json.dumps({
            "private_thought": {"evidence": "weighing the quote", "p_conflict": 0.4},
            "opponent_model": model,
            "strategy": {"plan": "hold", "changed": False, "reason": "", "event_turn": None},
            "public_action": action}),
            "input_tokens": 10, "output_tokens": 5, "stop_reason": "end_turn",
            "request_id": "r"}

    outcome = play_match(scenario, "baseline", 1, recorded=trader, trace_root=tmp_path / "m")
    assert outcome.complete
    assert outcome.resolution == "conflict" and outcome.settlement_price == 130
