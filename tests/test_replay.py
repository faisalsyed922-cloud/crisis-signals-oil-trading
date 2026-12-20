import json
import re

import pytest

from crisis_oil.replay import main, render_match
from crisis_oil.trace import TraceWriter

PRIVATE_FIELDS = {"prompt", "raw_reply", "private_thought", "opponent_model", "strategy", "report"}
PUBLIC_FIELDS = {"match_id", "turn", "agent", "role", "public_action", "action_result",
                 "price_after", "positions_after", "input_tokens", "request_id", "outcome"}
MARK = re.compile(r"^\[(public|private)\] (\w+): ", re.MULTILINE)


def _parsed(agent, turn):
    return {
        "private_thought": {"text": f"secret reasoning of {agent} in turn {turn}", "p_conflict": 0.4},
        "opponent_model": ({"predicted_report": "determined", "confidence": 60}
                           if agent == "focal_trader" else None),
        "strategy": {"plan": "hold", "changed": False, "reason": "", "event_turn": None},
        "public_action": {"bid": 100, "ask": 102} if turn % 2 == agent.startswith("focal") else {"action": "pass"},
    }


def _fixture(root):
    match = TraceWriter(root).open_match("tom", "s2-tom-r3")
    for turn in range(1, 5):
        for agent in ("focal_trader", "rival_trader"):
            parsed = _parsed(agent, turn)
            match.add({
                "match_id": "s2-tom-r3", "scenario": "scenario-2", "seed": 7, "replicate": 3,
                "turn": turn, "agent": agent, "model": "claude-haiku-5-5", "effort": "medium",
                "input_tokens": 100, "output_tokens": 40, "stop_reason": "end_turn",
                "timestamp": "2026-12-01T10:00:00Z", "request_id": f"req_{turn}_{agent}",
                "condition": "tom", "role": "quoter" if "bid" in parsed["public_action"] else "responder",
                "report": f"State 1 is determined ({agent}'s own report)",
                "prompt": f"PROMPT with own report for {agent}", "raw_reply": json.dumps(parsed),
                "parsed_reply": parsed, "action_result": "valid",
                "price_after": 101.0, "positions_after": {"focal": 0, "rival": 0},
            })
    match.close(focal_pnl=4, settlement_price=130, resolution="conflict", complete=True,
                always_buy_pnl=56)
    return root / "tom" / "s2-tom-r3.jsonl"


def test_replay_names_the_condition_scenario_replicate_and_seed(tmp_path):
    text = render_match(_fixture(tmp_path))
    header = text.splitlines()[0]
    for expected in ("tom", "scenario-2", "replicate 3", "seed 7"):
        assert expected in header


def test_replay_prints_the_8_lines_in_trace_order(tmp_path):
    text = render_match(_fixture(tmp_path))
    blocks = re.findall(r"^--- line (\d+) of (\d+): turn (\d+), (\w+)", text, re.MULTILINE)
    assert [(b[0], b[1]) for b in blocks] == [(str(i), "8") for i in range(1, 9)]
    assert [(b[2], b[3]) for b in blocks] == [
        (str(t), a) for t in (1, 2, 3, 4) for a in ("focal_trader", "rival_trader")
    ]


def test_private_fields_carry_the_private_mark_and_public_ones_do_not(tmp_path):
    text = render_match(_fixture(tmp_path))
    marks = {}
    for mark, field in MARK.findall(text):
        marks.setdefault(field, set()).add(mark)
    assert PRIVATE_FIELDS <= {f for f in marks if "private" in marks[f]}
    for field in PRIVATE_FIELDS & set(marks):
        assert marks[field] == {"private"}, field
    for field in PUBLIC_FIELDS:
        assert marks[field] == {"public"}, field


def test_the_private_text_appears_only_on_private_marked_lines(tmp_path):
    text = render_match(_fixture(tmp_path))
    for line in text.splitlines():
        if "secret reasoning" in line or "own report" in line:
            assert line.startswith("[private] ")


def test_the_outcome_fields_are_shown_on_the_last_line_only(tmp_path):
    text = render_match(_fixture(tmp_path))
    last_block = text.split("--- line 8 of 8")[1]
    assert "[public] outcome: 4" in last_block
    assert "outcome" not in text.split("--- line 8 of 8")[0]


def test_a_field_with_no_known_mark_is_treated_as_private(tmp_path):
    path = _fixture(tmp_path)
    lines = path.read_text().splitlines()
    first = json.loads(lines[0])
    first["mystery_field"] = "x"
    lines[0] = json.dumps(first)
    path.write_text("\n".join(lines) + "\n")
    assert "[private] mystery_field: " in render_match(path)


def test_the_command_takes_a_match_id_or_a_file(tmp_path, capsys):
    path = _fixture(tmp_path)
    assert main(["s2-tom-r3", "--root", str(tmp_path)]) == 0
    by_id = capsys.readouterr().out
    assert main([str(path)]) == 0
    by_file = capsys.readouterr().out
    assert by_id == by_file and "--- line 8 of 8" in by_id


def test_an_unknown_match_id_is_an_error_not_a_crash(tmp_path, capsys):
    assert main(["nope", "--root", str(tmp_path)]) == 1
    assert "nope" in capsys.readouterr().err
