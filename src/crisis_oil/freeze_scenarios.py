"""Command: check the scripted moves and freeze the five scenarios into scenarios/.

    uv run python -m crisis_oil.freeze_scenarios            # check and report, writes nothing
    uv run python -m crisis_oil.freeze_scenarios --freeze   # also writes scenarios/*.json

The moves are the student's (notes/scenario-moves.json). The seed, resolves and reports come
from the seed rule. A frozen scenario is never overwritten.
"""

import argparse
import sys

from crisis_oil.crisis import resolve_crisis
from crisis_oil.scripted import SOURCE_DEFAULT, ScriptError, freeze_scripted, scripted_records

EXIT_OK, EXIT_REFUSED = 0, 1


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m crisis_oil.freeze_scenarios")
    parser.add_argument("--source", default=SOURCE_DEFAULT)
    parser.add_argument("--scenario-dir", default="scenarios")
    parser.add_argument("--real-crises", default="notes/real-crises.md")
    parser.add_argument("--freeze", action="store_true", help="write the five scenarios")
    args = parser.parse_args(argv)

    try:
        records = scripted_records(source_path=args.source, real_crises_path=args.real_crises)
    except ScriptError as error:
        print("refused: the scripted moves are not valid:", file=sys.stderr)
        for problem in error.problems:
            print(f"  - {problem}", file=sys.stderr)
        return EXIT_REFUSED
    for record in records:
        moves = [tuple(m) for m in record["moves"]]
        resolution = resolve_crisis(tuple(record["resolves"]), moves)
        print(f"{record['pattern_name']}: ok (fits its pattern); seed {record['seed']}; "
              f"resolves {', '.join(record['resolves'])}; resolution {resolution.kind} "
              f"in turn {resolution.turn}")
        for trader, rep in record["reports"].items():
            print(f"    {trader}: reports on state {rep['state']}: {rep['value']} "
                  f"({'right' if rep['correct'] else 'WRONG'})")
    if not args.freeze:
        print("report only: nothing was written. Add --freeze to freeze.")
        return EXIT_OK
    try:
        paths = freeze_scripted(source_path=args.source, scenario_dir=args.scenario_dir,
                                real_crises_path=args.real_crises)
    except FileExistsError as error:
        print(f"refused: {error} (scenarios are frozen once written)", file=sys.stderr)
        return EXIT_REFUSED
    for path in paths:
        print(f"froze {path}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
