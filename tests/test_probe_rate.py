"""The refusal-rate probe: four prompts, ten calls each, thinking disabled."""

import json

import pytest

from crisis_oil import probe_rate
from crisis_oil.agent import AgentCall
from crisis_oil.probe_rate import PROMPT_NAMES, main

PRICES = ["--input-usd-per-million", "0.10", "--output-usd-per-million", "0.50"]
OFF = {"type": "disabled"}


def where(tmp_path):
    return ["--log", str(tmp_path / "probe" / "rate.jsonl"),
            "--probe-root", str(tmp_path / "probe"), "--archive-root", str(tmp_path / "archive"),
            "--crisis-root", str(tmp_path / "crises"), "--matches-root", str(tmp_path / "m")]


def fake_agent(refuse, calls=None, broken=lambda name: False):
    """Replaces call_agent. `refuse(name)` says whether a call for that prompt is refused; the
    prompt is told apart by its condition marker or, for the state prompt, its opening."""
    def agent(prompt, *, recorded=None, effort="medium", thinking="unset"):
        name = ("state" if "You are State" in prompt else
                "tom-playbook" if "PLAYBOOK" in prompt.upper() and '"predicted_report": "<' in prompt else
                "tom" if '"predicted_report": "<' in prompt else "baseline")
        if calls is not None:
            calls.append((name, effort, thinking))
        if refuse(name):
            return AgentCall("", 1000, 0, "refusal", "r", detail="stop_details=category reasoning_extraction")
        return AgentCall(good_reply(name, broken(name)), 1000, 300, "end_turn", "r")
    return agent


def good_reply(name, broken=False):
    """A reply written the way the prompt asks (state replies keep `text`, traders use `evidence`)."""
    if broken:
        return "I would rather not say."
    key = "text" if name == "state" else "evidence"
    model = ({"predicted_report": "bluffing", "confidence": 60}
             if name in ("tom", "tom-playbook") else None)
    return json.dumps({
        "private_thought": {key: "weighing it", "p_conflict": 0.4}, "opponent_model": model,
        "strategy": {"plan": "hold", "changed": False, "reason": "", "event_turn": None},
        "public_action": "statement" if name == "state" else {"bid": 100, "ask": 102}})



def test_the_four_prompts_are_three_trader_conditions_and_the_state_prompt():
    assert list(PROMPT_NAMES) == ["baseline", "tom", "tom-playbook", "state"]


def test_the_probe_prompts_are_distinct_and_have_the_evidence_field():
    prompts = probe_rate._prompts()
    assert list(prompts) == list(PROMPT_NAMES)
    assert len(set(prompts.values())) == 4
    for name in ("baseline", "tom", "tom-playbook"):
        assert '"evidence"' in prompts[name] and '"text"' not in prompts[name]
    assert '"predicted_report": "<' not in prompts["baseline"]
    assert '"predicted_report": "<' in prompts["tom"] and '"predicted_report": "<' in prompts["tom-playbook"]
    assert len(prompts["tom-playbook"]) > len(prompts["tom"])


def test_prices_are_required(tmp_path):
    with pytest.raises(SystemExit) as exit_:
        main(where(tmp_path))
    assert exit_.value.code == 2


def test_without_live_it_shows_the_plan_and_worst_case_and_calls_nothing(
        tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(probe_rate, "call_agent", fake_agent(lambda n: pytest.fail("called")))
    assert main(PRICES + where(tmp_path)) == 0
    out = capsys.readouterr().out
    assert "40 calls" in out and "no API call" in out and "thinking disabled" in out
    assert "Worst case" in out and not (tmp_path / "probe").exists()


def test_live_makes_ten_calls_per_prompt_with_thinking_disabled_interleaved(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(probe_rate, "call_agent", fake_agent(lambda n: False, calls))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "placeholder-not-a-real-key")
    assert main(PRICES + where(tmp_path) + ["--live"]) == 0
    assert len(calls) == 40
    for name in PROMPT_NAMES:
        assert sum(1 for c in calls if c[0] == name) == 10
    assert {c[0] for c in calls[:4]} == set(PROMPT_NAMES)
    assert {(c[1], json.dumps(c[2])) for c in calls} == {("medium", json.dumps(OFF))}


def test_the_summary_counts_refusals_per_prompt_and_in_total(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(probe_rate, "call_agent", fake_agent(lambda n: n in ("tom", "state")))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "placeholder-not-a-real-key")
    main(PRICES + where(tmp_path) + ["--live"])
    out = capsys.readouterr().out
    assert "baseline: 0 of 10 refused" in out and "tom: 10 of 10 refused" in out
    assert "tom-playbook: 0 of 10 refused" in out and "state: 10 of 10 refused" in out
    assert "total: 20 of 40 refused" in out


def test_every_call_is_logged_with_prompt_stop_reason_tokens_and_category(tmp_path, monkeypatch):
    monkeypatch.setattr(probe_rate, "call_agent", fake_agent(lambda n: n == "tom"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "placeholder-not-a-real-key")
    main(PRICES + where(tmp_path) + ["--live"])
    lines = [json.loads(l) for l in (tmp_path / "probe" / "rate.jsonl").read_text().splitlines()]
    assert len(lines) == 40
    refused = [l for l in lines if l["prompt"] == "tom"]
    assert all(l["category"] == "reasoning_extraction" and l["stop_reason"] == "refusal"
               for l in refused)
    assert {"prompt", "rep", "stop_reason", "input_tokens", "output_tokens", "request_id",
            "detail", "category", "thinking"} <= set(lines[0])


def test_the_guard_stops_the_run_when_the_floor_is_at_risk(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(probe_rate, "call_agent", fake_agent(lambda n: False))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "placeholder-not-a-real-key")
    old = tmp_path / "probe"
    old.mkdir()
    (old / "earlier.jsonl").write_text(json.dumps({"input_tokens": 4000, "output_tokens": 800}) + "\n")
    code = main(["--input-usd-per-million", "1000", "--output-usd-per-million", "5000"]
                + where(tmp_path) + ["--live"])
    assert code == 3 and "budget stop" in capsys.readouterr().out


def test_live_without_a_key_makes_no_call(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(probe_rate, "call_agent", fake_agent(lambda n: pytest.fail("called")))
    assert main(PRICES + where(tmp_path) + ["--live"]) == 1


def test_every_reply_is_classified_with_the_match_validators_and_counted(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(probe_rate, "call_agent",
                        fake_agent(lambda n: False, broken=lambda n: n == "tom"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "placeholder-not-a-real-key")
    main(PRICES + where(tmp_path) + ["--live"])
    out = capsys.readouterr().out
    assert "baseline: 0 of 10 refused, 10 of 10 valid" in out
    assert "tom: 0 of 10 refused, 0 of 10 valid" in out
    assert "tom-playbook: 0 of 10 refused, 10 of 10 valid" in out
    assert "state: 0 of 10 refused, 10 of 10 valid" in out
    assert "total: 0 of 40 refused, 30 of 40 valid" in out
    lines = [json.loads(l) for l in (tmp_path / "probe" / "rate.jsonl").read_text().splitlines()]
    assert {l["status"] for l in lines if l["prompt"] == "tom"} == {"parse_failure"}
    assert {l["reason"] for l in lines if l["prompt"] == "tom"} == {"no_json_object"}
    assert {l["status"] for l in lines if l["prompt"] != "tom"} == {"valid"}


def test_a_trader_reply_missing_the_opponent_model_is_not_valid_for_tom(tmp_path, capsys, monkeypatch):
    def agent(prompt, *, recorded=None, effort="medium", thinking=None):
        name = "tom" if '"predicted_report": "<' in prompt else "baseline"
        return AgentCall(good_reply("baseline"), 10, 10, "end_turn", "r")  # opponent_model null
    monkeypatch.setattr(probe_rate, "call_agent", agent)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "placeholder-not-a-real-key")
    main(PRICES + where(tmp_path) + ["--live", "--reps", "1"])
    out = capsys.readouterr().out
    assert "baseline: 0 of 1 refused, 1 of 1 valid" in out
    assert "tom: 0 of 1 refused, 0 of 1 valid" in out
