import json
from pathlib import Path

import pytest

from crisis_oil.trace import TraceWriter, scan_for_keys

MANUAL_FIELDS = {
    "match_id", "scenario", "seed", "replicate", "turn", "agent", "model", "effort",
    "input_tokens", "output_tokens", "stop_reason", "timestamp", "request_id",
}
ADDED_FIELDS = {
    "condition", "role", "prompt", "raw_reply", "parsed_reply", "action_result",
    "price_after", "positions_after",
}
FINAL_FIELDS = {"outcome", "focal_pnl", "settlement_price", "resolution", "complete",
                "always_buy_pnl"}
FAKE_KEY = "sk-ant-api03-" + "Ab1_-" * 8


def _line(turn, agent, **overrides):
    line = {
        "match_id": "s1-baseline-r1", "scenario": "scenario-1", "seed": 3, "replicate": 1,
        "turn": turn, "agent": agent, "model": "claude-haiku-5-5", "effort": "medium",
        "input_tokens": 100, "output_tokens": 40, "stop_reason": "end_turn",
        "timestamp": "2026-12-01T10:00:00Z", "request_id": f"req_{turn}_{agent}",
        "condition": "baseline", "role": "quoter" if agent == "focal_trader" else "responder",
        "prompt": "PROMPT", "raw_reply": "{}", "parsed_reply": {}, "action_result": "valid",
        "price_after": 101.0, "positions_after": {"focal": 0, "rival": 0},
    }
    line.update(overrides)
    return line


def _write_match(root, *, turns=4, close=True, condition="baseline", **line_overrides):
    match = TraceWriter(root).open_match(condition, "s1-baseline-r1")
    for turn in range(1, turns + 1):
        for agent in ("focal_trader", "rival_trader"):
            match.add(_line(turn, agent, condition=condition, **line_overrides))
    if close:
        match.close(focal_pnl=-3.5, settlement_price=130, resolution="conflict",
                    complete=True, always_buy_pnl=56)
    return match


def _read(path):
    return [json.loads(text) for text in Path(path).read_text().splitlines()]


def test_a_completed_match_is_one_file_of_8_lines_in_its_condition_folder(tmp_path):
    for condition in ("baseline", "tom", "tom-playbook"):
        _write_match(tmp_path, condition=condition)
    for condition in ("baseline", "tom", "tom-playbook"):
        files = list((tmp_path / condition).glob("*.jsonl"))
        assert [f.name for f in files] == ["s1-baseline-r1.jsonl"]
        assert len(_read(files[0])) == 8


def test_every_line_has_every_manual_and_added_field(tmp_path):
    _write_match(tmp_path)
    for line in _read(tmp_path / "baseline" / "s1-baseline-r1.jsonl"):
        assert MANUAL_FIELDS | ADDED_FIELDS <= set(line)


def test_lines_come_back_in_the_order_they_were_attempted(tmp_path):
    _write_match(tmp_path)
    lines = _read(tmp_path / "baseline" / "s1-baseline-r1.jsonl")
    assert [(l["turn"], l["agent"]) for l in lines] == [
        (t, a) for t in (1, 2, 3, 4) for a in ("focal_trader", "rival_trader")
    ]


def test_only_the_last_line_carries_the_outcome_fields(tmp_path):
    _write_match(tmp_path)
    lines = _read(tmp_path / "baseline" / "s1-baseline-r1.jsonl")
    for line in lines[:-1]:
        assert not FINAL_FIELDS & set(line)
    last = lines[-1]
    assert FINAL_FIELDS <= set(last)
    assert last["outcome"] == last["focal_pnl"] == -3.5
    assert isinstance(last["outcome"], (int, float))
    assert (last["settlement_price"], last["resolution"], last["complete"],
            last["always_buy_pnl"]) == (130, "conflict", True, 56)


def test_a_line_is_on_disk_as_soon_as_it_is_added(tmp_path):
    _write_match(tmp_path, turns=1, close=False)
    assert len(_read(tmp_path / "baseline" / "s1-baseline-r1.jsonl")) == 2


def test_an_incomplete_match_keeps_fewer_lines_and_is_marked(tmp_path):
    match = TraceWriter(tmp_path).open_match("baseline", "s1-baseline-r1")
    for agent in ("focal_trader", "rival_trader"):
        match.add(_line(1, agent))
    match.add(_line(2, "focal_trader", action_result="infrastructure_error"))
    match.close(focal_pnl=0, settlement_price=105, resolution="standoff",
                complete=False, always_buy_pnl=0)
    lines = _read(tmp_path / "baseline" / "s1-baseline-r1.jsonl")
    assert len(lines) == 3
    assert lines[-1]["complete"] is False


def test_a_match_marked_complete_without_8_lines_is_refused(tmp_path):
    match = _write_match(tmp_path, turns=3, close=False)
    with pytest.raises(ValueError):
        match.close(focal_pnl=0, settlement_price=105, resolution="standoff",
                    complete=True, always_buy_pnl=0)


def test_a_line_missing_a_required_field_is_refused(tmp_path):
    match = TraceWriter(tmp_path).open_match("baseline", "s1-baseline-r1")
    bad = _line(1, "focal_trader")
    del bad["request_id"]
    with pytest.raises(ValueError, match="request_id"):
        match.add(bad)


def test_an_unknown_condition_is_refused(tmp_path):
    with pytest.raises(ValueError):
        TraceWriter(tmp_path).open_match("tom-plus", "m")


def test_a_key_shaped_string_is_never_written(tmp_path):
    _write_match(tmp_path, raw_reply=f"leaked {FAKE_KEY}",
                 parsed_reply={"private_thought": {"text": FAKE_KEY}})
    assert scan_for_keys(tmp_path) == []
    assert FAKE_KEY not in (tmp_path / "baseline" / "s1-baseline-r1.jsonl").read_text()


def test_the_scanner_finds_a_key_in_any_file(tmp_path):
    (tmp_path / "run.log").write_text(f"started with {FAKE_KEY}\n")
    assert scan_for_keys(tmp_path) == [tmp_path / "run.log"]


def test_no_key_shaped_string_in_the_repo_traces_and_logs():
    root = Path(__file__).resolve().parent.parent
    hits = [p for folder in ("matches", "results", "notes")
            if (root / folder).exists() for p in scan_for_keys(root / folder)]
    assert hits == []


def test_reopening_an_existing_match_is_refused_and_the_trace_is_kept(tmp_path):
    _write_match(tmp_path)
    path = tmp_path / "baseline" / "s1-baseline-r1.jsonl"
    before = path.read_text()
    with pytest.raises(FileExistsError):
        TraceWriter(tmp_path).open_match("baseline", "s1-baseline-r1")
    assert path.read_text() == before


@pytest.mark.parametrize("text", [
    "risk-adjusted-pricing-model-for-oil",
    "task-force-alpha-bravo-charlie-delta",
    "desk-ant-colony-optimisation-heuristic",
    "the sk- prefix alone and sk-short are not keys",
])
def test_ordinary_text_is_written_unchanged_and_not_flagged(tmp_path, text):
    _write_match(tmp_path, raw_reply=text, parsed_reply={"private_thought": {"text": text}})
    written = (tmp_path / "baseline" / "s1-baseline-r1.jsonl").read_text()
    assert text in written
    assert scan_for_keys(tmp_path) == []


@pytest.mark.parametrize("wrapper", ["{key}", "\"{key}\"", "key={key}", "(see {key}.)"])
def test_a_key_is_redacted_wherever_it_appears(tmp_path, wrapper):
    _write_match(tmp_path, raw_reply=wrapper.format(key=FAKE_KEY))
    assert FAKE_KEY not in (tmp_path / "baseline" / "s1-baseline-r1.jsonl").read_text()


PARTS = ("private_thought", "opponent_model", "strategy", "public_action")
REPLY = {
    "private_thought": {"evidence": "State 1 mobilized", "p_conflict": 0.4},
    "opponent_model": None,
    "strategy": {"plan": "hold", "changed": False, "reason": "", "event_turn": None},
    "public_action": {"action": "quote", "bid": 99, "ask": 103},
}


def test_the_four_parts_of_a_reply_are_also_written_at_the_top_level_of_the_line(tmp_path):
    _write_match(tmp_path, parsed_reply=REPLY, raw_reply='{"raw": 1}')
    for line in _read(tmp_path / "baseline" / "s1-baseline-r1.jsonl"):
        assert {part: line[part] for part in PARTS} == REPLY
        assert line["parsed_reply"] == REPLY and line["raw_reply"] == '{"raw": 1}'


def test_a_failed_action_has_all_four_keys_at_the_top_level_with_a_null_public_action(tmp_path):
    _write_match(tmp_path, parsed_reply=None, action_result="parse_failure")
    for line in _read(tmp_path / "baseline" / "s1-baseline-r1.jsonl"):
        assert all(part in line for part in PARTS)
        assert all(line[part] is None for part in PARTS)
        assert line["parsed_reply"] is None


def test_an_automatic_pass_keeps_its_public_action_at_the_top_level(tmp_path):
    auto = {**REPLY, "public_action": {"action": "pass"}}
    _write_match(tmp_path, parsed_reply=auto, action_result="auto_pass", auto_pass=True)
    for line in _read(tmp_path / "baseline" / "s1-baseline-r1.jsonl"):
        assert line["public_action"] == {"action": "pass"}
