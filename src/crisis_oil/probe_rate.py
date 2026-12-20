"""Command: how often is each prompt refused with thinking disabled (the fixed setting)?
Sends the baseline, tom and tom-playbook trader prompts and the state prompt 10 times each
(40 calls), interleaved so that time of day cannot favour one prompt, at the fixed effort
with thinking: {"type": "disabled"}.

A probe, not a match: nothing is scored and nothing is written to crises/ or matches/.

    uv run python -m crisis_oil.probe_rate --input-usd-per-million <p> --output-usd-per-million <p> --live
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
from crisis_oil.probe_setup import _prompt as trader_prompt
from crisis_oil.prompts import build_state_prompt
from crisis_oil.replies import classify_reply, classify_state_reply

PROMPT_NAMES = ("baseline", "tom", "tom-playbook", "state")
EXIT_OK, EXIT_NO_KEY, EXIT_BUDGET_STOP = 0, 1, 3  # 2 is argparse's own


def _prompts():
    prompts = {name: trader_prompt(name) for name in PROMPT_NAMES if name != "state"}
    prompts["state"] = build_state_prompt(1, "determined", turn=1, moves=[])
    return prompts


def _classify(name, call):
    """The same validators a match uses: the trader prompts ask for a quote (turn 2, quoter),
    and the two tom conditions must carry an opponent_model."""
    if name == "state":
        return classify_state_reply(call)
    return classify_reply(call, "quoter", expects_opponent_model=name != "baseline")


def _category(detail):
    match = re.search(r"category\W+(\w+)", detail or "")
    return match.group(1) if match else None


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m crisis_oil.probe_rate")
    parser.add_argument("--input-usd-per-million", type=_positive, required=True)
    parser.add_argument("--output-usd-per-million", type=_positive, required=True)
    parser.add_argument("--reps", type=int, default=10, help="calls per prompt per setting")
    parser.add_argument("--log", default="probe/rate.jsonl")
    parser.add_argument("--probe-root", default="probe")
    parser.add_argument("--crisis-root", default="crises")
    parser.add_argument("--matches-root", default="matches")
    parser.add_argument("--archive-root", default="archive")
    parser.add_argument("--live", action="store_true", help="make the calls")
    args = parser.parse_args(argv)

    prompts = _prompts()
    guard = BudgetGuard(input_usd_per_million=args.input_usd_per_million,
                        output_usd_per_million=args.output_usd_per_million)
    _earlier_spend(guard, args.crisis_root, args.matches_root, args.archive_root,
                   args.probe_root)
    plan = [(rep, name) for rep in range(1, args.reps + 1) for name in PROMPT_NAMES]
    worst = sum(guard.cost(input_tokens=len(prompts[name]), output_tokens=MAX_TOKENS)
                for _, name in plan)
    print(f"{len(plan)} calls: {args.reps} per prompt ({', '.join(PROMPT_NAMES)}), effort "
          f"{EFFORT}, thinking {THINKING['type']}")
    print(f"Worst case (upper bound: one input token per prompt character, every call at "
          f"the {MAX_TOKENS}-token output cap): ${worst:.4f}. Spent so far: ${guard.spent:.4f}.")
    if not args.live:
        print("dry run: no API call was made. Add --live to make the calls.")
        return EXIT_OK
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("ANTHROPIC_API_KEY is not set: nothing was called.", file=sys.stderr)
        return EXIT_NO_KEY

    log = Path(args.log)
    log.parent.mkdir(parents=True, exist_ok=True)
    refused, made, stops, valid = Counter(), Counter(), Counter(), Counter()
    for rep, name in plan:
        prompt = prompts[name]
        call_worst = guard.cost(input_tokens=len(prompt), output_tokens=MAX_TOKENS)
        if not guard.can_start_match(worst_case_cost=call_worst):
            print("budget stop: the guard would not start the next call.")
            return EXIT_BUDGET_STOP
        call = call_agent(prompt, effort=EFFORT, thinking=THINKING)
        guard.record(input_tokens=call.input_tokens, output_tokens=call.output_tokens)
        made[name] += 1
        stops[call.stop_reason or call.error] += 1
        if call.stop_reason == "refusal":
            refused[name] += 1
        result = _classify(name, call)
        valid[name] += result.status == "valid"
        with log.open("a") as handle:
            handle.write(json.dumps({
                "timestamp": datetime.now(timezone.utc).isoformat(), "prompt": name,
                "rep": rep, "effort": EFFORT, "thinking": THINKING,
                "stop_reason": call.stop_reason, "error": call.error,
                "input_tokens": call.input_tokens, "output_tokens": call.output_tokens,
                "request_id": call.request_id, "detail": call.detail,
                "category": _category(call.detail), "status": result.status,
                "reason": result.reason}) + "\n")

    print("Refusals per prompt (thinking disabled):")
    for name in PROMPT_NAMES:
        print(f"  {name}: {refused[name]} of {made[name]} refused, "
              f"{valid[name]} of {made[name]} valid")
    print(f"  total: {sum(refused.values())} of {sum(made.values())} refused, "
          f"{sum(valid.values())} of {sum(made.values())} valid "
          f"(stop reasons: {dict(stops)})")
    print(f"Spend this run and earlier: ${guard.spent:.4f}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
