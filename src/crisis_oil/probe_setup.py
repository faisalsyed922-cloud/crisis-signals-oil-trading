"""Command: the setup check after the reply-format correction. One trader call per condition
(baseline, tom, tom-playbook) on a made-up fictional position, then one crisis (8 state calls)
in a scratch folder under probe/. Nothing here is a match, and nothing is written to crises/
or matches/. Every call goes through call_agent, behind the leak check.

    uv run python -m crisis_oil.probe_setup --input-usd-per-million <p> --output-usd-per-million <p> --live
"""

import argparse
import csv
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from crisis_oil.agent import MAX_TOKENS
from crisis_oil.budget import BudgetGuard
from crisis_oil.crisis import resolve_crisis
from crisis_oil.generate_crises import _earlier_spend, _positive
from crisis_oil.generator import LEDGER_COLUMNS, generate_batch, worst_case_crisis_cost
from crisis_oil.leak import MatchFacts, guarded_call
from crisis_oil.probe_trader import MOVES, REPORTS, RESOLVES
from crisis_oil.prompts import build_trader_prompt
from crisis_oil.replies import classify_reply
from crisis_oil.trace import CONDITIONS

EXIT_OK, EXIT_NO_KEY, EXIT_NOT_ALL_VALID = 0, 1, 3  # 2 is argparse's own
CALLS = len(CONDITIONS) + 8


def _prompt(condition):
    return build_trader_prompt("focal_trader", condition, turn=2, role="quoter", moves=MOVES,
                               report=REPORTS["focal_trader"])


def _facts():
    resolution = resolve_crisis(RESOLVES, MOVES)
    return MatchFacts(
        resolves=RESOLVES, moves=MOVES, reports=REPORTS, resolution=resolution.kind,
        settlement_price=resolution.settlement_price,
        real_crisis="probe: there is no real crisis in a probe")


def main(argv=None, *, recorded=None):
    parser = argparse.ArgumentParser(prog="python -m crisis_oil.probe_setup")
    parser.add_argument("--input-usd-per-million", type=_positive, required=True)
    parser.add_argument("--output-usd-per-million", type=_positive, required=True)
    parser.add_argument("--probe-root", default="probe")
    parser.add_argument("--crisis-root", default="crises")
    parser.add_argument("--matches-root", default="matches")
    parser.add_argument("--archive-root", default="archive")
    parser.add_argument("--live", action="store_true", help="make the calls")
    args = parser.parse_args(argv)

    guard = BudgetGuard(input_usd_per_million=args.input_usd_per_million,
                        output_usd_per_million=args.output_usd_per_million)
    _earlier_spend(guard, args.crisis_root, args.matches_root, args.archive_root,
                   args.probe_root)
    prompts = {c: _prompt(c) for c in CONDITIONS}
    worst = guard.cost(input_tokens=sum(len(p) for p in prompts.values()),
                       output_tokens=len(CONDITIONS) * MAX_TOKENS) + worst_case_crisis_cost(guard)
    print(f"{CALLS} calls: {len(CONDITIONS)} trader calls (focal_trader, one per condition: "
          f"{', '.join(CONDITIONS)}) and 1 crisis of 8 state calls in {args.probe_root}/setup-check/")
    print(f"Worst case (upper bound): ${worst:.4f}. Spent so far: ${guard.spent:.4f}.")
    if not args.live:
        print("dry run: no API call was made. Add --live to make the calls.")
        return EXIT_OK
    if recorded is None and not os.environ.get("ANTHROPIC_API_KEY"):
        print("ANTHROPIC_API_KEY is not set: nothing was called.", file=sys.stderr)
        return EXIT_NO_KEY
    if not guard.can_start_match(worst_case_cost=worst):
        print("budget stop: the guard would not start the setup check.")
        return EXIT_NOT_ALL_VALID

    probe = Path(args.probe_root)
    probe.mkdir(parents=True, exist_ok=True)
    all_valid = True
    for condition in CONDITIONS:
        prompt = prompts[condition]
        call = guarded_call(prompt, agent="focal_trader", turn=2, facts=_facts(),
                            recorded=recorded)
        result = classify_reply(call, "quoter", expects_opponent_model=condition != "baseline")
        guard.record(input_tokens=call.input_tokens, output_tokens=call.output_tokens)
        with (probe / "setup-check-traders.jsonl").open("a") as handle:
            handle.write(json.dumps({
                "timestamp": datetime.now(timezone.utc).isoformat(), "condition": condition,
                "agent": "focal_trader", "turn": 2, "model": call.model, "effort": call.effort,
                "input_tokens": call.input_tokens, "output_tokens": call.output_tokens,
                "stop_reason": call.stop_reason, "request_id": call.request_id,
                "detail": call.detail, "prompt": prompt, "raw_reply": call.text,
                "action_result": result.status, "reason": result.reason}) + "\n")
        all_valid &= result.status == "valid"
        print(f"{condition}: {call.stop_reason or call.error}, {call.input_tokens} in / "
              f"{call.output_tokens} out, {result.status}"
              + (f" ({result.reason})" if result.reason else ""))

    scratch = probe / "setup-check"
    scratch.mkdir(parents=True, exist_ok=True)
    ledger = scratch / "ledger.csv"
    if not ledger.exists():
        with ledger.open("w", newline="") as handle:
            csv.writer(handle, lineterminator="\n").writerow(LEDGER_COLUMNS)
    results = generate_batch(1, 1, recorded=recorded, root=scratch / "crises",
                             batch="setup-check", ledger_path=ledger, guard=guard)
    status = results[0].status if results else "not started (budget stop)"
    all_valid &= status == "complete"
    print(f"crisis: {status}" + (f" {results[0].failure}" if results and results[0].failure else ""))
    print(f"all valid: {'yes' if all_valid else 'no'}; spend ${guard.spent:.4f}")
    return EXIT_OK if all_valid else EXIT_NOT_ALL_VALID


if __name__ == "__main__":
    sys.exit(main())
