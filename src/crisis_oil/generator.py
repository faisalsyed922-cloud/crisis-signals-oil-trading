"""Crisis generator: state agents play out a 4-turn crisis, 8 calls per crisis.

Each state sees only its own resolve and the moves of earlier turns; both states of a turn
are called before either move is read, so moves are simultaneous. A call that fails (cut,
refused, unreadable, leak-blocked or crashed) marks the crisis failed: no second call, no
move filled in, and the crisis keeps its number. A state agent's private thought, strategy
and raw reply go to the generation JSONL only, never into a crisis file.
"""

import json
import random
from datetime import datetime, timezone
from pathlib import Path

from crisis_oil.agent import MAX_TOKENS, MODEL
from crisis_oil.crisis import RESOLVES, TURNS_PER_CRISIS
from crisis_oil.leak import MatchFacts, guarded_call
from crisis_oil.prompts import build_state_prompt
from crisis_oil.replies import classify_state_reply
from crisis_oil.trace import MatchTrace

DEVELOPMENT_CRISES = 10  # crisis numbers 1 to 10 are development crises
FIRST_PASS_LAST = 40     # 10 development crises, then 30 more
EXTRA_BATCH = 10         # then at most two more batches of 10
MAX_CRISIS = FIRST_PASS_LAST + 2 * EXTRA_BATCH


def crisis_id(number):
    return f"crisis-{number:03d}"


def draw_resolves(number):
    """Each state is determined or bluffing with probability 0.5, independently. The draw
    depends on the crisis number only, so it can be rebuilt."""
    rng = random.Random(number)
    return tuple(RESOLVES[0] if rng.random() < 0.5 else RESOLVES[1] for _ in (1, 2))


class CrisisResult:
    def __init__(self, number, status, resolves, moves, path, calls, input_tokens,
                 output_tokens, failure=None):
        self.number = number
        self.development = number <= DEVELOPMENT_CRISES
        self.status = status
        self.resolves = resolves
        self.moves = moves
        self.path = path
        self.calls = calls
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.failure = failure


def _now():
    return datetime.now(timezone.utc).isoformat()


def _facts(resolves, moves, thoughts):
    # A crisis has no reports, no real crisis and no resolution yet, so these slots hold
    # values that no state prompt can contain. The checks that matter here are the other
    # state's resolve, a later move and the other state's thought.
    return MatchFacts(
        resolves=resolves, moves=moves, reports={
            "focal_trader": (0, "none"), "rival_trader": (0, "none")},
        resolution="standoff", settlement_price=0,
        real_crisis="no real crisis exists while a crisis is generated",
        private_thoughts=dict(thoughts),
    )


def generate_crisis(number, *, recorded=None, root, batch):
    """Generate crisis `number` and write `root/crisis-NNN.json` (moves and resolves only)
    and append every call to `root/generation/<batch>.jsonl`."""
    root = Path(root)
    path = root / f"{crisis_id(number)}.json"
    if path.exists():
        raise FileExistsError(f"crisis already exists, refusing to overwrite: {path}")
    log_dir = root / "generation"
    log_dir.mkdir(parents=True, exist_ok=True)
    log = MatchTrace(log_dir / f"{batch}.jsonl")

    resolves = draw_resolves(number)
    moves = []
    thoughts = {}
    calls = input_tokens = output_tokens = 0
    failure = None
    for turn in range(1, TURNS_PER_CRISIS + 1):
        chosen = []
        for state in (1, 2):
            agent = f"state_{state}"
            prompt = build_state_prompt(state, resolves[state - 1], turn=turn, moves=moves)
            call = guarded_call(prompt, agent=agent, turn=turn,
                                facts=_facts(resolves, moves, thoughts), recorded=recorded)
            result = classify_state_reply(call)
            calls += 1
            input_tokens += call.input_tokens
            output_tokens += call.output_tokens
            log.add({
                "match_id": crisis_id(number), "scenario": None, "seed": number,
                "replicate": None, "turn": turn, "agent": agent, "model": call.model,
                "effort": call.effort, "input_tokens": call.input_tokens,
                "output_tokens": call.output_tokens, "stop_reason": call.stop_reason,
                "timestamp": _now(), "request_id": call.request_id,
                "condition": None, "role": "state", "prompt": prompt,
                "raw_reply": call.text, "parsed_reply": result.parsed,
                "action_result": result.status, "price_after": None,
                "positions_after": None,
                "detail": call.detail,  # content types and stop_details (the refusal category)
                "development": number <= DEVELOPMENT_CRISES,
            })
            if result.status != "valid":
                failure = {"turn": turn, "state": state, "kind": result.status,
                           "reason": result.reason}
                break
            thoughts[agent] = result.parsed["private_thought"]["text"]
            chosen.append(result.action)
        if failure:
            break
        moves.append(tuple(chosen))

    record = {"crisis": number, "development": number <= DEVELOPMENT_CRISES}
    if failure:
        record.update(status="failed", failure=failure)
    else:
        record.update(status="complete", resolves=list(resolves),
                      moves=[list(m) for m in moves])
    path.write_text(json.dumps(record, indent=2) + "\n")
    return CrisisResult(
        number, record["status"], None if failure else resolves,
        None if failure else moves, path, calls, input_tokens, output_tokens, failure)


LEDGER_COLUMNS = ("date", "session_id", "stage", "model", "minutes", "spend_before_usd",
                  "spend_after_usd", "stop_or_reset", "notes")


def _existing_numbers(root):
    return sorted(int(p.stem.split("-")[1]) for p in Path(root).glob("crisis-*.json"))


def crisis_counts(root):
    """How many crises exist and how many failed, so selection stays transparent."""
    records = [json.loads(p.read_text()) for p in sorted(Path(root).glob("crisis-*.json"))]
    development = [r for r in records if r["development"]]
    failed = [r for r in records if r["status"] == "failed"]
    return {
        "total": len(records),
        "development": len(development),
        "non_development": len(records) - len(development),
        "complete": len(records) - len(failed),
        "failed": len(failed),
        "development_failed": sum(1 for r in failed if r["development"]),
        "non_development_failed": sum(1 for r in failed if not r["development"]),
    }


def _append_ledger_row(path, row):
    import csv
    with Path(path).open("a", newline="") as handle:
        csv.DictWriter(handle, fieldnames=LEDGER_COLUMNS, lineterminator="\n").writerow(row)


def check_batch_range(first, count):
    """The cap on generation (PRD story 5): crises 1 to 40, then at most two batches of 10, so
    nothing past crisis 60. A batch may not straddle those blocks. Raises ValueError."""
    last = first + count - 1
    if count < 1 or first < 1:
        raise ValueError(f"a batch needs a first crisis of 1 or more and a count of 1 or more")
    if last > MAX_CRISIS:
        raise ValueError(f"crisis numbers stop at crisis {MAX_CRISIS}: this batch ends at {last}")
    if first <= FIRST_PASS_LAST:
        if last > FIRST_PASS_LAST:
            raise ValueError(f"the first pass ends at crisis {FIRST_PASS_LAST}: "
                             f"this batch ends at {last}")
        return
    block = (first - FIRST_PASS_LAST - 1) // EXTRA_BATCH
    if (last - FIRST_PASS_LAST - 1) // EXTRA_BATCH != block:
        raise ValueError(f"an extra batch is at most {EXTRA_BATCH} crises, within crises "
                         f"{FIRST_PASS_LAST + block * EXTRA_BATCH + 1} to "
                         f"{FIRST_PASS_LAST + (block + 1) * EXTRA_BATCH}: "
                         f"this batch runs {first} to {last}")


def worst_case_crisis_cost(guard):
    """The most one crisis could cost: 8 calls, each with the longest state prompt at one
    token per character (above any real tokenizer, as agent.py charges a failed call) and
    the full output cap. Overcounting only stops a little early."""
    longest = build_state_prompt(1, "determined", turn=TURNS_PER_CRISIS,
                                 moves=[("mobilization", "mobilization")] * (TURNS_PER_CRISIS - 1))
    calls = 2 * TURNS_PER_CRISIS
    return guard.cost(input_tokens=calls * len(longest), output_tokens=calls * MAX_TOKENS)


def generate_batch(first, count, *, recorded=None, root, batch, ledger_path, guard):
    """Generate crises `first` to `first + count - 1`, which must follow the existing
    numbers, and append one usage-ledger row. Before each crisis the budget guard must allow
    its worst case, or the batch stops there and the row says so. The $9 stop covers the
    whole project, so `guard` must already hold the spend of every earlier crisis and match."""
    existing = _existing_numbers(root) if Path(root).exists() else []
    expected = (existing[-1] + 1) if existing else 1
    if first != expected:
        raise ValueError(f"crisis numbers are sequential: the next is {expected}, got {first}")
    check_batch_range(first, count)
    spent_before = guard.spent
    worst = worst_case_crisis_cost(guard)
    results = []
    stop = ""
    for number in range(first, first + count):
        if not guard.can_start_match(worst_case_cost=worst):
            stop = f"budget stop before crisis {number}"
            break
        result = generate_crisis(number, recorded=recorded, root=root, batch=batch)
        guard.record(input_tokens=result.input_tokens, output_tokens=result.output_tokens)
        results.append(result)
    failed = sum(1 for r in results if r.status == "failed")
    _append_ledger_row(ledger_path, {
        "date": datetime.now(timezone.utc).date().isoformat(),
        "session_id": batch,
        "stage": "Crisis generation",
        "model": MODEL,
        "minutes": "",
        "spend_before_usd": f"{spent_before:.4f}",
        "spend_after_usd": f"{guard.spent:.4f}",
        "stop_or_reset": stop,
        "notes": (
            (f"crises {first} to {first + len(results) - 1}; " if results else "no crises; ")
            + f"{sum(r.calls for r in results)} calls; "
            f"{sum(r.input_tokens for r in results)} input tokens; "
            f"{sum(r.output_tokens for r in results)} output tokens; {failed} failed"),
    })
    return results
