"""The match runner: plays one match of a scenario in one condition and replicate.

Code alone runs the match. For each action it builds the prompt, leak-checks and calls
through guarded_call, classifies the reply, applies the trading rules and writes one trace
line. `recorded` is the injected agent function (see call_agent); tests script it.
"""

from dataclasses import dataclass
from datetime import datetime, timezone

from crisis_oil.crisis import resolve_crisis
from crisis_oil.agent import AgentCall
from crisis_oil.leak import MatchFacts, guarded_call
from crisis_oil.prompts import FOCAL, RIVAL, build_trader_prompt
from crisis_oil.replies import AUTO_PASS, ReplyResult, classify_reply
from crisis_oil.trace import TraceWriter
from crisis_oil.trading import (
    POSITION_LIMIT, TURNS_PER_MATCH, Turn, always_buy_pnl, play_turns,
)


@dataclass(frozen=True)
class Scenario:
    """One frozen crisis chosen for matches. `reports` maps each trader to
    (state number, reported value)."""

    name: str
    seed: int
    resolves: tuple
    moves: list
    reports: dict
    real_crisis: str


@dataclass(frozen=True)
class MatchOutcome:
    match_id: str
    path: object
    outcome: float
    complete: bool
    settlement_price: int
    resolution: str
    always_buy_pnl: float


# The four reply parts, written by code for an automatic pass. `p_conflict` is None: no
# model gave one, so scoring must skip it (and any line with `auto_pass`).
AUTO_PASS_REPLY = {
    "private_thought": {"evidence": "automatic pass: no valid quote to answer", "p_conflict": None},
    "opponent_model": None,
    "strategy": {"plan": "", "changed": False, "reason": "", "event_turn": None},
    "public_action": {"action": "pass"},
}


def quoter_of(replicate, turn):
    """Replicates 1 and 3: the focal trader quotes turns 1 and 3. Replicates 2 and 4: the
    rival quotes turns 1 and 3. The other trader quotes the other turns."""
    first = FOCAL if replicate % 2 == 1 else RIVAL
    second = RIVAL if first == FOCAL else FOCAL
    return first if turn % 2 == 1 else second


def _now():
    return datetime.now(timezone.utc).isoformat()


def play_match(scenario, condition, replicate, *, recorded, trace_root):
    match_id = f"{scenario.name}-{condition}-r{replicate}"
    trace = TraceWriter(trace_root).open_match(condition, match_id)
    resolution = resolve_crisis(scenario.resolves, scenario.moves)
    thoughts = {}
    turns = []  # completed Turns, for the trading engine

    def facts():
        return MatchFacts(
            resolves=scenario.resolves, moves=scenario.moves, reports=scenario.reports,
            resolution=resolution.kind, settlement_price=resolution.settlement_price,
            real_crisis=scenario.real_crisis, private_thoughts=dict(thoughts),
        )

    def act(agent, turn, role, quote):
        records = play_turns(resolution, turns, complete=False).records
        prompt = build_trader_prompt(
            agent, condition, turn=turn, role=role, moves=scenario.moves,
            report=scenario.reports[agent], records=records, quote=quote)
        call = guarded_call(prompt, agent=agent, turn=turn, facts=facts(), recorded=recorded)
        # The responder's closed side, from its position before this turn.
        position = records[-1].positions_after[_side(agent)] if records else 0
        closed = ()
        if role == "responder":
            closed = ("ask",) if position >= POSITION_LIMIT else (
                ("bid",) if position <= -POSITION_LIMIT else ())
        result = classify_reply(
            call, role, closed_sides=closed,
            expects_opponent_model=(agent == FOCAL and condition != "baseline"))
        if result.parsed:
            thoughts[agent] = result.parsed["private_thought"].get("evidence", "")
        return prompt, call, result

    def write(agent, turn, role, prompt, call, result, after, auto_pass=False):
        trace.add({
            "match_id": match_id, "scenario": scenario.name, "seed": scenario.seed,
            "replicate": replicate, "turn": turn, "agent": agent, "model": call.model,
            "effort": call.effort, "input_tokens": call.input_tokens,
            "output_tokens": call.output_tokens, "stop_reason": call.stop_reason,
            "timestamp": _now(), "request_id": call.request_id,
            "condition": condition, "role": role, "prompt": prompt,
            "raw_reply": call.text, "detail": call.detail, "parsed_reply": result.parsed,
            "action_result": result.status,
            "price_after": after.price, "positions_after": after.positions,
            **({"auto_pass": True} if auto_pass else {}),
        })

    complete = True
    for turn in range(1, TURNS_PER_MATCH + 1):
        quoter = quoter_of(replicate, turn)
        responder = RIVAL if quoter == FOCAL else FOCAL

        prompt, call, result = act(quoter, turn, "quoter", None)
        valid = result.status == "valid"
        bid, ask = (result.action["bid"], result.action["ask"]) if valid else (None, None)
        after = play_turns(resolution, turns + [Turn(_side(quoter), bid, ask, "pass")],
                           complete=False)
        write(quoter, turn, "quoter", prompt, call, result, after)
        if result.status == "infrastructure_error":
            turns.append(Turn(_side(quoter), bid, ask, "pass"))
            complete = False
            break
        if not valid:
            # Failure rule: a failed quote is no trade. Nothing to respond to, so the
            # responder is not called; its action is still one line of the trace.
            turns.append(Turn(_side(quoter), None, None, "pass"))
            # An automatic pass, not a failure: the quoter's failure is already recorded.
            auto = ReplyResult(AUTO_PASS, "pass", dict(AUTO_PASS_REPLY), None)
            write(responder, turn, "responder", "", AgentCall("", 0, 0, "", ""), auto,
                  play_turns(resolution, turns, complete=False), auto_pass=True)
            continue

        prompt, call, result = act(responder, turn, "responder", (bid, ask))
        turns.append(Turn(_side(quoter), bid, ask, result.action))
        after = play_turns(resolution, turns, complete=False)
        write(responder, turn, "responder", prompt, call, result, after)
        if result.status == "infrastructure_error":
            complete = False
            break

    final = play_turns(resolution, turns, complete=complete)
    buy = always_buy_pnl(final.records, resolution.settlement_price)
    trace.close(focal_pnl=final.focal_pnl, settlement_price=resolution.settlement_price,
                resolution=resolution.kind, complete=complete, always_buy_pnl=buy)
    return MatchOutcome(match_id, trace.path, final.focal_pnl, complete,
                        resolution.settlement_price, resolution.kind, buy)


def _side(agent):
    return "focal" if agent == FOCAL else "rival"
