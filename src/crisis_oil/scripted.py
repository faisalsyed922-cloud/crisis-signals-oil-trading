"""Scripted scenarios: the public moves of each scenario are written by the student from the
real crises in notes/real-crises.md, not generated. This module reads that source file, checks
every script with the classifier and the crisis engine, and freezes the five scenarios.

Source file (notes/scenario-moves.json): one key per pattern name, each holding 4 turns of
`[state 1 move, state 2 move]`:

    {"sustained rhetoric": [["statement", "statement"], ...4 turns], ...}

Each state's resolve and each trader's report come from the seed, as for every scenario (the
seed rule), so a script cannot be fitted to a resolve. The generated crises are not scenarios.
"""

import json
import random
from pathlib import Path

from crisis_oil.classifier import PATTERN_NAMES, classify
from crisis_oil.crisis import RESOLVES, STATE_MOVES, TURNS_PER_CRISIS, resolve_crisis
from crisis_oil.scenarios import (PATTERNS, choose_seed_block, read_real_crises, scenario_record,
                                  slug)

SOURCE_DEFAULT = "notes/scenario-moves.json"


class ScriptError(Exception):
    """The source file cannot be frozen. `problems` lists every fault found."""

    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__("; ".join(self.problems))


def draw_scripted_resolves(seed):
    """Each state is determined or bluffing with probability 0.5, independently. It depends on
    the seed only, from a stream apart from the report draw, so a resolve is not tied to
    whether a report is right."""
    rng = random.Random(f"resolves:{seed}")
    return tuple(RESOLVES[0] if rng.random() < 0.5 else RESOLVES[1] for _ in (1, 2))


def _problems(raw):
    if not isinstance(raw, dict):
        return ["the source must be a JSON object keyed by pattern name"], {}
    problems, scripts = [], {}
    for name in raw:
        if name not in PATTERN_NAMES:
            problems.append(f"unknown pattern name: {name}")
    for number, name in enumerate(PATTERN_NAMES, start=1):
        if name not in raw:
            problems.append(f"missing pattern: {name}")
            continue
        moves = raw[name]
        if not isinstance(moves, list) or len(moves) != TURNS_PER_CRISIS:
            problems.append(f"{name}: needs {TURNS_PER_CRISIS} turns of moves")
            continue
        bad = [m for m in moves if not isinstance(m, list) or len(m) != 2]
        if bad:
            problems.append(f"{name}: each turn needs two moves, got {bad[0]!r}")
            continue
        unknown = sorted({x for m in moves for x in m if x not in STATE_MOVES})
        if unknown:
            problems.append(f"{name}: not a state move: {', '.join(map(str, unknown))}")
            continue
        moves = [tuple(m) for m in moves]
        try:  # the engine, under every pair of resolves
            for a in RESOLVES:
                for b in RESOLVES:
                    resolve_crisis((a, b), moves)
        except ValueError as error:
            problems.append(f"{name}: the engine refuses it: {error}")
            continue
        fits = classify(moves)
        if fits != (number,):
            fitted = (", ".join(PATTERN_NAMES[n - 1] for n in fits)) or "no pattern"
            problems.append(f"{name}: the script fits {fitted}, not {name}"
                            if fits else f"{name}: the script fits no pattern")
            continue
        scripts[number] = moves
    return problems, scripts


def read_script_source(path):
    """{pattern number: 4 turns of (move, move)}, or ScriptError listing every fault."""
    path = Path(path)
    if not path.exists():
        raise ScriptError([f"no such file: {path}"])
    try:
        raw = json.loads(path.read_text())
    except json.JSONDecodeError as error:
        raise ScriptError([f"{path} is not valid JSON: {error}"]) from error
    problems, scripts = _problems(raw)
    if problems:
        raise ScriptError(problems)
    return scripts


def scripted_records(*, source_path, real_crises_path):
    """The five scenario records, validated, nothing written."""
    scripts = read_script_source(source_path)
    real = read_real_crises(real_crises_path)
    seeds = choose_seed_block()
    records = []
    for pattern in range(1, PATTERNS + 1):
        seed = seeds[pattern - 1]
        line, source = real[pattern]
        records.append(scenario_record(pattern, seed, line, source, draw_scripted_resolves(seed),
                                       scripts[pattern], origin="scripted"))
    return records


def freeze_scripted(*, source_path, scenario_dir, real_crises_path):
    """Write the five scenario files, or none. A frozen scenario is never overwritten."""
    records = scripted_records(source_path=source_path, real_crises_path=real_crises_path)
    scenario_dir = Path(scenario_dir)
    paths = [scenario_dir / f"{slug(r['pattern_name'])}.json" for r in records]
    for path in paths:
        if path.exists():
            raise FileExistsError(f"scenario is frozen, refusing to overwrite: {path}")
    scenario_dir.mkdir(parents=True, exist_ok=True)
    for path, record in zip(paths, records):
        path.write_text(json.dumps(record, indent=2) + "\n")
    return paths
