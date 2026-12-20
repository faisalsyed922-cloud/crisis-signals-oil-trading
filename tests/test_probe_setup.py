"""The setup check: one trader call per condition and one crisis in a scratch folder."""

import csv
import json
import re

import pytest

from crisis_oil.probe_setup import main

PRICES = ["--input-usd-per-million", "0.10", "--output-usd-per-million", "0.50"]


def where(tmp_path):
    return ["--probe-root", str(tmp_path / "probe"), "--archive-root", str(tmp_path / "archive"),
            "--matches-root", str(tmp_path / "matches"), "--crisis-root", str(tmp_path / "crises")]


def reply(public_action, model=None, thought_key="evidence"):
    return json.dumps({
        "private_thought": {thought_key: "SETUPCHECK weighing the quote against the report", "p_conflict": 0.4},
        "opponent_model": model,
        "strategy": {"plan": "hold", "changed": False, "reason": "", "event_turn": None},
        "public_action": public_action})


def fake(seen=None, refuse=()):
    """Answers a trader prompt with a quote, a state prompt with a move."""
    def recorded(prompt):
        if seen is not None:
            seen.append(prompt)
        if any(r in prompt for r in refuse):
            return {"text": "", "input_tokens": 900, "output_tokens": 0,
                    "stop_reason": "refusal", "request_id": "r"}
        if "You are State" in prompt:
            text = reply("statement", thought_key="text")  # state replies keep "text"
        else:
            model = ({"predicted_report": "determined", "confidence": 60}
                      if '"predicted_report": "<' in prompt else None)
            text = reply({"bid": 100, "ask": 102}, model)
        return {"text": text, "input_tokens": 1000, "output_tokens": 100,
                "stop_reason": "end_turn", "request_id": "r"}
    return recorded


def never(prompt):
    raise AssertionError("a model call was made")


def test_prices_are_required(tmp_path):
    with pytest.raises(SystemExit) as exit_:
        main(where(tmp_path), recorded=never)
    assert exit_.value.code == 2


def test_without_live_it_lists_the_eleven_calls_and_an_upper_bound_and_calls_nothing(
        tmp_path, capsys):
    assert main(PRICES + where(tmp_path), recorded=never) == 0
    out = capsys.readouterr().out
    assert "11 calls" in out and "no API call" in out
    for name in ("baseline", "tom", "tom-playbook"):
        assert name in out
    assert re.search(r"worst case.*\$0\.\d+", out, re.I)
    assert not (tmp_path / "probe").exists()


def test_live_makes_three_trader_calls_one_per_condition_then_one_crisis(tmp_path, capsys):
    seen = []
    assert main(PRICES + where(tmp_path) + ["--live"], recorded=fake(seen)) == 0
    traders, states = seen[:3], seen[3:]
    assert len(seen) == 11 and all("You are State" in s for s in states)
    assert all(t.startswith("You are focal_trader") for t in traders)
    assert '"opponent_model": null' in traders[0]            # baseline
    assert all('"predicted_report": "<' in t for t in traders[1:])   # tom, tom-playbook
    assert "DOMAIN PLAYBOOK" in traders[2] and "DOMAIN PLAYBOOK" not in traders[1]
    out = capsys.readouterr().out
    for line in ("baseline: end_turn", "tom: end_turn", "tom-playbook: end_turn"):
        assert line in out
    assert "crisis: complete" in out and "all valid: yes" in out


def test_each_trader_call_is_logged_with_its_condition_and_detail(tmp_path):
    main(PRICES + where(tmp_path) + ["--live"], recorded=fake())
    lines = [json.loads(l) for l in (tmp_path / "probe" / "setup-check-traders.jsonl")
             .read_text().splitlines()]
    assert [l["condition"] for l in lines] == ["baseline", "tom", "tom-playbook"]
    assert all(l["action_result"] == "valid" and "detail" in l for l in lines)


def test_the_crisis_goes_to_the_scratch_folder_not_the_real_one(tmp_path):
    main(PRICES + where(tmp_path) + ["--live"], recorded=fake())
    scratch = tmp_path / "probe" / "setup-check" / "crises"
    assert (scratch / "crisis-001.json").exists()
    assert not (tmp_path / "crises").exists()
    rows = list(csv.DictReader((tmp_path / "probe" / "setup-check" / "ledger.csv").open()))
    assert len(rows) == 1 and rows[0]["stage"] == "Crisis generation"


def test_a_refused_condition_is_reported_and_the_exit_is_nonzero(tmp_path, capsys):
    assert main(PRICES + where(tmp_path) + ["--live"],
                recorded=fake(refuse=("DOMAIN PLAYBOOK",))) == 3
    out = capsys.readouterr().out
    assert "tom-playbook: refusal" in out and "all valid: no" in out


def test_a_refused_state_prompt_marks_the_crisis_failed(tmp_path, capsys):
    assert main(PRICES + where(tmp_path) + ["--live"],
                recorded=fake(refuse=("You are State",))) == 3
    assert "crisis: failed" in capsys.readouterr().out


def test_live_without_a_key_makes_no_call(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert main(PRICES + where(tmp_path) + ["--live"]) == 1
    assert not (tmp_path / "probe").exists()


def test_earlier_probe_spend_in_nested_folders_counts_towards_the_stop(tmp_path, capsys):
    nested = tmp_path / "probe" / "crises" / "generation"
    nested.mkdir(parents=True)
    (nested / "old.jsonl").write_text(json.dumps({"input_tokens": 4000, "output_tokens": 800}) + "\n")
    code = main(["--input-usd-per-million", "1000", "--output-usd-per-million", "5000"]
                + where(tmp_path) + ["--live"], recorded=never)
    assert code == 3  # 8 USD already spent: the guard allows nothing
    assert "budget stop" in capsys.readouterr().out
