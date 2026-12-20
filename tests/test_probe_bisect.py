"""Bisection of the trader prompt: one call per request, one section removed at a time."""

import json

import pytest

from crisis_oil.probe_bisect import SECTION_NAMES, main, split_sections, trader_prompt


def test_the_prompt_splits_into_its_sections_and_rejoins_exactly():
    prompt = trader_prompt()
    sections = split_sections(prompt)
    assert [name for name, _ in sections] == list(SECTION_NAMES)
    assert "".join(text for _, text in sections) == prompt
    by_name = dict(sections)
    assert by_name["framing"].startswith("You are rival_trader")
    assert by_name["states and resolve"].startswith("STATES AND RESOLVE")
    assert by_name["how the dispute ends"].startswith("HOW THE DISPUTE ENDS")
    assert by_name["the report"].startswith("YOUR PRIVATE REPORT")
    assert by_name["market rules"].startswith("MARKET RULES")
    assert by_name["reply format"].startswith("REPLY FORMAT")


def test_the_six_asked_for_sections_are_all_probed_and_the_rest_of_the_prompt_too():
    assert set(SECTION_NAMES) >= {"framing", "states and resolve", "how the dispute ends",
                                  "the report", "market rules", "reply format"}
    assert len(SECTION_NAMES) == 9  # the three others: moves so far, market state, task


def refuses_when(*needles_present):
    """A fake model that refuses while every needle is still in the prompt."""
    seen = []

    def recorded(prompt):
        seen.append(prompt)
        refused = all(n in prompt for n in needles_present)
        return {"text": "" if refused else "{}", "input_tokens": 1000,
                "output_tokens": 0 if refused else 3,
                "stop_reason": "refusal" if refused else "end_turn", "request_id": "r"}
    recorded.seen = seen
    return recorded


def never(prompt):
    raise AssertionError("a model call was made")


def test_without_live_it_lists_the_requests_and_makes_no_call(tmp_path, capsys):
    log = tmp_path / "bisect.jsonl"
    assert main(["--log", str(log)], recorded=never) == 0
    out = capsys.readouterr().out
    assert f"{len(SECTION_NAMES) + 1} calls" in out and "no API call" in out
    for name in SECTION_NAMES:
        assert name in out
    assert not log.exists()


def test_live_makes_one_call_per_request_each_missing_exactly_one_section(tmp_path, capsys):
    log = tmp_path / "bisect.jsonl"
    fake = refuses_when("MARKET RULES")
    assert main(["--live", "--log", str(log)], recorded=fake) == 0
    full = trader_prompt()
    assert len(fake.seen) == len(SECTION_NAMES) + 1
    assert fake.seen[0] == full  # the control: nothing removed
    sections = dict(split_sections(full))
    for name, prompt in zip(SECTION_NAMES, fake.seen[1:]):
        assert prompt == full.replace(sections[name], "", 1), name
    lines = [json.loads(l) for l in log.read_text().splitlines()]
    assert [l["removed"] for l in lines] == [None, *SECTION_NAMES]
    assert all("detail" in l and "stop_reason" in l and "output_tokens" in l for l in lines)


def test_the_summary_names_the_sections_whose_removal_stopped_the_refusal(tmp_path, capsys):
    main(["--live", "--log", str(tmp_path / "b.jsonl")], recorded=refuses_when("MARKET RULES"))
    out = capsys.readouterr().out
    assert "control (nothing removed): refusal" in out
    assert "removal stopped the refusal: market rules" in out


def test_when_no_removal_helps_the_summary_says_so(tmp_path, capsys):
    main(["--live", "--log", str(tmp_path / "b.jsonl")], recorded=refuses_when())
    assert "removal stopped the refusal: none" in capsys.readouterr().out


def test_when_the_control_is_not_refused_the_summary_says_there_is_nothing_to_bisect(
        tmp_path, capsys):
    def answers(prompt):
        return {"text": "{}", "input_tokens": 1, "output_tokens": 1,
                "stop_reason": "end_turn", "request_id": "r"}
    main(["--live", "--log", str(tmp_path / "b.jsonl")], recorded=answers)
    assert "control was not refused" in capsys.readouterr().out


def test_live_without_a_key_makes_no_call(monkeypatch, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert main(["--live", "--log", str(tmp_path / "b.jsonl")]) == 1
