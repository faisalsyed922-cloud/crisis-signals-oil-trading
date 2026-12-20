"""Copy the four parts of each action record from `parsed_reply` to the top level of the line.

Copy only: every other field, every line and the line order stay as they were. A line with no
parsed reply gets four null parts. A line that already has a part keeps its value, so a second
run changes nothing. No API call is made.

    python tools/lift_trace_parts.py [--matches matches]
"""
import argparse
import json
from pathlib import Path

PARTS = ("private_thought", "opponent_model", "strategy", "public_action")
FOLDERS = ("baseline", "tom", "tom-playbook", "pilot")


def lift_line(line):
    parsed = line.get("parsed_reply")
    parsed = parsed if isinstance(parsed, dict) else {}
    for part in PARTS:
        line.setdefault(part, parsed.get(part))
    return line


def lift_file(path):
    """Rewrite one trace file; returns True when it changed."""
    old = path.read_text()
    new = "".join(json.dumps(lift_line(json.loads(text))) + "\n"
                  for text in old.splitlines() if text.strip())
    if new != old:
        path.write_text(new)
    return new != old


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--matches", default="matches")
    args = parser.parse_args(argv)
    for folder in FOLDERS:
        files = sorted((Path(args.matches) / folder).rglob("*.jsonl"))
        changed = sum(lift_file(path) for path in files)
        print(f"{folder}: {len(files)} traces, {changed} changed")


if __name__ == "__main__":
    main()
