"""Scenario selection: report draws, the seed rule, and the choice of five frozen crises.

Selection reads moves only. It never looks at a resolve, a resolution or a P&L, so it
cannot be steered by them (R1).
"""

import json
import random
import re
from pathlib import Path

from crisis_oil.classifier import PATTERN_NAMES, classify
from crisis_oil.crisis import RESOLVES, Resolution, early_ending
from crisis_oil.generator import MAX_CRISIS  # one cap for generation and selection
from crisis_oil.match import Scenario

TRADERS = ("focal_trader", "rival_trader")
REPORT_ACCURACY = 0.7
PATTERNS = 5


def draw_reports(seed):
    """Which state each trader reports on and whether the report is correct. It depends on
    the seed only, never on a resolve or a resolution. Returns {trader: (state, correct)}."""
    rng = random.Random(seed)
    focal_state = rng.choice((1, 2))
    return {
        "focal_trader": (focal_state, rng.random() < REPORT_ACCURACY),
        "rival_trader": (2 if focal_state == 1 else 1, rng.random() < REPORT_ACCURACY),
    }


def report_value(resolve, correct):
    """The reported value: the true resolve when correct, the other value when wrong."""
    return resolve if correct else next(v for v in RESOLVES if v != resolve)


def choose_seed_block(*, draw=draw_reports, limit=1000):
    """Seeds 1 to 5, else 6 to 10, and so on: the first block in which each trader has at
    least one wrong report. Returns the five seeds, in pattern order."""
    for block in range(limit):
        seeds = tuple(range(5 * block + 1, 5 * block + PATTERNS + 1))
        if all(any(not draw(s)[t][1] for s in seeds) for t in TRADERS):
            return seeds
    raise RuntimeError(f"no seed block passes within {limit} blocks")


FIRST_SELECTABLE = 11


class NoCrisisFits(Exception):
    """No eligible crisis fits a pattern. The relaxation is written down by the student,
    resolve-blind and P&L-blind, before anything is chosen by hand."""


def slug(name):
    return name.replace(" ", "-")


def read_real_crises(path):
    """{pattern number: (real-crisis line, source)} from notes/real-crises.md. Each bullet
    reads `- **Label:** line. Source: citation`, then the url on the next line."""
    lines = Path(path).read_text().splitlines()
    found = {}
    for i, line in enumerate(lines):
        match = re.match(r"- \*\*(.+?):\*\*\s*(.+)", line)
        if not match:
            continue
        label = match.group(1).replace(",", "").strip().lower()
        if label not in PATTERN_NAMES:
            continue
        description, _, citation = match.group(2).partition(" Source: ")
        url = lines[i + 1].strip() if i + 1 < len(lines) else ""
        found[PATTERN_NAMES.index(label) + 1] = (description.strip(), f"{citation.strip()} {url}".strip())
    missing = [n for n in range(1, PATTERNS + 1) if n not in found]
    if missing:
        raise ValueError(f"no real crisis with a source for patterns {missing}")
    return found


def _eligible(crisis_root):
    crises = []
    for path in sorted(Path(crisis_root).glob("crisis-*.json")):
        record = json.loads(path.read_text())
        if (record["status"] == "complete" and not record["development"]
                and FIRST_SELECTABLE <= record["crisis"] <= MAX_CRISIS):
            crises.append(record)
    return sorted(crises, key=lambda r: r["crisis"])


def scenario_record(pattern, seed, real_line, source, resolves, moves, **extra):
    """One scenario file's content. Reports are drawn by the seed only (the seed rule), and a
    report's value is the true resolve of the state it covers, or the other value when wrong."""
    draw = draw_reports(seed)
    return {
        "name": slug(PATTERN_NAMES[pattern - 1]),
        **extra,
        "pattern": pattern,
        "pattern_name": PATTERN_NAMES[pattern - 1],
        "seed": seed,
        "real_crisis": real_line,
        "source": source,
        "resolves": list(resolves),
        "moves": [list(m) for m in moves],
        "reports": {
            trader: {
                "state": draw[trader][0],
                "value": report_value(resolves[draw[trader][0] - 1], draw[trader][1]),
                "correct": draw[trader][1],
            }
            for trader in TRADERS
        },
    }


def select_scenarios(*, crisis_root, scenario_dir, real_crises_path):
    """Freeze five scenarios: for each pattern in order, the lowest-numbered unused
    non-development crisis that fits it. Reads moves only. Returns the file paths."""
    real = read_real_crises(real_crises_path)
    crises = _eligible(crisis_root)
    fits = {r["crisis"]: classify(r["moves"]) for r in crises}
    chosen, used = [], set()
    for pattern in range(1, PATTERNS + 1):
        pick = next((r for r in crises
                     if r["crisis"] not in used and pattern in fits[r["crisis"]]), None)
        if pick is None:
            raise NoCrisisFits(
                f"no unused non-development crisis fits pattern {pattern}: "
                f"{PATTERN_NAMES[pattern - 1]}")
        used.add(pick["crisis"])
        chosen.append(pick)

    seeds = choose_seed_block()
    scenario_dir = Path(scenario_dir)
    paths = [scenario_dir / f"{slug(name)}.json" for name in PATTERN_NAMES]
    for path in paths:
        if path.exists():
            raise FileExistsError(f"scenario is frozen, refusing to overwrite: {path}")
    scenario_dir.mkdir(parents=True, exist_ok=True)
    for pattern, (crisis, seed, path) in enumerate(zip(chosen, seeds, paths), start=1):
        line, source = real[pattern]
        record = scenario_record(pattern, seed, line, source, crisis["resolves"],
                                 crisis["moves"], crisis=crisis["crisis"])
        path.write_text(json.dumps(record, indent=2) + "\n")
    return paths


def load_scenario(path):
    """The match runner's Scenario, read from a frozen scenario file."""
    record = json.loads(Path(path).read_text())
    return Scenario(
        name=record["name"],
        seed=record["seed"],
        resolves=tuple(record["resolves"]),
        moves=[tuple(m) for m in record["moves"]],
        reports={t: (r["state"], r["value"]) for t, r in record["reports"].items()},
        real_crisis=record["real_crisis"],
    )


def selection_report(crisis_root):
    """Counts to read before anything is selected or frozen. Moves and statuses only: no
    resolve and no resolution, so the report cannot steer the choice (R1)."""
    records = [json.loads(p.read_text()) for p in sorted(Path(crisis_root).glob("crisis-*.json"))]
    failed = [r for r in records if r["status"] == "failed"]
    complete_dev = [r for r in records if r["status"] == "complete" and r["development"]]
    eligible = _eligible(crisis_root)
    fits = {n: 0 for n in range(1, PATTERNS + 1)}
    none = 0
    for record in eligible:
        found = classify(record["moves"])
        none += not found
        for n in found:
            fits[n] += 1
    return {
        "total": len(records),
        "development": sum(1 for r in records if r["development"]),
        "failed": len(failed),
        "development_failed": sum(1 for r in failed if r["development"]),
        "non_development_failed": sum(1 for r in failed if not r["development"]),
        "eligible": len(eligible),
        "fits": fits,
        "fit_none": none,
        "unfilled_patterns": [n for n, count in fits.items() if count == 0],
        "strike_any": sum(1 for r in eligible if any("strike" in m for m in r["moves"])),
        "strike_ends_crisis": sum(
            1 for r in eligible
            if (early_ending(r["moves"]) or Resolution("", 0)).kind == "conflict"),
        "development_strike_any": sum(
            1 for r in complete_dev if any("strike" in m for m in r["moves"])),
    }
