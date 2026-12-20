import importlib.util
import json
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "lift_trace_parts", Path(__file__).resolve().parent.parent / "tools" / "lift_trace_parts.py")
lift = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(lift)

PARTS = ("private_thought", "opponent_model", "strategy", "public_action")
REPLY = {"private_thought": {"evidence": "e"}, "opponent_model": None,
         "strategy": {"plan": "p"}, "public_action": {"action": "pass"}}


def _write(path, lines):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(x) + "\n" for x in lines))


def test_it_copies_the_parts_and_changes_nothing_else(tmp_path):
    ok = {"turn": 1, "parsed_reply": REPLY, "raw_reply": "{}", "price_after": 102.5}
    failed = {"turn": 2, "parsed_reply": None, "raw_reply": ""}
    path = tmp_path / "baseline" / "m.jsonl"
    _write(path, [ok, failed])
    lift.main(["--matches", str(tmp_path)])
    lines = [json.loads(x) for x in path.read_text().splitlines()]
    assert [{k: v for k, v in l.items() if k not in PARTS} for l in lines] == [ok, failed]
    assert {p: lines[0][p] for p in PARTS} == REPLY
    assert all(lines[1][p] is None for p in PARTS)


def test_a_second_run_changes_nothing(tmp_path):
    path = tmp_path / "tom" / "m.jsonl"
    _write(path, [{"turn": 1, "parsed_reply": REPLY}])
    lift.main(["--matches", str(tmp_path)])
    once = path.read_bytes()
    lift.main(["--matches", str(tmp_path)])
    assert path.read_bytes() == once
