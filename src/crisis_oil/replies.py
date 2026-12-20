"""Reply parser and the failure rule.

Three failure kinds, kept apart:
- parse_failure: cut, refused or unreadable reply (including a wrong shape or key order).
- rejected_order: a readable reply whose order the trading rules do not allow.
- infrastructure_error: crash, service fault, leak-check block or budget stop.

Failure rule: a failed quote means no trade that turn ("no_trade"); a failed response or
rejected order means a pass. Nothing here ever triggers a second call.
"""

import json
import logging
from dataclasses import dataclass

from crisis_oil.crisis import STATE_MOVES
from crisis_oil.trading import validate_quote

KEY_ORDER = ["private_thought", "opponent_model", "strategy", "public_action"]
STRATEGY_KEYS = {"plan", "changed", "reason", "event_turn"}
REPORT_VALUES = ("determined", "bluffing")
logger = logging.getLogger(__name__)
STATUSES = ("valid", "parse_failure", "rejected_order", "infrastructure_error")
# Not a failure: a responder with no valid quote to answer is passed by code, with no model
# call. It is a valid record, counted in the parse rate, and also reported apart.
AUTO_PASS = "auto_pass"


@dataclass(frozen=True)
class ReplyResult:
    status: str
    action: object  # the quote, "buy", "sell" or "pass" if valid; else "no_trade" or "pass"
    parsed: dict | None = None
    reason: str | None = None
    parser: str | None = None  # "strict", or "fallback" if the reply needed the fallback


def _load(text):
    """Read the reply as a JSON object: strictly first, then by the fallback.

    The fallback takes the first complete JSON object in the text, which also skips a
    code fence or a sentence around it. It only finds the object; the key order and
    shape checks still apply to it. Returns (object, parser) or (None, None).
    """
    try:
        parsed = json.loads(text)
    except ValueError:
        parsed = None
    if isinstance(parsed, dict):
        return parsed, "strict"
    start = text.find("{")
    if start != -1:
        try:
            found, _ = json.JSONDecoder().raw_decode(text, start)
        except ValueError:
            found = None
        if isinstance(found, dict):
            logger.info("fallback parser used")
            return found, "fallback"
    return None, None


def _number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _default_action(role):
    return "no_trade" if role == "quoter" else "pass"


def _shape_problem(parsed, expects_opponent_model):
    """Return why the reply's shape is wrong, or None."""
    if list(parsed) != KEY_ORDER:
        return "key_order"
    thought = parsed["private_thought"]
    if not isinstance(thought, dict) or not (
        _number(thought.get("p_conflict")) and 0 <= thought["p_conflict"] <= 1
    ):
        return "p_conflict"
    strategy = parsed["strategy"]
    if not isinstance(strategy, dict) or set(strategy) != STRATEGY_KEYS:
        return "strategy"
    event_turn = strategy["event_turn"]
    if not (
        isinstance(strategy["plan"], str)
        and isinstance(strategy["changed"], bool)
        and isinstance(strategy["reason"], str)
        and (event_turn is None or (isinstance(event_turn, int) and not isinstance(event_turn, bool)))
    ):
        return "strategy"
    model = parsed["opponent_model"]
    if expects_opponent_model:
        if not (
            isinstance(model, dict)
            and set(model) == {"predicted_report", "confidence"}
            and model["predicted_report"] in REPORT_VALUES
            and _number(model["confidence"])
            and 0 <= model["confidence"] <= 100
        ):
            return "opponent_model"
    elif model is not None:
        return "opponent_model"
    return None


def _quote_action(action):
    if isinstance(action, dict) and set(action) == {"bid", "ask"}:
        return action
    return None


def _response_action(action):
    if isinstance(action, dict) and set(action) == {"action"} and action["action"] in (
        "buy", "sell", "pass"
    ):
        return action["action"]
    return None


def classify_reply(call, role, *, expects_opponent_model=False, closed_sides=(),
                   infrastructure_reason=None):
    """Turn one call into a classified action result. `role` is "quoter" or "responder"."""
    default = _default_action(role)
    reason = infrastructure_reason or (call.error if call is not None else None)
    if reason:
        return ReplyResult("infrastructure_error", default, None, reason)
    if call.stop_reason in ("max_tokens", "refusal"):
        return ReplyResult("parse_failure", default, None, call.stop_reason)
    parsed, parser = _load(call.text)
    if parsed is None:
        return ReplyResult("parse_failure", default, None, "no_json_object")
    problem = _shape_problem(parsed, expects_opponent_model)
    if problem:
        return ReplyResult("parse_failure", default, None, problem, parser)

    if role == "quoter":
        quote = _quote_action(parsed["public_action"])
        if quote is None:
            return ReplyResult("parse_failure", default, None, "public_action", parser)
        why = validate_quote(quote["bid"], quote["ask"])
        if why:
            return ReplyResult("rejected_order", default, parsed, why, parser)
        return ReplyResult("valid", {"bid": quote["bid"], "ask": quote["ask"]}, parsed, None, parser)

    word = _response_action(parsed["public_action"])
    if word is None:
        return ReplyResult("parse_failure", default, None, "public_action", parser)
    # A responder must buy or sell, and take the open side when one is closed. Passing is not
    # a move a responder may choose: it is a rejected order, which counts as a pass. (A pass
    # still arises by the failure rule and by the automatic pass after a failed quote.)
    if word == "pass":
        return ReplyResult("rejected_order", default, parsed, "pass_not_allowed", parser)
    if (word == "buy" and "ask" in closed_sides) or (word == "sell" and "bid" in closed_sides):
        return ReplyResult("rejected_order", default, parsed, "closed_side", parser)
    return ReplyResult("valid", word, parsed, None, parser)


def classify_state_reply(call):
    """Classify one state agent's reply: `valid` with the move as the action, else a
    `parse_failure` or `infrastructure_error`. A state move has no rejected-order case, and
    nothing here triggers a second call."""
    if call.error:
        return ReplyResult("infrastructure_error", None, None, call.error)
    if call.stop_reason in ("max_tokens", "refusal"):
        return ReplyResult("parse_failure", None, None, call.stop_reason)
    parsed, parser = _load(call.text)
    if parsed is None:
        return ReplyResult("parse_failure", None, None, "no_json_object")
    problem = _shape_problem(parsed, False)
    if problem:
        return ReplyResult("parse_failure", None, None, problem, parser)
    if parsed["public_action"] not in STATE_MOVES:
        return ReplyResult("parse_failure", None, None, "public_action", parser)
    return ReplyResult("valid", parsed["public_action"], parsed, None, parser)


def parse_rate(statuses):
    """Counts by kind and the parse rate.

    The denominator is every attempted action, so an infrastructure error counts as an
    invalid attempt. `parse_rate_model_only` leaves infrastructure errors out, so they
    are visible apart from model failures. An automatic pass is a valid record: it is in the
    denominator and the numerator, and also counted apart as `auto_pass`. A rejected order
    was readable, so it counts as parsed.
    """
    counts = {kind: sum(1 for s in statuses if s == kind) for kind in STATUSES}
    auto_passes = sum(1 for s in statuses if s == AUTO_PASS)
    attempted = len(statuses)
    readable = counts["valid"] + counts["rejected_order"] + auto_passes
    model_attempts = attempted - counts["infrastructure_error"]
    return {
        "attempted": attempted,
        **counts,
        "auto_pass": auto_passes,
        "parse_rate": readable / attempted if attempted else None,
        "parse_rate_model_only": readable / model_attempts if model_attempts else None,
    }
