"""JSONL trace: one file per match, one line per attempted action, in a condition folder."""

import json
import re
from pathlib import Path

CONDITIONS = ("baseline", "tom", "tom-playbook")
TURNS_PER_MATCH = 4
LINES_PER_COMPLETE_MATCH = 2 * TURNS_PER_MATCH

MANUAL_FIELDS = (
    "match_id", "scenario", "seed", "replicate", "turn", "agent", "model", "effort",
    "input_tokens", "output_tokens", "stop_reason", "timestamp", "request_id",
)
ADDED_FIELDS = (
    "condition", "role", "prompt", "raw_reply", "parsed_reply", "action_result",
    "price_after", "positions_after",
)
REQUIRED_FIELDS = MANUAL_FIELDS + ADDED_FIELDS
# Written when they apply: how the reply was parsed, whether the tokens are an estimate, and
# `auto_pass` (true only on a responder line written by code, with no model call), and
# `detail` (what the response held besides text: block types and the refusal's stop_details).
OPTIONAL_FIELDS = ("parser", "tokens_estimated", "auto_pass", "detail")
# Added to the last line of a match only.
FINAL_FIELDS = (
    "outcome", "focal_pnl", "settlement_price", "resolution", "complete", "always_buy_pnl",
)
# The only line fields a trader's own mind or report can sit in. `parsed_reply` holds both
# private parts (see REPLY_PRIVATE_PARTS) and the public action.
LINE_PRIVATE_FIELDS = ("prompt", "raw_reply", "parsed_reply")
REPLY_PRIVATE_PARTS = ("private_thought", "opponent_model", "strategy")
REPLY_PUBLIC_PARTS = ("public_action",)
# The manual puts the four parts of the action record at the top level of each line.
# `add` copies them there from `parsed_reply`, which stays as it was. A failed action has
# no parsed reply, so all four are null (a null public action marks the failure).
PART_FIELDS = REPLY_PRIVATE_PARTS + REPLY_PUBLIC_PARTS


def lift_parts(parsed_reply):
    """The four parts of a reply as top-level line fields; all None when there is no reply."""
    parsed = parsed_reply if isinstance(parsed_reply, dict) else {}
    return {part: parsed.get(part) for part in PART_FIELDS}

# An Anthropic key: `sk-ant-` plus a long body, not preceded by a word character, so
# ordinary hyphenated text such as "risk-ant-..." or "desk-ant-..." is left alone.
KEY_SHAPE = re.compile(r"(?<![A-Za-z0-9_\-])sk-ant-[A-Za-z0-9_\-]{20,}")
REDACTED = "[REDACTED]"


def _redact(value):
    if isinstance(value, str):
        return KEY_SHAPE.sub(REDACTED, value)
    if isinstance(value, dict):
        return {_redact(k): _redact(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_redact(v) for v in value]
    return value


def scan_for_keys(root):
    """Paths of files under `root` that hold a key-shaped string."""
    hits = []
    for path in sorted(Path(root).rglob("*")):
        if path.is_file():
            try:
                text = path.read_text(errors="ignore")
            except OSError:
                continue
            if KEY_SHAPE.search(text):
                hits.append(path)
    return hits


class MatchTrace:
    def __init__(self, path):
        self.path = path
        self._lines = 0

    def add(self, line):
        """Append one attempted action. Written to disk at once, so a crash keeps it."""
        missing = [f for f in REQUIRED_FIELDS if f not in line]
        if missing:
            raise ValueError(f"trace line is missing fields: {', '.join(missing)}")
        line = {**line, **lift_parts(line["parsed_reply"])}
        with self.path.open("a") as handle:
            handle.write(json.dumps(_redact(line)) + "\n")
        self._lines += 1

    def close(self, *, focal_pnl, settlement_price, resolution, complete, always_buy_pnl):
        """Put the FINAL_FIELDS on the last line. `outcome` is the focal trader's P&L."""
        if self._lines == 0:
            raise ValueError("a match with no lines has no last line to close")
        if complete and self._lines != LINES_PER_COMPLETE_MATCH:
            raise ValueError(
                f"a complete match has {LINES_PER_COMPLETE_MATCH} lines, got {self._lines}"
            )
        lines = self.path.read_text().splitlines()
        last = json.loads(lines[-1])
        values = {
            "outcome": focal_pnl,
            "focal_pnl": focal_pnl,
            "settlement_price": settlement_price,
            "resolution": resolution,
            "complete": complete,
            "always_buy_pnl": always_buy_pnl,
        }
        last.update({field: values[field] for field in FINAL_FIELDS})
        lines[-1] = json.dumps(_redact(last))
        self.path.write_text("\n".join(lines) + "\n")


class TraceWriter:
    def __init__(self, root):
        self.root = Path(root)

    def open_match(self, condition, match_id):
        if condition not in CONDITIONS:
            raise ValueError(f"condition must be one of {CONDITIONS}, got {condition!r}")
        folder = self.root / condition
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{match_id}.jsonl"
        try:
            path.touch(exist_ok=False)  # never overwrite an existing trace
        except FileExistsError:
            raise FileExistsError(f"trace already exists, refusing to overwrite: {path}") from None
        return MatchTrace(path)
