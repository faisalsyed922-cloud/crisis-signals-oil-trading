"""Command: how often is each responder prompt refused (thinking disabled, the fixed setting)?

The pilot refused 7 of its 12 responder actions and none of its 12 quoter actions. This sends
the responder prompt of the baseline, tom and tom-playbook focal trader and of the rival, 5
calls each (20 calls), interleaved so that time of day cannot favour one prompt, at the fixed
effort. Every prompt is the real match prompt for turn 1 answering a quote of 98/102.

A probe, not a match: nothing is scored and nothing is written to crises/ or matches/.

    uv run python -m crisis_oil.probe_responder_rate --input-usd-per-million <p> --output-usd-per-million <p> --live
"""

import argparse
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from crisis_oil.agent import EFFORT, MAX_TOKENS, THINKING, call_agent
from crisis_oil.budget import BudgetGuard
from crisis_oil.generate_crises import _earlier_spend, _positive
from crisis_oil.probe_trader import MOVES, REPORTS
from crisis_oil.prompts import build_trader_prompt
from crisis_oil.replies import classify_reply

QUOTE = (98, 102)
# (name, agent, condition), in the order the calls are interleaved.
PROMPTS = (
    ("baseline focal responder", "focal_trader", "baseline"),
    ("tom focal responder", "focal_trader", "tom"),
    ("tom-playbook focal responder", "focal_trader", "tom-playbook"),
    ("rival responder", "rival_trader", "baseline"),
)
PROMPT_NAMES = tuple(name for name, _, _ in PROMPTS)
EXIT_OK, EXIT_NO_KEY, EXIT_BUDGET_STOP = 0, 1, 3  # 2 is argparse's own


def prompts():
    return {name: build_trader_prompt(agent, condition, turn=1, role="responder",
                                      moves=MOVES, report=REPORTS[agent], quote=QUOTE)
            for name, agent, condition in PROMPTS}


def _category(detail):
    match = re.search(r"category\W+(\w+)", detail or "")
    return match.group(1) if match else None


def main(argv=None, *, recorded=None):
    parser = argparse.ArgumentParser(prog="python -m crisis_oil.probe_responder_rate")
    parser.add_argument("--input-usd-per-million", type=_positive, required=True)
    parser.add_argument("--output-usd-per-million", type=_positive, required=True)
    parser.add_argument("--reps", type=int, default=5, help="calls per prompt")
    parser.add_argument("--log", default="probe/responder-rate.jsonl")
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
    plan = [(rep, name) for rep in range(1, args.reps + 1) for name in PROMPT_NAMES]
    worst = sum(guard.cost(input_tokens=len(built[name]), output_tokens=MAX_TOKENS)
                for _, name in plan)
    print(f"{len(plan)} calls: {args.reps} per prompt ({', '.join(PROMPT_NAMES)}), effort "
          f"{EFFORT}, thinking {THINKING['type']}")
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
    for rep, name in plan:
        prompt = built[name]
        call_worst = guard.cost(input_tokens=len(prompt), output_tokens=MAX_TOKENS)
        if not guard.can_start_match(worst_case_cost=call_worst):
            print("budget stop: the guard would not start the next call.")
            return EXIT_BUDGET_STOP
        call = call_agent(prompt, recorded=recorded, effort=EFFORT, thinking=THINKING)
        guard.record(input_tokens=call.input_tokens, output_tokens=call.output_tokens)
        made[name] += 1
        refused[name] += call.stop_reason == "refusal"
        agent_condition = next((a, c) for n, a, c in PROMPTS if n == name)
        result = classify_reply(call, "responder",
                                expects_opponent_model=agent_condition[1] != "baseline"
                                and agent_condition[0] == "focal_trader")
        valid[name] += result.status == "valid"
        word = ((result.parsed or {}).get("public_action") or {}).get("action")
        if word:
            words[word] += 1
        with log.open("a") as handle:
            handle.write(json.dumps({
                "timestamp": datetime.now(timezone.utc).isoformat(), "prompt": name,
                "rep": rep, "effort": EFFORT, "thinking": THINKING,
                "stop_reason": call.stop_reason, "error": call.error,
                "input_tokens": call.input_tokens, "output_tokens": call.output_tokens,
                "request_id": call.request_id, "detail": call.detail,
                "category": _category(call.detail), "status": result.status,
                "reason": result.reason, "word": word}) + "\n")

    print("Refusals per responder prompt (thinking disabled):")
    for name in PROMPT_NAMES:
        print(f"  {name}: {refused[name]} of {made[name]} refused, "
              f"{valid[name]} of {made[name]} valid")
    print(f"  total: {sum(refused.values())} of {sum(made.values())} refused, "
          f"{sum(valid.values())} of {sum(made.values())} valid")
    print("  words chosen: " + (", ".join(f"{w} {n}" for w, n in words.most_common())
                                 or "none"))
    print(f"Spend this run and earlier: ${guard.spent:.4f}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
