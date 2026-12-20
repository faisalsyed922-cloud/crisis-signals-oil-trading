"""A one-call ping through call_agent, to tell a content refusal from a setup problem."""

import json

from crisis_oil import probe_ping
from crisis_oil.probe_ping import PING_PROMPT, main


def fake(text='{"ok": true}', stop_reason="end_turn", out=5):
    def recorded(prompt):
        assert prompt == PING_PROMPT
        return {"text": text, "input_tokens": 20, "output_tokens": out,
                "stop_reason": stop_reason, "request_id": "req_fake"}
    return recorded


def never(prompt):
    raise AssertionError("a model call was made")


def test_the_prompt_is_exactly_the_ping():
    assert PING_PROMPT == 'Reply with the JSON object {"ok": true} and nothing else.'


def test_without_live_it_shows_the_request_and_makes_no_call(tmp_path, capsys):
    log = tmp_path / "ping.jsonl"
    assert main(["--log", str(log)], recorded=never) == 0
    out = capsys.readouterr().out
    assert "claude-haiku-5-5" in out and "effort: medium" in out and "max_tokens: 2000" in out
    assert PING_PROMPT in out and "no API call" in out and not log.exists()
    main(["--no-effort", "--log", str(log)], recorded=never)
    assert "effort: none" in capsys.readouterr().out


def test_an_answer_is_logged_and_reported(tmp_path, capsys):
    log = tmp_path / "ping.jsonl"
    assert main(["--live", "--log", str(log)], recorded=fake()) == 0
    out = capsys.readouterr().out
    assert "stop_reason: end_turn" in out and "answered: yes" in out
    line = json.loads(log.read_text())
    assert line["mode"] == "effort" and line["input_tokens"] == 20 and line["output_tokens"] == 5
    assert line["prompt"] == PING_PROMPT


def test_a_refusal_is_reported_with_its_tokens(tmp_path, capsys):
    log = tmp_path / "ping.jsonl"
    code = main(["--live", "--no-effort", "--log", str(log)],
                recorded=fake(text="", stop_reason="refusal", out=0))
    assert code == 3
    out = capsys.readouterr().out
    assert "stop_reason: refusal" in out and "answered: no" in out
    assert json.loads(log.read_text())["mode"] == "no-effort"


def test_no_effort_mode_calls_call_agent_with_no_effort(monkeypatch, tmp_path):
    seen = {}
    real = probe_ping.call_agent

    def spy(prompt, **kwargs):
        seen.update(kwargs)
        return real(prompt, **kwargs)

    monkeypatch.setattr(probe_ping, "call_agent", spy)
    main(["--live", "--no-effort", "--log", str(tmp_path / "p.jsonl")], recorded=fake())
    assert seen["effort"] is None
    main(["--live", "--log", str(tmp_path / "p.jsonl")], recorded=fake())
    assert "effort" not in seen or seen["effort"] == "medium"


def test_live_without_a_key_makes_no_call(monkeypatch, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert main(["--live", "--log", str(tmp_path / "p.jsonl")]) == 1
