"""Command: bisect a refusal by sending the trader prompt with one section removed at a time.

One call per request, through call_agent (same model, effort and max_tokens as every call):
a control with nothing removed, then one request per section. It is a probe: nothing is
scored, and it writes only to probe/bisect.jsonl.

    uv run python -m crisis_oil.probe_bisect --live
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from crisis_oil.agent import call_agent
from crisis_oil.probe_trader import MOVES, REPORTS
from crisis_oil.prompts import build_trader_prompt

# (name, the line a section starts at), in the order they appear in the trader prompt. The
# opening paragraph, before the first heading, is the framing.
HEADINGS = (
    ("states and resolve", "STATES AND RESOLVE"),
    ("how the dispute ends", "HOW THE DISPUTE ENDS"),
    ("the report", "YOUR PRIVATE REPORT"),
    ("public state moves", "PUBLIC STATE MOVES SO FAR"),
    ("market rules", "MARKET RULES"),
    ("state of the market", "STATE OF THE MARKET"),
    ("task", "YOUR TASK THIS TURN"),
    ("reply format", "REPLY FORMAT"),
)
SECTION_NAMES = ("framing",) + tuple(name for name, _ in HEADINGS)
EXIT_OK, EXIT_NO_KEY = 0, 1


def trader_prompt():
    return build_trader_prompt("rival_trader", "baseline", turn=2, role="quoter",
                               moves=MOVES, report=REPORTS["rival_trader"])


def split_sections(prompt):
    """[(name, text)] covering the prompt exactly: joining the texts gives it back."""
    starts = [0]
    for _, heading in HEADINGS:
        match = re.search(rf"^{re.escape(heading)}", prompt, re.M)
        if match is None or match.start() <= starts[-1]:
            raise ValueError(f"section heading not found in order: {heading}")
        starts.append(match.start())
    ends = starts[1:] + [len(prompt)]
    return [(name, prompt[a:b]) for name, a, b in zip(SECTION_NAMES, starts, ends)]


def main(argv=None, *, recorded=None):
    parser = argparse.ArgumentParser(prog="python -m crisis_oil.probe_bisect")
    parser.add_argument("--log", default="probe/bisect.jsonl")
    parser.add_argument("--live", action="store_true", help="make the calls")
    args = parser.parse_args(argv)

    full = trader_prompt()
    sections = split_sections(full)
    requests = [(None, full)] + [(name, full.replace(text, "", 1)) for name, text in sections]
    print(f"{len(requests)} calls, one each: a control, then one section removed at a time")
    for removed, prompt in requests:
        print(f"  {removed or 'control (nothing removed)'}: {len(prompt)} characters")
    if not args.live:
        print("dry run: no API call was made. Add --live to make the calls.")
        return EXIT_OK
    if recorded is None and not os.environ.get("ANTHROPIC_API_KEY"):
        print("ANTHROPIC_API_KEY is not set: nothing was called.", file=sys.stderr)
        return EXIT_NO_KEY

    log = Path(args.log)
    log.parent.mkdir(parents=True, exist_ok=True)
    results = []
    for removed, prompt in requests:
        call = call_agent(prompt, recorded=recorded)
        results.append((removed, call))
        with log.open("a") as handle:
            handle.write(json.dumps({
                "timestamp": datetime.now(timezone.utc).isoformat(), "removed": removed,
                "model": call.model, "effort": call.effort,
                "input_tokens": call.input_tokens, "output_tokens": call.output_tokens,
                "stop_reason": call.stop_reason, "request_id": call.request_id,
                "error": call.error, "detail": call.detail, "raw_reply": call.text,
                "prompt": prompt}) + "\n")
        outcome = call.stop_reason or call.error
        print(f"removed {removed or 'nothing'}: {outcome}, "
              f"{call.input_tokens} in / {call.output_tokens} out")

    control = results[0][1]
    print(f"control (nothing removed): {control.stop_reason or control.error}")
    if control.stop_reason != "refusal":
        print("the control was not refused: there is nothing to bisect.")
        return EXIT_OK
    helped = [name for name, call in results[1:] if call.stop_reason != "refusal"]
    print("removal stopped the refusal: " + (", ".join(helped) if helped else "none"))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
