"""Replay a match trace: print its lines in trace order, each field marked public or private.

    python -m crisis_oil.replay <match file or match id> [--root matches]
"""

import argparse
import json
import sys
from pathlib import Path


from crisis_oil.trace import (
    CONDITIONS, FINAL_FIELDS, LINE_PRIVATE_FIELDS, OPTIONAL_FIELDS, REPLY_PUBLIC_PARTS,
    REQUIRED_FIELDS,
)

# Visible to both traders or to everyone, derived from the trace field lists in trace.py.
# Anything not in this set (the prompt, raw reply, private_thought, opponent_model,
# strategy, the report, or any field added later) is shown as private, so a new field
# can never be shown as public by accident.
PUBLIC_FIELDS = (
    (set(REQUIRED_FIELDS) - set(LINE_PRIVATE_FIELDS))
    | set(OPTIONAL_FIELDS) | set(FINAL_FIELDS) | set(REPLY_PUBLIC_PARTS)
)


def _fields(line):
    """Yield (name, value), spreading the parsed reply into its four parts."""
    for name, value in line.items():
        if name == "parsed_reply" and isinstance(value, dict):
            yield from value.items()
        else:
            yield name, value


def render_match(path):
    lines = [json.loads(text) for text in Path(path).read_text().splitlines() if text.strip()]
    first = lines[0]
    out = [
        f"condition {first['condition']} | scenario {first['scenario']} | "
        f"replicate {first['replicate']} | seed {first['seed']} | match {first['match_id']}"
    ]
    for number, line in enumerate(lines, start=1):
        out.append(
            f"--- line {number} of {len(lines)}: turn {line['turn']}, "
            f"{line['agent']} ({line['role']}) ---"
        )
        for name, value in _fields(line):
            mark = "public" if name in PUBLIC_FIELDS else "private"
            out.append(f"[{mark}] {name}: {json.dumps(value)}")
    return "\n".join(out) + "\n"


def find_match(target, root):
    path = Path(target)
    if path.is_file():
        return path
    for condition in CONDITIONS:
        candidate = Path(root) / condition / f"{target}.jsonl"
        if candidate.is_file():
            return candidate
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m crisis_oil.replay")
    parser.add_argument("match", help="a match file, or a match id")
    parser.add_argument("--root", default="matches", help="folder holding the condition folders")
    args = parser.parse_args(argv)
    path = find_match(args.match, args.root)
    if path is None:
        print(f"no match file or match id {args.match!r} under {args.root}", file=sys.stderr)
        return 1
    sys.stdout.write(render_match(path))
    return 0


if __name__ == "__main__":
    sys.exit(main())
