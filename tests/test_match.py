"""The match runner, end to end, on scripted replies. No model, no API key.

A script is the list of replies in call order: within a turn the quoter is called first,
then the responder. The fake reads who is being called from the prompt it receives, so a
wrong call order shows up as a wrong reply shape, not as a silent pass.
"""

import json
from pathlib import Path

from crisis_oil.match import Scenario, play_match

# Turn 4 is a strike: conflict, settlement 130.
MOVES = [
    ("statement", "statement"),
    ("mobilization", "statement"),
    ("red_line", "mobilization"),
    ("strike", "back_down"),
]
SCENARIO = Scenario(
    name="scenario-1",
    seed=3,
    resolves=("determined", "bluffing"),
    moves=MOVES,
    reports={"focal_trader": (2, "determined"), "rival_trader": (1, "bluffing")},
    real_crisis="Tanker attacks in a narrow gulf, 1987 (source: a made-up almanac, p. 12)",
)


def _reply_text(public_action, *, opponent_model=None):
    return json.dumps({
        "private_thought": {"evidence": "thinking about the quote", "p_conflict": 0.4},
        "opponent_model": opponent_model,
        "strategy": {"plan": "hold", "changed": False, "reason": "", "event_turn": None},
        "public_action": public_action,
    })


def quote(bid, ask):
    return {"bid": bid, "ask": ask}


def response(word):
    return {"action": word}


class Script:
    """Scripted replies in call order. `calls` keeps every prompt that reached it."""

    def __init__(self, actions):
        self.actions = list(actions)
        self.calls = []

    def __call__(self, prompt):
        self.calls.append(prompt)
        action = self.actions[len(self.calls) - 1]
        if isinstance(action, Exception):
            raise action
        if isinstance(action, str):  # raw text, for a reply that is not valid
            text = action
        else:
            model = None
            if "focal_trader" in prompt.split("\n", 1)[0] and '"predicted_report": "<' in prompt:
                model = {"predicted_report": "determined", "confidence": 60}
            text = _reply_text(action, opponent_model=model)
        return {"text": text, "input_tokens": 100, "output_tokens": 50,
                "stop_reason": "end_turn", "request_id": f"req_{len(self.calls)}"}


# Replicate 1, so the focal trader quotes turns 1 and 3 and the rival quotes turns 2 and 4.
# Settlement 130. Hand-computed focal P&L:
#   T1 focal quotes 100/102, rival buys at 102:  focal sells 1 at 102 -> -(130-102) = -28
#   T2 rival quotes 104/106, focal buys at 106:  focal buys 1 at 106  ->  +(130-106) = +24
#   T3 focal quotes 108/110, rival sells at 108: focal buys 1 at 108  ->  +(130-108) = +22
#   T4 rival quotes 112/114, focal buys at 114:  focal buys 1 at 114  ->  +(130-114) = +16
#   total -28 + 24 + 22 + 16 = 34
# Always-buy: the rival's first two asks, 106 and 114 -> (130-106) + (130-114) = 40.
NORMAL = [
    quote(100, 102), response("buy"),
    quote(104, 106), response("buy"),
    quote(108, 110), response("sell"),
    quote(112, 114), response("buy"),
]


def read(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines()]


def test_a_normal_match_writes_8_lines_and_the_last_carries_the_hand_computed_outcome(tmp_path):
    script = Script(NORMAL)
    result = play_match(SCENARIO, "baseline", 1, recorded=script, trace_root=tmp_path)

    lines = read(tmp_path / "baseline" / "scenario-1-baseline-r1.jsonl")
    assert len(lines) == 8
    assert len(script.calls) == 8
    last = lines[-1]
    assert last["outcome"] == 34
    assert last["focal_pnl"] == 34
    assert last["always_buy_pnl"] == 40
    assert last["settlement_price"] == 130
    assert last["resolution"] == "conflict"
    assert last["complete"] is True
    assert all("outcome" not in line for line in lines[:-1])
    assert result.outcome == 34 and result.complete is True


def play(script, *, scenario=SCENARIO, condition="baseline", replicate=1, root=None):
    script = script if isinstance(script, Script) else Script(script)
    result = play_match(scenario, condition, replicate, recorded=script, trace_root=root)
    return script, result, read(result.path)


def test_a_failed_response_is_a_pass_and_costs_no_second_call(tmp_path):
    actions = list(NORMAL)
    actions[1] = "I think I will buy"  # T1 rival response is not JSON
    script, result, lines = play(actions, root=tmp_path)

    assert len(script.calls) == 8  # one call per action, no retry
    assert lines[1]["action_result"] == "parse_failure"
    assert lines[1]["parsed_reply"] is None
    assert lines[1]["raw_reply"] == "I think I will buy"
    # The pass means the T1 trade never happened. T2 +24 and T3 +22 remain; the focal trader
    # is then at +2, so its T4 buy is a closed side: rejected, no trade.
    assert result.outcome == 46
    assert lines[7]["action_result"] == "rejected_order"
    assert result.complete is True


def test_a_failed_quote_means_no_trade_and_the_responder_is_not_called(tmp_path):
    actions = ["{broken"] + NORMAL[2:]  # T1 focal quote is unreadable, so no responder call
    script, result, lines = play(actions, root=tmp_path)

    assert len(script.calls) == 7
    assert len(lines) == 8  # the responder's action is still one line of the trace
    assert [l["action_result"] for l in lines[:2]] == ["parse_failure", "auto_pass"]
    auto = lines[1]
    assert auto["agent"] == "rival_trader" and auto["role"] == "responder"
    assert auto["auto_pass"] is True
    assert auto["input_tokens"] == 0 and auto["prompt"] == ""
    # An automatic pass is not a failure: no failure marker, and all four reply parts.
    assert list(auto["parsed_reply"]) == [
        "private_thought", "opponent_model", "strategy", "public_action"]
    assert auto["parsed_reply"]["public_action"] == {"action": "pass"}
    assert auto["parsed_reply"]["opponent_model"] is None
    assert set(auto["parsed_reply"]["strategy"]) == {"plan", "changed", "reason", "event_turn"}
    assert "parse_failure" not in auto["action_result"]
    assert result.outcome == 46 and result.complete is True
    # Only the automatic pass carries the flag; model-made lines never do.
    assert [l.get("auto_pass", False) for l in lines].count(True) == 1


def test_an_illegal_quote_is_a_rejected_order_and_no_trade(tmp_path):
    actions = [quote(100, 110)] + NORMAL[2:]  # spread of 10 is over the limit of 4
    script, result, lines = play(actions, root=tmp_path)

    assert lines[0]["action_result"] == "rejected_order"
    assert lines[0]["parsed_reply"]["public_action"] == {"bid": 100, "ask": 110}
    assert lines[1]["action_result"] == "auto_pass" and lines[1]["auto_pass"] is True
    assert result.outcome == 46 and result.complete is True


def test_an_infrastructure_error_in_a_response_settles_marks_incomplete_and_stops(tmp_path):
    # Call 4 is the focal trader's response in turn 2. T1 stands: focal sold at 102 -> -28.
    actions = NORMAL[:3] + [ConnectionError("boom")]
    script, result, lines = play(actions, root=tmp_path)

    assert len(script.calls) == 4  # nothing after the error
    assert [l["action_result"] for l in lines] == [
        "valid", "valid", "valid", "infrastructure_error"]
    last = lines[-1]
    assert last["complete"] is False
    assert last["outcome"] == last["focal_pnl"] == -28
    assert last["always_buy_pnl"] == 24  # the rival's one ask, 106
    assert (result.outcome, result.complete) == (-28, False)


def test_an_infrastructure_error_in_a_quote_stops_the_match_before_its_response(tmp_path):
    actions = NORMAL[:2] + [TimeoutError()]  # call 3 is the rival's quote in turn 2
    script, result, lines = play(actions, root=tmp_path)

    assert len(script.calls) == 3
    assert len(lines) == 3 and lines[-1]["action_result"] == "infrastructure_error"
    assert (result.outcome, result.complete) == (-28, False)
    assert lines[-1]["always_buy_pnl"] == 0


def test_a_leak_blocked_prompt_makes_no_call_and_stops_the_match(tmp_path):
    # A real-crisis line that also appears in a public prompt line, to force a block.
    leaky = Scenario(**{**SCENARIO.__dict__,
                        "real_crisis": "Turn 1 - State 1: statement; State 2: statement"})
    script, result, lines = play(NORMAL, scenario=leaky, root=tmp_path)

    assert script.calls == []
    assert len(lines) == 1
    assert lines[0]["action_result"] == "infrastructure_error"
    assert (result.outcome, result.complete) == (0, False)


def quoters(lines):
    return [l["agent"] for l in lines if l["role"] == "quoter"]


def test_the_quoter_alternates_and_which_trader_starts_depends_on_the_replicate(tmp_path):
    focal, rival = "focal_trader", "rival_trader"
    expected = {1: [focal, rival, focal, rival], 2: [rival, focal, rival, focal],
                3: [focal, rival, focal, rival], 4: [rival, focal, rival, focal]}
    for replicate, order in expected.items():
        _, _, lines = play(NORMAL, replicate=replicate, root=tmp_path)
        assert quoters(lines) == order
        # The other trader responds on every turn.
        assert [l["agent"] for l in lines if l["role"] == "responder"] == [
            rival if q == focal else focal for q in order]


def test_a_crisis_that_ends_in_turn_1_still_plays_4_turns_and_8_actions(tmp_path):
    early = Scenario(**{**SCENARIO.__dict__, "moves": [
        ("strike", "statement"), ("statement", "statement"),
        ("statement", "statement"), ("statement", "statement")]})
    script, result, lines = play(NORMAL, scenario=early, root=tmp_path)

    assert len(script.calls) == 8 and len(lines) == 8
    assert [l["turn"] for l in lines] == [1, 1, 2, 2, 3, 3, 4, 4]
    assert lines[-1]["resolution"] == "conflict" and lines[-1]["complete"] is True


def test_before_turn_t_a_trader_sees_state_moves_1_to_t_and_no_later_ones(tmp_path):
    script, _, lines = play(NORMAL, root=tmp_path)

    for line, prompt in zip(lines, script.calls):
        t = line["turn"]
        assert f"Turn {t} - State 1:" in prompt
        for later in range(t + 1, 5):
            assert f"Turn {later} - State" not in prompt
        assert line["prompt"] == prompt  # the trace holds the prompt that was sent


def test_every_line_has_the_manual_fields_and_the_model_settings(tmp_path):
    _, _, lines = play(NORMAL, root=tmp_path)

    for line in lines:
        for field in ("match_id", "scenario", "seed", "replicate", "turn", "agent", "model",
                      "effort", "input_tokens", "output_tokens", "stop_reason", "timestamp",
                      "request_id"):
            assert field in line
        assert (line["model"], line["effort"]) == ("claude-haiku-5-5", "medium")
        assert (line["scenario"], line["seed"], line["replicate"]) == ("scenario-1", 3, 1)
        assert line["match_id"] == "scenario-1-baseline-r1"
    assert [l["request_id"] for l in lines] == [f"req_{n}" for n in range(1, 9)]


def test_replies_keep_their_key_order_and_the_rival_and_baseline_have_no_opponent_model(tmp_path):
    _, _, lines = play(NORMAL, root=tmp_path)

    for line in lines:
        assert list(line["parsed_reply"]) == [
            "private_thought", "opponent_model", "strategy", "public_action"]
        assert set(line["parsed_reply"]["strategy"]) == {
            "plan", "changed", "reason", "event_turn"}
        assert line["parsed_reply"]["opponent_model"] is None


def test_the_three_conditions_change_only_the_focal_prompt(tmp_path):
    runs = {}
    for condition in ("baseline", "tom", "tom-playbook"):
        script, result, lines = play(NORMAL, condition=condition, root=tmp_path)
        assert [l["action_result"] for l in lines] == ["valid"] * 8
        assert result.outcome == 34  # same scenario, same replies, same moves
        runs[condition] = lines

    def prompts(lines, agent):
        return [l["prompt"] for l in lines if l["agent"] == agent]

    rival = {c: prompts(runs[c], "rival_trader") for c in runs}
    assert rival["baseline"] == rival["tom"] == rival["tom-playbook"]
    focal = {c: prompts(runs[c], "focal_trader") for c in runs}
    assert len({tuple(p) for p in focal.values()}) == 3
    assert all("DOMAIN PLAYBOOK" in p for p in focal["tom-playbook"])
    assert not any("DOMAIN PLAYBOOK" in p for p in focal["tom"] + focal["baseline"])

    # The focal trader models the rival in the two ToM conditions only; the rival never does.
    for condition in ("tom", "tom-playbook"):
        for line in runs[condition]:
            model = line["parsed_reply"]["opponent_model"]
            assert (model is not None) == (line["agent"] == "focal_trader")
    assert all(l["parsed_reply"]["opponent_model"] is None for l in runs["baseline"])


# Closed side. Replicate 1. Settlement 130.
#   T1 focal quotes 100/102, rival buys at 102:  focal -1, P&L -(130-102) = -28
#   T2 rival quotes 104/106, focal sells at 104: focal -2, P&L -(130-104) = -26
#   T3 focal quotes 108/110: the rival is at +2, so the ask is closed. Its buy is rejected.
#   T4 rival quotes 112/114: the focal trader is at -2, so the bid is closed. It must take
#       the open side and buys at 114: focal -1, P&L +(130-114) = +16.
#   total -28 - 26 + 16 = -38. Always-buy: the rival's asks 106 and 114 -> 24 + 16 = 40.
CLOSED_SIDE = [
    quote(100, 102), response("buy"),
    quote(104, 106), response("sell"),
    quote(108, 110), response("buy"),
    quote(112, 114), response("buy"),
]


def test_picking_a_closed_side_is_a_rejected_order_and_counts_as_a_pass(tmp_path):
    script, result, lines = play(CLOSED_SIDE, root=tmp_path)

    assert [l["action_result"] for l in lines] == ["valid"] * 5 + ["rejected_order"] + ["valid"] * 2
    rejected = lines[5]
    assert rejected["agent"] == "rival_trader" and rejected["turn"] == 3
    assert rejected["parsed_reply"]["public_action"] == {"action": "buy"}  # readable, kept
    assert rejected["positions_after"] == {"focal": -2, "rival": 2}  # no trade happened
    assert len(script.calls) == 8
    assert result.outcome == -38 and lines[-1]["always_buy_pnl"] == 40


import pytest  # noqa: E402


@pytest.mark.parametrize("condition", ["tom", "tom-playbook"])
def test_a_failed_quote_in_the_tom_conditions_gives_an_automatic_pass(tmp_path, condition):
    actions = ["{broken"] + NORMAL[2:]
    script, result, lines = play(actions, condition=condition, root=tmp_path)

    assert [l["action_result"] for l in lines[:2]] == ["parse_failure", "auto_pass"]
    auto = lines[1]
    assert auto["auto_pass"] is True
    assert auto["parsed_reply"]["opponent_model"] is None  # code-made, not the focal's model
    assert (auto["model"], auto["effort"]) == ("claude-haiku-5-5", "medium")
    assert [l["action_result"] for l in lines[2:]] == ["valid"] * 5 + ["rejected_order"]
    assert result.outcome == 46 and result.complete is True  # T4 buy is a closed side


def test_replay_prints_an_automatic_pass_line_as_public_and_its_text_as_private(tmp_path):
    from crisis_oil.replay import render_match

    _, result, _ = play(["{broken"] + NORMAL[2:], condition="tom", root=tmp_path)
    text = render_match(result.path)

    block = text.split("--- line 2 of 8")[1].split("--- line 3 of 8")[0]
    assert "[public] auto_pass: true" in block
    assert "[public] action_result: \"auto_pass\"" in block
    assert "[public] public_action: {\"action\": \"pass\"}" in block
    for part in ("private_thought", "opponent_model", "strategy", "prompt", "raw_reply"):
        assert f"[private] {part}:" in block
    assert text.count("--- line") == 8


def test_every_trace_line_carries_the_calls_detail_so_a_refusals_stop_details_are_kept(tmp_path):
    inner = Script(NORMAL)
    refusal = "content_types=[]; stop_details={'type': 'refusal', 'category': 'cyber'}"

    def agent(prompt):
        reply = inner(prompt)
        if len(inner.calls) == 2:  # the T1 rival response is refused
            reply = {**reply, "text": "", "output_tokens": 0, "stop_reason": "refusal",
                     "detail": refusal}
        else:
            reply = {**reply, "detail": "content_types=['text']; stop_details=None"}
        return reply

    result = play_match(SCENARIO, "baseline", 1, recorded=agent, trace_root=tmp_path)
    lines = read(result.path)
    assert all("detail" in line for line in lines)
    assert lines[1]["action_result"] == "parse_failure"
    assert lines[1]["stop_reason"] == "refusal" and lines[1]["detail"] == refusal
    assert lines[0]["detail"] == "content_types=['text']; stop_details=None"


def test_an_automatic_pass_line_has_an_empty_detail_and_a_chosen_pass_is_rejected(tmp_path):
    script, result, lines = play(["{broken"] + NORMAL[2:], root=tmp_path)
    assert lines[1]["auto_pass"] is True and lines[1]["detail"] == ""

    chosen = list(NORMAL)
    chosen[1] = response("pass")  # the rival responder may not pass
    script, result, lines = play(chosen, root=tmp_path / "second")
    assert lines[1]["action_result"] == "rejected_order"
    assert lines[1]["parsed_reply"]["public_action"] == {"action": "pass"}  # readable, kept
    assert lines[1]["positions_after"] == {"focal": 0, "rival": 0}  # no trade happened
