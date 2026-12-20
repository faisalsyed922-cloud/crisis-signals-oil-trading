"""The trader rate probe: all four responder prompts and all four quoter prompts, 8 calls each.
Fake replies only; no key, no call, no cost."""

import json

from crisis_oil import probe_trader_rate
from crisis_oil.probe_trader_rate import PROMPT_NAMES, prompts

PRICES = ["--input-usd-per-million", "0.10", "--output-usd-per-million", "0.50"]
RESPONDERS = ["baseline focal responder", "tom focal responder",
              "tom-playbook focal responder", "rival responder"]
QUOTERS = ["baseline focal quoter", "tom focal quoter", "tom-playbook focal quoter",
           "rival quoter"]


def where(tmp_path):
    return ["--log", str(tmp_path / "probe" / "log.jsonl"),
            "--probe-root", str(tmp_path / "probe"), "--archive-root", str(tmp_path / "archive"),
            "--crisis-root", str(tmp_path / "crises"), "--matches-root", str(tmp_path / "m")]


def reply(prompt, *, refuse=False, word="buy"):
    if refuse:
        return {"text": "", "input_tokens": 1300, "output_tokens": 0, "stop_reason": "refusal",
                "request_id": "r", "detail": "content_types=[]; stop_details={'category': 'x'}"}
    model = ({"predicted_report": "bluffing", "confidence": 60}
             if '"predicted_report": "<' in prompt else None)
    action = {"bid": 98, "ask": 102} if "Post a quote" in prompt else {"action": word}
    text = json.dumps({
        "private_thought": {"evidence": "weighing it", "p_conflict": 0.4},
        "opponent_model": model,
        "strategy": {"plan": "hold", "changed": False, "reason": "", "event_turn": None},
        "public_action": action})
    return {"text": text, "input_tokens": 1300, "output_tokens": 250,
            "stop_reason": "end_turn", "request_id": "r", "detail": "content_types=['text']"}


def test_the_eight_prompts_are_the_four_responders_and_the_four_quoters():
    assert list(PROMPT_NAMES) == RESPONDERS + QUOTERS
    built = prompts()
    assert list(built) == RESPONDERS + QUOTERS and len(set(built.values())) == 8
    for name in RESPONDERS:
        assert "Choose buy or sell." in built[name] and "Post a quote" not in built[name]
    for name in QUOTERS:
        assert "Post a quote: a bid and an ask" in built[name]
        assert "The other trader quoted bid" not in built[name]
    assert '"predicted_report": "<' not in built["baseline focal quoter"]
    assert '"predicted_report": "<' in built["tom focal quoter"]
    assert "DOMAIN PLAYBOOK" in built["tom-playbook focal quoter"]
    assert "You are rival_trader" in built["rival quoter"]
    for text in built.values():
        assert "Example" not in text  # the condensed market rules


def test_a_dry_run_lists_64_calls_and_makes_none(tmp_path, capsys):
    def never(prompt):
        raise AssertionError("a dry run must not call")

    assert probe_trader_rate.main(PRICES + where(tmp_path), recorded=never) == 0
    out = capsys.readouterr().out
    assert "64 calls" in out and "8 per prompt" in out and "dry run" in out
    assert "thinking disabled" in out


def test_the_probe_counts_refusals_per_prompt_and_logs_every_call(tmp_path, capsys):
    def agent(prompt):  # the rival responder is refused every time, the focal quoters never
        return reply(prompt, refuse="You are rival_trader" in prompt and "Choose buy" in prompt)

    code = probe_trader_rate.main(PRICES + where(tmp_path) + ["--live"], recorded=agent)
    out = capsys.readouterr().out
    assert code == 0
    assert "rival responder: 8 of 8 refused, 0 of 8 valid" in out
    assert "rival quoter: 0 of 8 refused, 8 of 8 valid" in out
    assert "tom focal responder: 0 of 8 refused, 8 of 8 valid" in out
    assert "total: 8 of 64 refused, 56 of 64 valid" in out
    lines = [json.loads(x) for x in (tmp_path / "probe" / "log.jsonl").read_text().splitlines()]
    assert len(lines) == 64
    assert [l["prompt"] for l in lines[:8]] == RESPONDERS + QUOTERS  # interleaved
    assert all(l["detail"] and l["thinking"] == {"type": "disabled"} for l in lines)
    assert {l["role"] for l in lines} == {"responder", "quoter"}


def test_without_a_key_a_live_run_stops_before_any_call(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert probe_trader_rate.main(PRICES + where(tmp_path) + ["--live"]) == 1
    assert "ANTHROPIC_API_KEY is not set" in capsys.readouterr().err
