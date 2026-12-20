"""Command: generate a batch of crises live, or (without --live) only estimate its cost.

    uv run python -m crisis_oil.generate_crises --count 40 --batch batch-01 \\
        --input-usd-per-million <price> --output-usd-per-million <price> [--live]

The token prices have no default: read them from the Console and pass them in. Every call
goes through call_agent; the key is read from the environment only. Before each crisis the
budget guard checks the project-wide spend, counting earlier crises and matches.
"""

import argparse
import json
import os
import sys
from pathlib import Path

from crisis_oil.agent import MAX_TOKENS, MODEL
from crisis_oil.budget import FLOOR_BALANCE, START_BALANCE, BudgetGuard
from crisis_oil.crisis import TURNS_PER_CRISIS
from crisis_oil.generator import (
    _existing_numbers, check_batch_range, crisis_counts, generate_batch, worst_case_crisis_cost,
)
from crisis_oil.prompts import build_state_prompt

CALLS_PER_CRISIS = 2 * TURNS_PER_CRISIS
CHARS_PER_TOKEN = 4  # an assumption, used only for the illustration
OUTPUT_TOKEN_ILLUSTRATIONS = (300, 600, 1000)  # assumptions, not measured
# exit code 2 is argparse's own (bad or missing arguments)
EXIT_OK, EXIT_NO_KEY, EXIT_BUDGET_STOP, EXIT_OVER_CAP = 0, 1, 3, 4


def _positive(text):
    value = float(text)
    if value <= 0:
        raise argparse.ArgumentTypeError("a price must be above zero")
    return value


def _parser():
    parser = argparse.ArgumentParser(
        prog="python -m crisis_oil.generate_crises",
        description="Generate crises with state agents (live only with --live).")
    parser.add_argument("--count", type=int, required=True, help="how many crises")
    parser.add_argument("--batch", required=True, help="batch name, for the log and the ledger")
    parser.add_argument("--input-usd-per-million", type=_positive, required=True)
    parser.add_argument("--output-usd-per-million", type=_positive, required=True)
    parser.add_argument("--live", action="store_true", help="make the API calls")
    parser.add_argument("--crisis-root", default="crises")
    parser.add_argument("--matches-root", default="matches")
    parser.add_argument("--archive-root", default="archive")
    parser.add_argument("--probe-root", default="probe")
    parser.add_argument("--ledger", default="notes/usage-ledger.csv")
    return parser


def _earlier_spend(guard, crisis_root, matches_root, archive_root, probe_root):
    """Add the tokens of every logged call: crisis generation, archived batches, probes and
    matches. Archiving or restarting the numbering never drops recorded spend."""
    for folder, pattern in ((Path(crisis_root) / "generation", "*.jsonl"),
                            (Path(archive_root), "*/crises/generation/*.jsonl"),
                            (Path(probe_root), "**/*.jsonl"),
                            (Path(matches_root), "**/*.jsonl")):
        for path in sorted(folder.glob(pattern)) if folder.exists() else []:
            guard.record_lines(json.loads(line) for line in path.read_text().splitlines()
                               if line.strip())


def _prompt_chars_per_crisis():
    total = 0
    for turn in range(1, TURNS_PER_CRISIS + 1):
        moves = [("mobilization", "mobilization")] * (turn - 1)
        total += 2 * len(build_state_prompt(1, "determined", turn=turn, moves=moves))
    return total


def _estimate(count, guard, input_price, output_price):
    calls = count * CALLS_PER_CRISIS
    worst = count * worst_case_crisis_cost(guard)
    chars = count * _prompt_chars_per_crisis()
    lines = [
        f"Estimate for {count} crises: {count} crises x {CALLS_PER_CRISIS} calls = {calls} calls, "
        f"{MODEL}",
        f"Prices: ${input_price:g} per million input tokens, "
        f"${output_price:g} per million output tokens",
        f"Worst case (upper bound): ${worst:.2f}  "
        f"(every call at the {MAX_TOKENS}-token output cap, one input token per prompt character)",
        f"Illustration, not measured: input = prompt characters / {CHARS_PER_TOKEN} "
        f"({chars // CHARS_PER_TOKEN} tokens), output per call as assumed:",
    ]
    for out in OUTPUT_TOKEN_ILLUSTRATIONS:
        cost = guard.cost(input_tokens=chars // CHARS_PER_TOKEN, output_tokens=calls * out)
        lines.append(f"  {out} output tokens per call: ${cost:.2f}")
    return "\n".join(lines)


def main(argv=None, *, recorded=None):
    """`recorded` replaces the API (tests). Returns the exit code."""
    args = _parser().parse_args(argv)
    if args.count < 1:
        _parser().error("--count must be at least 1")
    root = Path(args.crisis_root)
    existing = _existing_numbers(root) if root.exists() else []
    first = (existing[-1] + 1) if existing else 1
    try:
        check_batch_range(first, args.count)  # before any estimate or call
    except ValueError as error:
        print(f"refused: {error}", file=sys.stderr)
        return EXIT_OVER_CAP
    guard = BudgetGuard(input_usd_per_million=args.input_usd_per_million,
                        output_usd_per_million=args.output_usd_per_million)
    _earlier_spend(guard, args.crisis_root, args.matches_root, args.archive_root,
                   args.probe_root)
    print(_estimate(args.count, guard, args.input_usd_per_million,
                    args.output_usd_per_million))
    print(f"Spent so far: ${guard.spent:.4f}; balance ${guard.balance:.4f}; "
          f"stop below ${FLOOR_BALANCE} (start ${START_BALANCE})")
    if not args.live:
        print("dry run: no API call was made. Add --live to generate.")
        return EXIT_OK
    if recorded is None and not os.environ.get("ANTHROPIC_API_KEY"):
        print("ANTHROPIC_API_KEY is not set: nothing was generated.", file=sys.stderr)
        return EXIT_NO_KEY

    results = generate_batch(first, args.count, recorded=recorded, root=root,
                             batch=args.batch, ledger_path=args.ledger, guard=guard)
    counts = crisis_counts(root)
    print(f"Generated {len(results)} of {args.count} crises (numbers from {first}). "
          f"All crises so far: {counts['total']}, {counts['failed']} failed "
          f"({counts['development_failed']} development, "
          f"{counts['non_development_failed']} not).")
    print(f"Spend ${guard.spent:.4f}; balance ${guard.balance:.4f}.")
    if len(results) < args.count:
        print(f"budget stop: the guard would not start crisis {first + len(results)}.")
        return EXIT_BUDGET_STOP
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
