"""Command: report on the generated crises, and with --freeze select and freeze the five
scenarios into scenarios/.

    uv run python -m crisis_oil.select_scenarios            # report only, writes nothing
    uv run python -m crisis_oil.select_scenarios --freeze   # also writes scenarios/*.json

Selection reads moves only, never a resolve or a P&L. A frozen scenario is never overwritten.
"""

import argparse
import sys

from crisis_oil.classifier import PATTERN_NAMES
from crisis_oil.scenarios import NoCrisisFits, select_scenarios, selection_report

EXIT_OK, EXIT_REFUSED = 0, 1


def _print_report(report):
    print(f"Crises: {report['total']} generated, {report['failed']} failed "
          f"({report['development_failed']} development, "
          f"{report['non_development_failed']} not), {report['development']} development.")
    print(f"Eligible for selection (complete, crises 11 to 60): {report['eligible']}")
    print("Crises fitting each pattern (a crisis fits at most one):")
    for n, name in enumerate(PATTERN_NAMES, start=1):
        print(f"  {name}: {report['fits'][n]}")
    print(f"  fit no pattern: {report['fit_none']}")
    print(f"Eligible crises with a strike anywhere in the script: {report['strike_any']} "
          f"({report['strike_ends_crisis']} end in a strike; moves after an ending are "
          f"ignored by the classifier)")
    print(f"Development crises with a strike: {report['development_strike_any']}")
    if report["unfilled_patterns"]:
        names = ", ".join(PATTERN_NAMES[n - 1] for n in report["unfilled_patterns"])
        print(f"No crisis fits: {names}. Write the relaxation down before going on.")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m crisis_oil.select_scenarios")
    parser.add_argument("--crisis-root", default="crises")
    parser.add_argument("--scenario-dir", default="scenarios")
    parser.add_argument("--real-crises", default="notes/real-crises.md")
    parser.add_argument("--freeze", action="store_true",
                        help="select and write the five scenarios")
    args = parser.parse_args(argv)

    _print_report(selection_report(args.crisis_root))
    if not args.freeze:
        print("report only: nothing was selected or written. Add --freeze to freeze.")
        return EXIT_OK
    try:
        paths = select_scenarios(crisis_root=args.crisis_root, scenario_dir=args.scenario_dir,
                                 real_crises_path=args.real_crises)
    except (NoCrisisFits, FileExistsError) as error:
        print(f"refused: {error} (scenarios are frozen once written)"
              if isinstance(error, FileExistsError) else f"refused: {error}", file=sys.stderr)
        return EXIT_REFUSED
    for path in paths:
        print(f"froze {path}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
