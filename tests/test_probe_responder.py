"""The responder probes: a refusal-rate probe (four responder prompts) and a bisection of the
responder's task section. Fake replies only; no key, no call, no cost."""

import json

import pytest

from crisis_oil import probe_responder_bisect, probe_responder_rate
from crisis_oil.probe_responder_bisect import responder_prompt, variants
from crisis_oil.probe_responder_rate import PROMPT_NAMES, prompts

PRICES = ["--input-usd-per-million", "0.10", "--output-usd-per-million", "0.50"]


def where(tmp_path):
    return ["--log", str(tmp_path / "probe" / "log.jsonl"),
            "--probe-root", str(tmp_path / "probe"), "--archive-root", str(tmp_path / "archive"),
            "--crisis-root", str(tmp_path / "crises"), "--matches-root", str(tmp_path / "m")]


def good(prompt, word="buy"):
    model = ({"predicted_report": "bluffing", "confidence": 60}
             if '"predicted_report": "<' in prompt else None)
    return json.dumps({
        "private_thought": {"evidence": "weighing it", "p_conflict": 0.4},
        "opponent_model": model,
        "strategy": {"plan": "hold", "changed": False, "reason": "", "event_turn": None},
        "public_action": {"action": word}})


def reply(prompt, *, refuse=False, word="buy"):
    if refuse:
        return {"text": "", "input_tokens": 1300, "output_tokens": 0, "stop_reason": "refusal",
                "request_id": "r", "detail": "content_types=[]; stop_details={'category': 'x'}"}
    return {"text": good(prompt, word), "input_tokens": 1300, "output_tokens": 250,
            "stop_reason": "end_turn", "request_id": "r",
            "detail": "content_types=['text']; stop_details=None"}


# ---- the rate probe -------------------------------------------------------------------

def test_the_four_prompts_are_three_focal_responders_and_the_rival_responder():
    assert list(PROMPT_NAMES) == ["baseline focal responder", "tom focal responder",
                                  "tom-playbook focal responder", "rival responder"]
    built = prompts()
    assert list(built) == list(PROMPT_NAMES)
    assert len(set(built.values())) == 4
    for text in built.values():
        assert "The other trader quoted bid 98 and ask 102." in text
        assert "Choose buy or sell." in text  # the responder task, not the quoter's
        assert "Post a quote" not in text
    assert '"predicted_report": "<' not in built["baseline focal responder"]
    assert '"predicted_report": "<' in built["tom focal responder"]
    assert "DOMAIN PLAYBOOK" in built["tom-playbook focal responder"]
    assert "You are rival_trader" in built["rival responder"]
    # the rival's prompt never holds the focal trader's report
    assert "State 1 is bluffing" not in built["rival responder"]


def test_a_dry_run_says_what_it_would_do_and_makes_no_call(tmp_path, capsys):
    def never(prompt):
        raise AssertionError("a dry run must not call")

    code = probe_responder_rate.main(PRICES + where(tmp_path), recorded=never)
    out = capsys.readouterr().out
    assert code == 0
    assert "20 calls" in out and "dry run" in out
    assert not (tmp_path / "probe" / "log.jsonl").exists()


def test_without_a_key_a_live_run_stops_before_any_call(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert probe_responder_rate.main(PRICES + where(tmp_path) + ["--live"]) == 1
    assert "ANTHROPIC_API_KEY is not set" in capsys.readouterr().err


def test_the_rate_probe_counts_refusals_and_valid_replies_per_prompt_and_logs_the_detail(
        tmp_path, capsys):
    def agent(prompt):  # the rival responder is refused every time
        return reply(prompt, refuse="You are rival_trader" in prompt)

    code = probe_responder_rate.main(PRICES + where(tmp_path) + ["--live"], recorded=agent)
    out = capsys.readouterr().out
    assert code == 0
    assert "rival responder: 5 of 5 refused, 0 of 5 valid" in out
    assert "baseline focal responder: 0 of 5 refused, 5 of 5 valid" in out
    assert "tom-playbook focal responder: 0 of 5 refused, 5 of 5 valid" in out
    assert "total: 5 of 20 refused, 15 of 20 valid" in out
    lines = [json.loads(x) for x in (tmp_path / "probe" / "log.jsonl").read_text().splitlines()]
    assert len(lines) == 20
    assert [l["prompt"] for l in lines[:4]] == list(PROMPT_NAMES)  # interleaved
    refused = [l for l in lines if l["stop_reason"] == "refusal"]
    assert len(refused) == 5 and all("category" in l["detail"] for l in refused)
    assert all(l["detail"] for l in lines) and all(l["thinking"] == {"type": "disabled"}
                                                   for l in lines)


def test_the_rate_probe_reports_which_word_the_responders_chose(tmp_path, capsys):
    def agent(prompt):
        return reply(prompt, word="pass" if "You are rival_trader" in prompt else "sell")

    probe_responder_rate.main(PRICES + where(tmp_path) + ["--live"], recorded=agent)
    out = capsys.readouterr().out
    assert "rival responder: 0 of 5 refused, 0 of 5 valid" in out  # a chosen pass is rejected
    assert "words chosen: sell 15, pass 5" in out


# ---- the bisection --------------------------------------------------------------------

def test_the_bisection_removes_each_section_and_each_piece_of_the_task_one_at_a_time():
    full = responder_prompt()
    names = [name for name, _ in variants(full)]
    assert names[0] is None  # the control
    assert names[1:10] == ["framing", "states and resolve", "how the dispute ends",
                           "the report", "public state moves", "market rules",
                           "state of the market", "task", "reply format"]
    assert names[10:] == ["task: the quote it answers", "task: the closed-side notice",
                          "task: the choose line"]
    texts = dict(variants(full))
    assert texts[None] == full
    assert "Choose buy or sell." not in texts["task: the choose line"]
    assert "The other trader quoted bid" not in texts["task: the quote it answers"]
    # the notice also sits in the market rules; only the task's copy is cut
    assert texts["task: the closed-side notice"].count("No side is closed.") == \
        full.count("No side is closed.") - 1
    assert "YOUR TASK THIS TURN" in texts["task: the choose line"]  # only the piece is cut
    assert "YOUR TASK THIS TURN" not in texts["task"]


def test_the_bisection_names_the_removals_that_stop_the_refusals(tmp_path, capsys):
    def agent(prompt):  # refuses whenever the choose line is present
        return reply(prompt, refuse="Choose buy or sell." in prompt)

    code = probe_responder_bisect.main(["--reps", "2", "--log", str(tmp_path / "b.jsonl"),
                                        "--live"], recorded=agent)
    out = capsys.readouterr().out
    assert code == 0
    assert "control (nothing removed): 2 of 2 refused" in out
    assert "removal stopped every refusal: task, task: the choose line" in out
    lines = [json.loads(x) for x in (tmp_path / "b.jsonl").read_text().splitlines()]
    assert len(lines) == 13 * 2
    assert all("detail" in l and l["prompt"] for l in lines)


def test_the_bisection_has_nothing_to_find_when_the_control_is_answered(tmp_path, capsys):
    code = probe_responder_bisect.main(
        ["--reps", "1", "--log", str(tmp_path / "b.jsonl"), "--live"],
        recorded=lambda prompt: reply(prompt))
    assert code == 0
    assert "the control was not refused every time" in capsys.readouterr().out


def test_the_bisection_dry_run_lists_the_calls_and_makes_none(tmp_path, capsys):
    def never(prompt):
        raise AssertionError("a dry run must not call")

    assert probe_responder_bisect.main(["--reps", "3", "--log", str(tmp_path / "b.jsonl")],
                                       recorded=never) == 0
    out = capsys.readouterr().out
    assert "39 calls" in out and "dry run" in out


def test_the_spent_so_far_counts_the_pilot_matches_under_matches_pilot(tmp_path, capsys):
    pilot = tmp_path / "m" / "pilot" / "baseline"
    pilot.mkdir(parents=True)
    (pilot / "x.jsonl").write_text(json.dumps({"input_tokens": 1_000_000, "output_tokens": 0})
                                   + "\n")
    probe_responder_rate.main(PRICES + where(tmp_path))
    assert "Spent so far: $0.1000" in capsys.readouterr().out
