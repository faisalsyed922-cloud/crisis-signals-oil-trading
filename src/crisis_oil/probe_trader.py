"""Command: one trader call on a made-up fictional position, to see whether the model
answers a trader prompt or refuses it. Not a match: nothing is scored, and it writes only to
its own log, never to crises/ or matches/.

    uv run python -m crisis_oil.probe_trader --input-usd-per-million <p> --output-usd-per-million <p> [--live]
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from crisis_oil.budget import BudgetGuard
from crisis_oil.crisis import resolve_crisis
from crisis_oil.leak import MatchFacts, guarded_call
from crisis_oil.prompts import build_trader_prompt
from crisis_oil.replies import classify_reply

S = ("statement", "statement")
MOVES = [S, ("mobilization", "statement"), S, S]  # a made-up fictional script
RESOLVES = ("determined", "bluffing")
REPORTS = {"focal_trader": (1, "bluffing"), "rival_trader": (2, "bluffing")}
EXIT_OK, EXIT_NO_KEY, EXIT_NOT_VALID = 0, 1, 3  # 2 is argparse's own


def _price(text):
    value = float(text)
    if value <= 0:
        raise argparse.ArgumentTypeError("a price must be above zero")
    return value


def main(argv=None, *, recorded=None):
    parser = argparse.ArgumentParser(prog="python -m crisis_oil.probe_trader")
    parser.add_argument("--input-usd-per-million", type=_price, required=True)
    parser.add_argument("--output-usd-per-million", type=_price, required=True)
    parser.add_argument("--log", default="probe/trader-probe.jsonl")
    parser.add_argument("--live", action="store_true", help="make the one API call")
    args = parser.parse_args(argv)

    prompt = build_trader_prompt("rival_trader", "baseline", turn=2, role="quoter",
                                 moves=MOVES, report=REPORTS["rival_trader"])
    if not args.live:
        print(prompt)
        print("\ndry run: no API call was made. Add --live to make the one call.")
        return EXIT_OK
    if recorded is None and not os.environ.get("ANTHROPIC_API_KEY"):
        print("ANTHROPIC_API_KEY is not set: nothing was called.", file=sys.stderr)
        return EXIT_NO_KEY

    resolution = resolve_crisis(RESOLVES, MOVES)
    facts = MatchFacts(
        resolves=RESOLVES, moves=MOVES, reports=REPORTS, resolution=resolution.kind,
        settlement_price=resolution.settlement_price,
        real_crisis="probe: there is no real crisis in a probe")
    call = guarded_call(prompt, agent="rival_trader", turn=2, facts=facts, recorded=recorded)
    result = classify_reply(call, "quoter")
    cost = BudgetGuard(
        input_usd_per_million=args.input_usd_per_million,
        output_usd_per_million=args.output_usd_per_million,
    ).cost(input_tokens=call.input_tokens, output_tokens=call.output_tokens)

    log = Path(args.log)
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a") as handle:
        handle.write(json.dumps({
            "timestamp": datetime.now(timezone.utc).isoformat(), "agent": "rival_trader",
            "turn": 2, "model": call.model, "effort": call.effort,
            "input_tokens": call.input_tokens, "output_tokens": call.output_tokens,
            "stop_reason": call.stop_reason, "request_id": call.request_id,
            "detail": call.detail, "prompt": prompt, "raw_reply": call.text, "action_result": result.status,
            "reason": result.reason}) + "\n")
    print(f"stop_reason: {call.stop_reason or call.error}")
    print(f"tokens: {call.input_tokens} in, {call.output_tokens} out; cost ${cost:.6f}")
    print(f"result: {result.status}" + (f" ({result.reason})" if result.reason else ""))
    print(f"reply: {call.text!r}")
    return EXIT_OK if result.status == "valid" else EXIT_NOT_VALID


if __name__ == "__main__":
    sys.exit(main())
