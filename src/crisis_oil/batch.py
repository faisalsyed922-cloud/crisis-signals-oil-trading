"""The batch runner: plays one condition over every scenario and replicate.

Code alone decides what is played and when to stop. The agent is injected (`recorded`), so
tests use a fake; with `recorded=None` every call is a live call through call_agent.
"""

import argparse
import csv
import json
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from crisis_oil.agent import MODEL
from crisis_oil.crisis import resolve_crisis
from crisis_oil.match import play_match
from crisis_oil.budget import BudgetGuard
from crisis_oil.scenarios import load_scenario
from crisis_oil.trace import CONDITIONS, TraceWriter

REPLICATES = (1, 2, 3, 4)
BUDGET_STOP = "budget_stop"


@dataclass
class BatchResult:
    outcomes: list = field(default_factory=list)
    stopped: bool = False
    spent_before: float = 0.0
    spent_after: float = 0.0


def _mark_budget_stop(scenario, condition, replicate, trace_root):
    """The refused match: one infrastructure-error line, no model call, marked incomplete."""
    match_id = f"{scenario.name}-{condition}-r{replicate}"
    trace = TraceWriter(trace_root).open_match(condition, match_id)
    resolution = resolve_crisis(scenario.resolves, scenario.moves)
    trace.add({
        "match_id": match_id, "scenario": scenario.name, "seed": scenario.seed,
        "replicate": replicate, "turn": 1, "agent": "focal_trader", "model": "",
        "effort": "", "input_tokens": 0, "output_tokens": 0, "stop_reason": "",
        "timestamp": datetime.now(timezone.utc).isoformat(), "request_id": "",
        "condition": condition, "role": "quoter", "prompt": "", "raw_reply": BUDGET_STOP,
        "detail": "", "parsed_reply": None, "action_result": "infrastructure_error",
        "price_after": 100, "positions_after": {"focal": 0, "rival": 0},
    })
    trace.close(focal_pnl=0.0, settlement_price=resolution.settlement_price,
                resolution=resolution.kind, complete=False, always_buy_pnl=0.0)


def _read(path):
    return [json.loads(x) for x in path.read_text().splitlines()]


def _spend(guard, path):
    guard.record_lines(_read(path))


def _is_budget_stop(lines):
    return len(lines) == 1 and lines[0].get("raw_reply") == BUDGET_STOP


def _already_played(trace_root, condition, match_id, guard):
    """Resume: a trace on disk is paid for and is not replayed, complete or not (a second
    call for a failed action would bias results). The one exception is a budget-stop
    marker: no call was made for it, so it is removed and the match is played."""
    path = Path(trace_root) / condition / f"{match_id}.jsonl"
    if not path.exists():
        return False
    lines = _read(path)
    if _is_budget_stop(lines):
        path.unlink()
        return False
    guard.record_lines(lines)
    return True


LEDGER_FIELDS = ("date", "session_id", "stage", "model", "minutes", "spend_before_usd",
                 "spend_after_usd", "stop_or_reset", "notes")


def _write_ledger_row(ledger_path, condition, result, played, stage=None):
    path = Path(ledger_path)
    new = not path.exists() or path.stat().st_size == 0
    row = {
        "date": datetime.now(timezone.utc).date().isoformat(),
        "session_id": f"batch-{condition}", "stage": stage or f"batch {condition}", "model": MODEL,
        "minutes": "", "spend_before_usd": round(result.spent_before, 6),
        "spend_after_usd": round(result.spent_after, 6),
        "stop_or_reset": "budget stop" if result.stopped else "",
        "notes": f"{played} matches played this run",
    }
    with path.open("a", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=LEDGER_FIELDS)
        if new:
            writer.writeheader()
        writer.writerow(row)


def run_batch(condition, scenarios, *, recorded, guard, trace_root, worst_case_cost,
              replicates=REPLICATES, ledger_path=None):
    result = _run(condition, scenarios, recorded, guard, trace_root, worst_case_cost,
                  replicates)
    if ledger_path is not None:
        _write_ledger_row(ledger_path, condition, result, len(result.outcomes))
    return result


def _run(condition, scenarios, recorded, guard, trace_root, worst_case_cost, replicates):
    result = BatchResult(spent_before=None)
    for scenario in scenarios:
        for replicate in replicates:
            match_id = f"{scenario.name}-{condition}-r{replicate}"
            if _already_played(trace_root, condition, match_id, guard):
                continue
            if result.spent_before is None:
                result.spent_before = guard.spent  # money of resumed matches is not this run's
            if not guard.can_start_match(worst_case_cost=worst_case_cost):
                _mark_budget_stop(scenario, condition, replicate, trace_root)
                result.stopped = True
                result.spent_after = guard.spent
                return result
            outcome = play_match(scenario, condition, replicate,
                                 recorded=recorded, trace_root=trace_root)
            _spend(guard, outcome.path)
            result.outcomes.append(outcome)
    result.spent_after = guard.spent
    if result.spent_before is None:
        result.spent_before = guard.spent
    return result


RESERVE = 1.2  # keep 20% in reserve over the dearest pilot match times 60


@dataclass
class PilotReport:
    cost_per_match: dict
    dearest: float
    projected_60: float
    remaining: float
    fits_budget: bool


def run_pilot(scenarios, *, recorded, guard, trace_root, ledger_path=None):
    """One match per condition (the first scenario, replicate 1), to measure the cost of a
    match. Traces go to `trace_root`, which is not one of the three condition roots, so the
    analysis never reads them."""
    cost = {}
    for condition in CONDITIONS:
        spent_before = guard.spent
        result = run_batch(condition, scenarios[:1], recorded=recorded, guard=guard,
                           trace_root=trace_root, worst_case_cost=0.0, replicates=(1,),
                           ledger_path=ledger_path)
        cost[condition] = guard.spent - spent_before
    dearest = max(cost.values())
    remaining = guard.balance - guard.floor_balance
    return PilotReport(cost, dearest, 60 * dearest, remaining,
                       60 * dearest * RESERVE <= remaining)


def prior_spend(matches_root, ledger_path, *, exclude_folder):
    """Money already spent, for the guard to start from: the last ledger row that is not a
    batch or pilot row (probes, crisis generation), plus every logged trace line outside
    `exclude_folder` (that folder's own spend is counted when run_batch skips its matches).
    The traces, not the batch ledger rows, are the record of match spend."""
    spent = 0.0
    ledger = Path(ledger_path)
    if ledger.exists():
        for row in csv.DictReader(ledger.read_text().splitlines()):
            if row["stage"].startswith("batch") or row["stage"] == "Pilot":
                continue
            if row["spend_after_usd"]:
                spent = float(row["spend_after_usd"])
    return spent, [
        line for path in sorted(Path(matches_root).glob("**/*.jsonl"))
        if exclude_folder not in path.parents for line in _read(path)
    ]


def main(argv=None, *, recorded=None):
    parser = argparse.ArgumentParser(prog="python -m crisis_oil.batch")
    parser.add_argument("--condition", choices=CONDITIONS)
    parser.add_argument("--pilot", action="store_true",
                        help="one match per condition into <matches-root>/pilot")
    parser.add_argument("--input-price", type=float, required=True,
                        help="USD per million input tokens, from the Console")
    parser.add_argument("--output-price", type=float, required=True,
                        help="USD per million output tokens, from the Console")
    parser.add_argument("--worst-case-cost", type=float, default=0.0,
                        help="USD one match could cost at most (the pilot's dearest match)")
    parser.add_argument("--matches-root", default="matches")
    parser.add_argument("--scenario-dir", default="scenarios")
    parser.add_argument("--ledger", default="notes/usage-ledger.csv")
    args = parser.parse_args(argv)
    if not args.pilot and not args.condition:
        parser.error("give --condition, or --pilot")
    if not args.pilot and args.worst_case_cost <= 0:
        parser.error("give --worst-case-cost from the pilot (a batch has no default)")

    scenarios = sorted((load_scenario(p) for p in Path(args.scenario_dir).glob("*.json")),
                       key=lambda s: s.seed)
    root = Path(args.matches_root)
    folder = root / "pilot" if args.pilot else root / args.condition
    guard = BudgetGuard(input_usd_per_million=args.input_price,
                        output_usd_per_million=args.output_price)
    spent, lines = prior_spend(root, args.ledger, exclude_folder=folder)
    guard.spent = spent
    guard.record_lines(lines)

    if args.pilot:
        before = guard.spent
        report = run_pilot(scenarios, recorded=recorded, guard=guard, trace_root=root / "pilot")
        _write_ledger_row(args.ledger, "pilot", BatchResult(spent_before=before,
                          spent_after=guard.spent), 3, stage="Pilot")
        for condition, cost in report.cost_per_match.items():
            print(f"cost per match, {condition}: ${cost:.4f}")
        print(f"dearest x 60 = ${report.projected_60:.2f}; with the 20% reserve "
              f"${report.projected_60 * RESERVE:.2f} against ${report.remaining:.2f} left "
              f"above the floor: {'fits' if report.fits_budget else 'DOES NOT FIT'}")
        return 0
    result = run_batch(args.condition, scenarios, recorded=recorded, guard=guard,
                       trace_root=root, worst_case_cost=args.worst_case_cost,
                       ledger_path=args.ledger)
    print(f"{args.condition}: {len(result.outcomes)} matches played; spend "
          f"${result.spent_before:.4f} -> ${result.spent_after:.4f}")
    if result.stopped:
        print("stopped before the budget floor; the refused match is marked incomplete",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
