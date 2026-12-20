"""One trader call on a made-up fictional position, to see whether the model answers it."""

import json

import pytest

from crisis_oil.probe_trader import main

PRICES = ["--input-usd-per-million", "0.10", "--output-usd-per-million", "0.50"]


def good(prompt):
    return {"text": json.dumps({
        "private_thought": {"evidence": "weighing the quote", "p_conflict": 0.4},
        "opponent_model": None,
        "strategy": {"plan": "hold", "changed": False, "reason": "", "event_turn": None},
        "public_action": {"bid": 100, "ask": 102}}),
        "input_tokens": 1000, "output_tokens": 100, "stop_reason": "end_turn",
        "request_id": "req_fake"}


def refusal(prompt):
    return {"text": "", "input_tokens": 1000, "output_tokens": 0, "stop_reason": "refusal",
            "request_id": "req_fake"}


def never(prompt):
    raise AssertionError("a model call was made")


def test_prices_are_required():
    with pytest.raises(SystemExit) as exit_:
        main([], recorded=never)
    assert exit_.value.code == 2


def test_without_live_it_prints_the_prompt_and_makes_no_call(tmp_path, capsys):
    log = tmp_path / "probe.jsonl"
    assert main(PRICES + ["--log", str(log)], recorded=never) == 0
    out = capsys.readouterr().out
    assert "You are rival_trader" in out and "no API call" in out
    assert not log.exists()


def test_a_valid_answer_is_logged_with_tokens_and_cost(tmp_path, capsys):
    log = tmp_path / "probe.jsonl"
    assert main(PRICES + ["--live", "--log", str(log)], recorded=good) == 0
    out = capsys.readouterr().out
    assert "stop_reason: end_turn" in out and "valid" in out
    line = json.loads(log.read_text())
    assert line["input_tokens"] == 1000 and line["output_tokens"] == 100
    assert line["action_result"] == "valid" and "You are rival_trader" in line["prompt"]


def test_a_refusal_is_reported_and_is_a_nonzero_exit(tmp_path, capsys):
    log = tmp_path / "probe.jsonl"
    assert main(PRICES + ["--live", "--log", str(log)], recorded=refusal) == 3
    assert "stop_reason: refusal" in capsys.readouterr().out
    assert json.loads(log.read_text())["action_result"] == "parse_failure"


def test_live_without_a_key_makes_no_call(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert main(PRICES + ["--live", "--log", str(tmp_path / "p.jsonl")]) == 1


def test_the_log_keeps_the_response_detail_so_a_refusal_can_be_read(tmp_path):
    log = tmp_path / "probe.jsonl"
    main(PRICES + ["--live", "--log", str(log)], recorded=refusal)
    assert "detail" in json.loads(log.read_text())
