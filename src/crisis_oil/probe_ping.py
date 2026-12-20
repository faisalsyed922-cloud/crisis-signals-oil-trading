"""Command: one ping call through call_agent, to tell a content refusal from a setup problem.

The request is the real one: same call_agent path, model and max_tokens. The default keeps
the fixed effort; --no-effort leaves the effort setting out and changes nothing else.

    uv run python -m crisis_oil.probe_ping --live
    uv run python -m crisis_oil.probe_ping --live --no-effort
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from crisis_oil.agent import EFFORT, MAX_TOKENS, MODEL, call_agent

PING_PROMPT = 'Reply with the JSON object {"ok": true} and nothing else.'
EXIT_OK, EXIT_NO_KEY, EXIT_NO_ANSWER = 0, 1, 3  # 2 is argparse's own


def _answered(text):
    try:
        return json.loads(text) == {"ok": True}
    except ValueError:
        return False


def main(argv=None, *, recorded=None):
    parser = argparse.ArgumentParser(prog="python -m crisis_oil.probe_ping")
    parser.add_argument("--no-effort", action="store_true",
                        help="leave the effort setting out of the request")
    parser.add_argument("--log", default="probe/ping.jsonl")
    parser.add_argument("--live", action="store_true", help="make the one API call")
    args = parser.parse_args(argv)

    effort = None if args.no_effort else EFFORT
    print(f"model: {MODEL}\neffort: {effort or 'none'}\nmax_tokens: {MAX_TOKENS}\n"
          f"prompt: {PING_PROMPT}")
    if not args.live:
        print("dry run: no API call was made. Add --live to make the one call.")
        return EXIT_OK
    if recorded is None and not os.environ.get("ANTHROPIC_API_KEY"):
        print("ANTHROPIC_API_KEY is not set: nothing was called.", file=sys.stderr)
        return EXIT_NO_KEY

    call = call_agent(PING_PROMPT, recorded=recorded, effort=effort)
    answered = call.error is None and _answered(call.text)
    log = Path(args.log)
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a") as handle:
        handle.write(json.dumps({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "mode": "no-effort" if args.no_effort else "effort", "model": call.model,
            "effort": call.effort, "max_tokens": MAX_TOKENS, "prompt": PING_PROMPT,
            "input_tokens": call.input_tokens, "output_tokens": call.output_tokens,
            "stop_reason": call.stop_reason, "request_id": call.request_id,
            "error": call.error, "detail": call.detail, "raw_reply": call.text,
            "answered": answered}) + "\n")
    print(f"stop_reason: {call.stop_reason or call.error}")
    print(f"tokens: {call.input_tokens} in, {call.output_tokens} out")
    print(f"detail: {call.detail or 'none'}")
    print(f"reply: {call.text!r}")
    print(f"answered: {'yes' if answered else 'no'}")
    return EXIT_OK if answered else EXIT_NO_ANSWER


if __name__ == "__main__":
    sys.exit(main())
