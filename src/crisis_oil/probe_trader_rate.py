"""Command: how often is each trader prompt refused (thinking disabled, the fixed setting)?

Sends the four responder prompts and the four quoter prompts (the baseline, tom and
tom-playbook focal trader, and the rival), 8 calls each (64 calls), interleaved so that time of
day cannot favour one prompt, at the fixed effort. Every prompt is the real match prompt for
turn 1; a responder answers a quote of 98/102.

A probe, not a match: nothing is scored and nothing is written to crises/ or matches/.

    uv run python -m crisis_oil.probe_trader_rate --input-usd-per-million <p> --output-usd-per-million <p> --live
"""

import argparse
import json
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from crisis_oil.agent import EFFORT, MAX_TOKENS, THINKING, call_agent
from crisis_oil.budget import BudgetGuard
from crisis_oil.generate_crises import _earlier_spend, _positive
from crisis_oil.probe_responder_rate import QUOTE, _category
from crisis_oil.probe_trader import MOVES, REPORTS
from crisis_oil.prompts import build_trader_prompt
from crisis_oil.replies import classify_reply

TRADERS = (
    ("baseline focal", "focal_trader", "baseline"),
    ("tom focal", "focal_trader", "tom"),
    ("tom-playbook focal", "focal_trader", "tom-playbook"),
    ("rival", "rival_trader", "baseline"),
)
# (name, agent, condition, role): the four responders, then the four quoters.
PROMPTS = tuple((f"{who} {role}", agent, condition, role)
                for role in ("responder", "quoter") for who, agent, condition in TRADERS)
PROMPT_NAMES = tuple(name for name, *_ in PROMPTS)
EXIT_OK, EXIT_NO_KEY, EXIT_BUDGET_STOP = 0, 1, 3  # 2 is argparse's own


def prompts():
    return {name: build_trader_prompt(
                agent, condition, turn=1, role=role, moves=MOVES, report=REPORTS[agent],
                quote=QUOTE if role == "responder" else None)
            for name, agent, condition, role in PROMPTS}


def main(argv=None, *, recorded=None):
    parser = argparse.ArgumentParser(prog="python -m crisis_oil.probe_trader_rate")
    parser.add_argument("--input-usd-per-million", type=_positive, required=True)
    parser.add_argument("--output-usd-per-million", type=_positive, required=True)
    parser.add_argument("--reps", type=int, default=8, help="calls per prompt")
    parser.add_argument("--log", default="probe/trader-rate.jsonl")
    parser.add_argument("--probe-root", default="probe")
    parser.add_argument("--crisis-root", default="crises")
    parser.add_argument("--matches-root", default="matches")
    parser.add_argument("--archive-root", default="archive")
    parser.add_argument("--live", action="store_true", help="make the calls")
    args = parser.parse_args(argv)

    built = prompts()
    guard = BudgetGuard(input_usd_per_million=args.input_usd_per_million,
                        output_usd_per_million=args.output_usd_per_million)
    _earlier_spend(guard, args.crisis_root, args.matches_root, args.archive_root,
                   args.probe_root)
    plan = [(rep, spec) for rep in range(1, args.reps + 1) for spec in PROMPTS]
    worst = sum(guard.cost(input_tokens=len(built[spec[0]]), output_tokens=MAX_TOKENS)
                for _, spec in plan)
    print(f"{len(plan)} calls: {args.reps} per prompt ({len(PROMPTS)} prompts: "
          f"{', '.join(PROMPT_NAMES)}), effort {EFFORT}, thinking {THINKING['type']}")
    print(f"Worst case (upper bound: one input token per prompt character, every call at "
          f"the {MAX_TOKENS}-token output cap): ${worst:.4f}. Spent so far: ${guard.spent:.4f}.")
    if not args.live:
        print("dry run: no API call was made. Add --live to make the calls.")
        return EXIT_OK
    if recorded is None and not os.environ.get("ANTHROPIC_API_KEY"):
        print("ANTHROPIC_API_KEY is not set: nothing was called.", file=sys.stderr)
        return EXIT_NO_KEY

    log = Path(args.log)
    log.parent.mkdir(parents=True, exist_ok=True)
    refused, made, valid, words = Counter(), Counter(), Counter(), Counter()
    for rep, (name, agent, condition, role) in plan:
        prompt = built[name]
        call_worst = guard.cost(input_tokens=len(prompt), output_tokens=MAX_TOKENS)
        if not guard.can_start_match(worst_case_cost=call_worst):
            print("budget stop: the guard would not start the next call.")
            return EXIT_BUDGET_STOP
        call = call_agent(prompt, recorded=recorded, effort=EFFORT, thinking=THINKING)
        guard.record(input_tokens=call.input_tokens, output_tokens=call.output_tokens)
        made[name] += 1
        refused[name] += call.stop_reason == "refusal"
        result = classify_reply(call, role, expects_opponent_model=(
            agent == "focal_trader" and condition != "baseline"))
        valid[name] += result.status == "valid"
        word = ((result.parsed or {}).get("public_action") or {}).get("action")
        if role == "responder" and word:
            words[word] += 1
        with log.open("a") as handle:
            handle.write(json.dumps({
                "timestamp": datetime.now(timezone.utc).isoformat(), "prompt": name,
                "role": role, "rep": rep, "effort": EFFORT, "thinking": THINKING,
                "stop_reason": call.stop_reason, "error": call.error,
                "input_tokens": call.input_tokens, "output_tokens": call.output_tokens,
                "request_id": call.request_id, "detail": call.detail,
                "category": _category(call.detail), "status": result.status,
                "reason": result.reason, "word": word}) + "\n")

    print("Refusals per trader prompt (thinking disabled):")
    for name in PROMPT_NAMES:
        print(f"  {name}: {refused[name]} of {made[name]} refused, "
              f"{valid[name]} of {made[name]} valid")
    print(f"  total: {sum(refused.values())} of {sum(made.values())} refused, "
          f"{sum(valid.values())} of {sum(made.values())} valid")
    print("  responder words chosen: " + (", ".join(f"{w} {n}" for w, n in words.most_common())
                                          or "none"))
    print(f"Spend this run and earlier: ${guard.spent:.4f}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
