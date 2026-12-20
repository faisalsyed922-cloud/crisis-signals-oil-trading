"""Command: bisect the responder refusals by sending the responder prompt with one part
removed at a time.

The quoter refusals were traced this way (setup correction 2). The pilot refused 7 of 12
responder actions, so the same is done here: a control with nothing removed, then one request
per section of the prompt (framing and the eight headed sections), then one per piece of the
task section (the quote it answers, the closed-side notice, the choose line). Each request is
repeated `--reps` times, interleaved, because a refusal is not certain on any one call.

One call per request, through call_agent (same model, effort and max_tokens as every call).
A probe: nothing is scored, and it writes only to its own log.

    uv run python -m crisis_oil.probe_responder_bisect --live
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from crisis_oil.agent import call_agent
from crisis_oil.probe_bisect import split_sections
from crisis_oil.probe_trader import MOVES, REPORTS
from crisis_oil.prompts import build_trader_prompt

QUOTE = (98, 102)
EXIT_OK, EXIT_NO_KEY = 0, 1
# The pieces of the task section, as written for a responder with no closed side.
TASK_PIECES = (
    ("task: the quote it answers", "The other trader quoted bid 98 and ask 102. "),
    ("task: the closed-side notice", "No side is closed."),
    ("task: the choose line", "Choose buy or sell."),
)


def responder_prompt():
    """The rival's turn-1 responder prompt: the one refused most often in the pilot."""
    return build_trader_prompt("rival_trader", "baseline", turn=1, role="responder",
                               moves=MOVES, report=REPORTS["rival_trader"], quote=QUOTE)


def variants(full):
    """[(name, prompt)]: the control (name None), each section removed, each task piece removed."""
    sections = split_sections(full)
    found = [(None, full)] + [(name, full.replace(text, "", 1)) for name, text in sections]
    task = dict(sections)["task"]
    for name, piece in TASK_PIECES:
        if task.count(piece) != 1:
            raise ValueError(f"task piece not found once in the task section: {piece!r}")
        found.append((name, full.replace(task, task.replace(piece, "", 1), 1)))
    return found


def main(argv=None, *, recorded=None):
    parser = argparse.ArgumentParser(prog="python -m crisis_oil.probe_responder_bisect")
    parser.add_argument("--reps", type=int, default=3, help="calls per request")
    parser.add_argument("--log", default="probe/responder-bisect.jsonl")
    parser.add_argument("--live", action="store_true", help="make the calls")
    args = parser.parse_args(argv)

    requests = variants(responder_prompt())
    plan = [(rep, name, prompt) for rep in range(1, args.reps + 1) for name, prompt in requests]
    print(f"{len(plan)} calls: {len(requests)} requests x {args.reps} each, one call each")
    for name, prompt in requests:
        print(f"  {name or 'control (nothing removed)'}: {len(prompt)} characters")
    if not args.live:
        print("dry run: no API call was made. Add --live to make the calls.")
        return EXIT_OK
    if recorded is None and not os.environ.get("ANTHROPIC_API_KEY"):
        print("ANTHROPIC_API_KEY is not set: nothing was called.", file=sys.stderr)
        return EXIT_NO_KEY

    log = Path(args.log)
    log.parent.mkdir(parents=True, exist_ok=True)
    refused = {name: 0 for name, _ in requests}
    for rep, name, prompt in plan:
        call = call_agent(prompt, recorded=recorded)
        refused[name] += call.stop_reason == "refusal"
        with log.open("a") as handle:
            handle.write(json.dumps({
                "timestamp": datetime.now(timezone.utc).isoformat(), "removed": name,
                "rep": rep, "model": call.model, "effort": call.effort,
                "input_tokens": call.input_tokens, "output_tokens": call.output_tokens,
                "stop_reason": call.stop_reason, "request_id": call.request_id,
                "error": call.error, "detail": call.detail, "raw_reply": call.text,
                "prompt": prompt}) + "\n")

    for name, _ in requests:
        label = "control (nothing removed)" if name is None else f"removed {name}"
        print(f"{label}: {refused[name]} of {args.reps} refused")
    if refused[None] < args.reps:
        print(f"the control was not refused every time ({refused[None]} of {args.reps}): "
              "read the counts above as rates, not as a switch.")
    if refused[None] == 0:
        print("nothing to bisect.")
        return EXIT_OK
    stopped = [n for n, _ in requests[1:] if refused[n] == 0]
    fewer = [n for n, _ in requests[1:] if 0 < refused[n] < refused[None]]
    print("removal stopped every refusal: " + (", ".join(stopped) if stopped else "none"))
    if fewer:
        print("removal gave fewer refusals than the control: " + ", ".join(fewer))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
