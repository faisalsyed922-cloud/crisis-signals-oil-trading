import json
import logging

import pytest

from crisis_oil.agent import AgentCall
from crisis_oil.replies import classify_reply, parse_rate


def _reply(action, *, opponent_model=None, thought=None, strategy=None, order=None):
    parts = {
        "private_thought": {"text": "thinking", "p_conflict": 0.4} if thought is None else thought,
        "opponent_model": opponent_model,
        "strategy": {"plan": "hold", "changed": False, "reason": "", "event_turn": None}
        if strategy is None else strategy,
        "public_action": action,
    }
    keys = order or list(parts)
    return json.dumps({k: parts[k] for k in keys})


def _call(text, stop_reason="end_turn", error=None):
    return AgentCall(text, 100, 50, stop_reason, "req_1", error=error)


QUOTE = {"bid": 100, "ask": 102}
TOM = {"predicted_report": "determined", "confidence": 70}


def test_a_readable_legal_quote_is_valid():
    result = classify_reply(_call(_reply(QUOTE)), "quoter")
    assert result.status == "valid"
    assert result.action == {"bid": 100, "ask": 102}
    assert result.parsed["private_thought"]["p_conflict"] == 0.4


@pytest.mark.parametrize("word", ["buy", "sell"])
def test_a_readable_legal_response_is_valid(word):
    result = classify_reply(_call(_reply({"action": word})), "responder")
    assert (result.status, result.action) == ("valid", word)


def test_a_responder_must_trade_so_passing_is_a_rejected_order_and_counts_as_a_pass():
    result = classify_reply(_call(_reply({"action": "pass"})), "responder")
    assert (result.status, result.action) == ("rejected_order", "pass")
    assert result.reason == "pass_not_allowed"
    assert result.parsed is not None  # readable, so it counts as parsed


@pytest.mark.parametrize("closed, word", [(("ask",), "sell"), (("bid",), "buy")])
def test_with_one_side_closed_the_responder_must_take_the_open_side(closed, word):
    result = classify_reply(_call(_reply({"action": word})), "responder", closed_sides=closed)
    assert (result.status, result.action) == ("valid", word)
    passed = classify_reply(_call(_reply({"action": "pass"})), "responder", closed_sides=closed)
    assert (passed.status, passed.reason) == ("rejected_order", "pass_not_allowed")


def test_wrong_key_order_is_a_parse_failure():
    order = ["private_thought", "strategy", "opponent_model", "public_action"]
    result = classify_reply(_call(_reply(QUOTE, order=order)), "quoter")
    assert result.status == "parse_failure"


def test_action_before_the_reasons_is_a_parse_failure():
    order = ["public_action", "private_thought", "opponent_model", "strategy"]
    assert classify_reply(_call(_reply(QUOTE, order=order)), "quoter").status == "parse_failure"


def test_a_missing_part_is_a_parse_failure():
    text = json.dumps({"private_thought": {"text": "t", "p_conflict": 0.5}, "public_action": QUOTE})
    assert classify_reply(_call(text), "quoter").status == "parse_failure"


@pytest.mark.parametrize(
    "text, stop_reason",
    [
        ('{"private_thought": {"text": "cut off mid', "max_tokens"),  # cut
        ("", "refusal"),                                              # refused
        ("I cannot help with that.", "end_turn"),                      # unreadable
        ("[1, 2, 3]", "end_turn"),                                     # not an object
    ],
)
def test_cut_refused_or_unreadable_replies_are_parse_failures(text, stop_reason):
    result = classify_reply(_call(text, stop_reason), "quoter")
    assert result.status == "parse_failure"
    assert result.action == "no_trade"


def test_a_complete_reply_with_stop_reason_max_tokens_is_still_a_cut():
    assert classify_reply(_call(_reply(QUOTE), "max_tokens"), "quoter").status == "parse_failure"


def test_a_refusal_stop_reason_is_a_parse_failure_even_with_valid_text():
    assert classify_reply(_call(_reply(QUOTE), "refusal"), "quoter").status == "parse_failure"


@pytest.mark.parametrize(
    "thought",
    [
        {"text": "t"},                         # no p_conflict
        {"text": "t", "p_conflict": "0.4"},    # not numeric
        {"text": "t", "p_conflict": True},     # a bool is not a number here
        {"text": "t", "p_conflict": 1.2},      # outside 0 to 1
        {"text": "t", "p_conflict": -0.1},
        "just text",                           # not an object
    ],
)
def test_p_conflict_must_be_a_number_from_0_to_1(thought):
    assert classify_reply(_call(_reply(QUOTE, thought=thought)), "quoter").status == "parse_failure"


@pytest.mark.parametrize(
    "strategy",
    [
        {"plan": "p", "changed": False, "reason": ""},                          # no event_turn
        {"plan": "p", "changed": "no", "reason": "", "event_turn": None},       # changed not bool
        {"plan": "p", "changed": True, "reason": "r", "event_turn": "two"},     # event_turn bad
        {"changed": False, "reason": "", "event_turn": None},                   # no plan
        None,
    ],
)
def test_strategy_needs_plan_changed_reason_and_event_turn(strategy):
    text = json.dumps({
        "private_thought": {"text": "t", "p_conflict": 0.5},
        "opponent_model": None,
        "strategy": strategy,
        "public_action": QUOTE,
    })
    assert classify_reply(_call(text), "quoter").status == "parse_failure"


def test_a_changed_strategy_may_name_an_earlier_turn():
    strategy = {"plan": "p", "changed": True, "reason": "a strike", "event_turn": 2}
    assert classify_reply(_call(_reply(QUOTE, strategy=strategy)), "quoter").status == "valid"


def test_the_baseline_and_rival_must_send_a_null_opponent_model():
    assert classify_reply(_call(_reply(QUOTE, opponent_model=TOM)), "quoter").status == "parse_failure"


def test_a_tom_focal_trader_must_send_a_predicted_report_and_confidence():
    ok = classify_reply(_call(_reply(QUOTE, opponent_model=TOM)), "quoter", expects_opponent_model=True)
    assert ok.status == "valid"
    for bad in (None, {"predicted_report": "determined"}, {"confidence": 70},
                {"predicted_report": "unsure", "confidence": 70},
                {"predicted_report": "bluffing", "confidence": 101},
                {"predicted_report": "bluffing", "confidence": -1},
                {"predicted_report": "bluffing", "confidence": "70"}):
        result = classify_reply(_call(_reply(QUOTE, opponent_model=bad)), "quoter", expects_opponent_model=True)
        assert result.status == "parse_failure", bad


@pytest.mark.parametrize("action", [{"bid": 100}, {"ask": 102}, {"action": "buy"}, "buy", None])
def test_a_quote_with_the_wrong_shape_is_a_parse_failure(action):
    assert classify_reply(_call(_reply(action)), "quoter").status == "parse_failure"


@pytest.mark.parametrize("action", [{"action": "hold"}, {"bid": 100, "ask": 102}, "buy", {}])
def test_a_response_with_the_wrong_shape_is_a_parse_failure(action):
    result = classify_reply(_call(_reply(action)), "responder")
    assert (result.status, result.action) == ("parse_failure", "pass")


@pytest.mark.parametrize(
    "bid, ask",
    [(84, 88), (100, 100), (100, 105), (100.5, 102), (127, 131)],
)
def test_a_readable_illegal_quote_is_a_rejected_order_and_no_trade(bid, ask):
    result = classify_reply(_call(_reply({"bid": bid, "ask": ask})), "quoter")
    assert (result.status, result.action) == ("rejected_order", "no_trade")
    assert result.parsed is not None  # it was readable, so the parsed reply is kept


def test_choosing_a_closed_side_is_a_rejected_order_and_a_pass():
    result = classify_reply(_call(_reply({"action": "buy"})), "responder", closed_sides=("ask",))
    assert (result.status, result.action) == ("rejected_order", "pass")
    open_side = classify_reply(_call(_reply({"action": "sell"})), "responder", closed_sides=("ask",))
    assert (open_side.status, open_side.action) == ("valid", "sell")


def test_a_crash_is_an_infrastructure_error_with_the_role_default_action():
    quoter = classify_reply(_call("", "", error="ConnectionError"), "quoter")
    responder = classify_reply(_call("", "", error="ConnectionError"), "responder")
    assert (quoter.status, quoter.action, quoter.reason) == ("infrastructure_error", "no_trade", "ConnectionError")
    assert (responder.status, responder.action) == ("infrastructure_error", "pass")


def test_a_blocked_or_budget_stopped_call_is_an_infrastructure_error():
    for reason in ("leak_check_blocked", "budget_stop"):
        result = classify_reply(None, "quoter", infrastructure_reason=reason)
        assert (result.status, result.reason) == ("infrastructure_error", reason)


def test_parse_rate_counts_infrastructure_errors_as_invalid_and_reports_them_apart():
    statuses = ["valid", "valid", "rejected_order", "parse_failure", "infrastructure_error"]
    summary = parse_rate(statuses)
    assert summary == {
        "attempted": 5,
        "valid": 2,
        "rejected_order": 1,
        "parse_failure": 1,
        "infrastructure_error": 1,
        "auto_pass": 0,
        "parse_rate": 3 / 5,                 # readable replies over every attempted action
        "parse_rate_model_only": 3 / 4,      # the same without infrastructure errors
    }


def test_parse_rate_of_nothing_is_none():
    assert parse_rate([])["parse_rate"] is None


FENCED = "```json\n" + _reply(QUOTE) + "\n```"
CHATTY = "Here is my reply:\n" + _reply(QUOTE) + "\nHope that helps."


def test_a_strictly_parsed_reply_is_marked_strict_and_logs_nothing(caplog):
    with caplog.at_level(logging.DEBUG, logger="crisis_oil.replies"):
        result = classify_reply(_call(_reply(QUOTE)), "quoter")
    assert (result.status, result.parser) == ("valid", "strict")
    assert caplog.records == []


@pytest.mark.parametrize("text", [FENCED, CHATTY, "```\n" + _reply(QUOTE) + "\n```"])
def test_the_fallback_reads_a_fenced_or_chatty_reply_and_says_so(text, caplog):
    with caplog.at_level(logging.INFO, logger="crisis_oil.replies"):
        result = classify_reply(_call(text), "quoter")
    assert (result.status, result.parser) == ("valid", "fallback")
    assert result.action == {"bid": 100, "ask": 102}
    assert [r.getMessage() for r in caplog.records] == ["fallback parser used"]


def test_the_log_line_never_carries_the_reply_text(caplog):
    with caplog.at_level(logging.DEBUG, logger="crisis_oil.replies"):
        classify_reply(_call(FENCED), "quoter")
    assert "thinking" not in caplog.text and "private_thought" not in caplog.text


def test_the_fallback_still_enforces_key_order_and_shape():
    order = ["private_thought", "strategy", "opponent_model", "public_action"]
    bad = "```json\n" + _reply(QUOTE, order=order) + "\n```"
    assert classify_reply(_call(bad), "quoter").status == "parse_failure"


def test_the_fallback_does_not_rescue_a_cut_or_refused_reply():
    for stop in ("max_tokens", "refusal"):
        assert classify_reply(_call(FENCED, stop), "quoter").status == "parse_failure"


@pytest.mark.parametrize("text", ["I cannot help with that.", "```json\n{\"private_thought\": {\"text\": \"cut", "[1, 2, 3]"])
def test_text_with_no_complete_json_object_is_still_a_parse_failure(text):
    result = classify_reply(_call(text), "quoter")
    assert (result.status, result.parser) == ("parse_failure", None)


def test_a_rejected_order_is_a_successfully_parsed_reply_not_a_parse_failure():
    result = classify_reply(_call(_reply({"bid": 100, "ask": 110})), "quoter")
    assert result.status == "rejected_order" and result.parser == "strict"
    counts = parse_rate([result.status])
    assert (counts["parse_failure"], counts["parse_rate"]) == (0, 1.0)


def test_automatic_passes_count_as_valid_records_and_are_also_reported_apart():
    # Three valid, one parse failure, one rejected order (readable), one infrastructure
    # error, and two automatic passes (valid records written by code).
    statuses = ["valid"] * 3 + ["parse_failure", "rejected_order", "infrastructure_error"] \
        + ["auto_pass"] * 2
    summary = parse_rate(statuses)
    assert summary["auto_pass"] == 2
    assert summary["attempted"] == 8  # every nonblank action line
    assert summary["parse_rate"] == (3 + 1 + 2) / 8  # valid + rejected + automatic passes
    assert summary["parse_rate_model_only"] == (3 + 1 + 2) / 7  # without the infra error
