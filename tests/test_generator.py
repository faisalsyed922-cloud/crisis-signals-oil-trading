import json
import re

from crisis_oil.generator import generate_crisis

SCRIPT = [
    ("statement", "statement"),
    ("mobilization", "statement"),
    ("red_line", "mobilization"),
    ("back_down", "statement"),
]


def reply_for(move, thought, plan="plan", p=0.5):
    return {
        "text": json.dumps({
            "private_thought": {"text": thought, "p_conflict": p},
            "opponent_model": None,
            "strategy": {"plan": plan, "changed": False, "reason": "", "event_turn": None},
            "public_action": move,
        }),
        "input_tokens": 100, "output_tokens": 50, "stop_reason": "end_turn",
        "request_id": "req-fake",
    }


def scripted(script, seen=None, bad=None):
    """A fake agent: state s at turn t plays script[t-1][s-1]. `bad` maps (state, turn) to
    a raw text or a stop reason to return instead."""
    def recorded(prompt):
        state = int(re.search(r"You are State (\d)", prompt).group(1))
        turn = int(re.search(r"Turn (\d) of 4", prompt).group(1))
        if seen is not None:
            seen.append((state, turn, prompt))
        if bad and (state, turn) in bad:
            return bad[(state, turn)]
        return reply_for(script[turn - 1][state - 1],
                         f"SECRETTHOUGHT-s{state}-t{turn} weighing the chance of a back down")
    return recorded


def test_a_crisis_takes_eight_calls_one_per_state_per_turn(tmp_path):
    seen = []
    result = generate_crisis(1, recorded=scripted(SCRIPT, seen), root=tmp_path, batch="b1")
    assert sorted((s, t) for s, t, _ in seen) == [(s, t) for s in (1, 2) for t in (1, 2, 3, 4)]
    assert result.status == "complete"
    assert [tuple(m) for m in result.moves] == SCRIPT
    stored = json.loads((tmp_path / "crisis-001.json").read_text())
    assert stored["crisis"] == 1
    assert stored["development"] is True
    assert stored["status"] == "complete"
    assert [tuple(m) for m in stored["moves"]] == SCRIPT
    assert len(stored["resolves"]) == 2


def test_each_state_sees_only_its_own_resolve_and_earlier_turns(tmp_path):
    seen = []
    result = generate_crisis(2, recorded=scripted(SCRIPT, seen), root=tmp_path, batch="b1")
    own = {1: result.resolves[0], 2: result.resolves[1]}
    for state, turn, prompt in seen:
        assert re.findall(r"[Rr]esolve (?:is|was) (\w+)", prompt) == [own[state]]
        assert "intelligence report" not in prompt
        # simultaneous: turn t's own and the other state's moves are not yet public
        for later in range(turn, 5):
            assert not re.search(rf"\bTurn {later} ?- ?State", prompt)
        for earlier in range(1, turn):
            assert re.search(rf"\bTurn {earlier} ?- ?State", prompt)


def read_log(tmp_path, batch="b1"):
    return [json.loads(line) for line in
            (tmp_path / "generation" / f"{batch}.jsonl").read_text().splitlines()]


def test_generation_calls_use_the_trace_field_names_and_flag_development(tmp_path):
    generate_crisis(10, recorded=scripted(SCRIPT), root=tmp_path, batch="b1")
    generate_crisis(11, recorded=scripted(SCRIPT), root=tmp_path, batch="b1")
    lines = read_log(tmp_path)
    assert len(lines) == 16
    for field in ("match_id", "scenario", "seed", "replicate", "turn", "agent", "model",
                  "effort", "input_tokens", "output_tokens", "stop_reason", "timestamp",
                  "request_id"):
        assert field in lines[0]
    assert lines[0]["model"] == "claude-haiku-5-5"
    assert lines[0]["agent"] == "state_1" and lines[1]["agent"] == "state_2"
    assert lines[0]["match_id"] == "crisis-010" and lines[8]["match_id"] == "crisis-011"
    assert lines[0]["scenario"] is None  # a crisis is never named as a scenario
    assert [l["development"] for l in lines[:8]] == [True] * 8
    assert [l["development"] for l in lines[8:]] == [False] * 8
    assert json.loads((tmp_path / "crisis-010.json").read_text())["development"] is True
    assert json.loads((tmp_path / "crisis-011.json").read_text())["development"] is False


def test_a_state_agents_private_text_stays_in_the_generation_log_only(tmp_path):
    generate_crisis(12, recorded=scripted(SCRIPT), root=tmp_path, batch="b1")
    crisis_text = (tmp_path / "crisis-012.json").read_text()
    for needle in ("SECRETTHOUGHT", "weighing the chance", '"plan"', "p_conflict"):
        assert needle not in crisis_text
    log_text = (tmp_path / "generation" / "b1.jsonl").read_text()
    assert "SECRETTHOUGHT-s1-t1" in log_text  # the log keeps it for audit


def failing(kind):
    good = reply_for("statement", "t")
    if kind == "cut":
        return {**good, "stop_reason": "max_tokens", "text": good["text"][:20]}
    if kind == "refused":
        return {**good, "stop_reason": "refusal", "text": ""}
    if kind == "unreadable":
        return {**good, "text": "I would rather not say."}
    if kind == "bad move":
        return {"text": good["text"].replace('"statement"}', '"nuke"}'),
                **{k: good[k] for k in ("input_tokens", "output_tokens", "stop_reason",
                                        "request_id")}}
    raise AssertionError(kind)


import pytest


@pytest.mark.parametrize("kind", ["cut", "refused", "unreadable", "bad move"])
def test_a_failed_call_marks_the_crisis_failed_with_no_second_call(tmp_path, kind):
    seen = []
    bad = {(2, 2): failing(kind)}
    result = generate_crisis(13, recorded=scripted(SCRIPT, seen, bad), root=tmp_path,
                             batch="b1")
    assert result.status == "failed"
    assert len(seen) == 4  # turn 1 (2 calls), turn 2 state 1 and the failed state 2: no more
    assert result.moves is None and result.resolves is None
    stored = json.loads((tmp_path / "crisis-013.json").read_text())
    assert stored["status"] == "failed"
    assert stored["failure"]["turn"] == 2 and stored["failure"]["state"] == 2
    assert "moves" not in stored and "resolves" not in stored
    lines = read_log(tmp_path)
    assert len(lines) == 4
    assert lines[-1]["action_result"] == "parse_failure"
    assert [l["action_result"] for l in lines[:3]] == ["valid"] * 3


def test_a_crash_marks_the_crisis_failed_as_an_infrastructure_error(tmp_path):
    def recorded(prompt):
        raise RuntimeError("service fault")
    result = generate_crisis(14, recorded=recorded, root=tmp_path, batch="b1")
    assert result.status == "failed"
    assert result.failure["kind"] == "infrastructure_error"
    assert result.calls == 1


def test_an_existing_crisis_is_never_overwritten(tmp_path):
    generate_crisis(15, recorded=scripted(SCRIPT), root=tmp_path, batch="b1")
    with pytest.raises(FileExistsError):
        generate_crisis(15, recorded=scripted(SCRIPT), root=tmp_path, batch="b1")


def test_resolves_are_drawn_half_and_half_independently_from_the_crisis_number():
    from crisis_oil.generator import draw_resolves
    assert draw_resolves(7) == draw_resolves(7)
    draws = [draw_resolves(n) for n in range(1, 801)]
    for state in (0, 1):
        assert 0.45 < sum(d[state] == "determined" for d in draws) / 800 < 0.55
    both = sum(d == ("determined", "determined") for d in draws) / 800
    assert 0.20 < both < 0.30  # near 0.25 if independent


LEDGER_HEADER = ("date,session_id,stage,model,minutes,spend_before_usd,spend_after_usd,"
                 "stop_or_reset,notes\n")


def ledger(tmp_path):
    path = tmp_path / "ledger.csv"
    path.write_text(LEDGER_HEADER)
    return path


def test_a_batch_appends_one_ledger_row_with_calls_tokens_and_failures(tmp_path):
    import csv
    from crisis_oil.budget import BudgetGuard
    from crisis_oil.generator import generate_batch
    led = ledger(tmp_path)
    guard = BudgetGuard(input_usd_per_million=1.0, output_usd_per_million=5.0)
    bad = {(1, 1): failing("cut")}  # every crisis of this batch fails at its first call
    results = generate_batch(1, 3, recorded=scripted(SCRIPT, bad=bad), root=tmp_path / "c",
                             batch="batch-01", ledger_path=led, guard=guard)
    assert [r.number for r in results] == [1, 2, 3]
    rows = list(csv.DictReader(led.open()))
    assert len(rows) == 1
    row = rows[0]
    assert row["session_id"] == "batch-01"
    assert row["stage"] == "Crisis generation"
    assert row["model"] == "claude-haiku-5-5"
    assert row["spend_before_usd"] == "0.0000"
    # 3 failed crises, one call each: 3 x (100 input + 50 output tokens)
    assert float(row["spend_after_usd"]) == pytest.approx((300 * 1.0 + 150 * 5.0) / 1e6, abs=1e-4)
    for text in ("crises 1 to 3", "3 calls", "3 failed", "300 input tokens", "150 output tokens"):
        assert text in row["notes"]


def cheap_guard(**kw):
    from crisis_oil.budget import BudgetGuard
    # the Console prices of 2026-12-15, in USD per million tokens
    return BudgetGuard(input_usd_per_million=0.10, output_usd_per_million=0.50, **kw)


def test_a_batch_cannot_run_without_a_budget_guard(tmp_path):
    from crisis_oil.generator import generate_batch
    with pytest.raises(TypeError):
        generate_batch(1, 1, recorded=scripted(SCRIPT), root=tmp_path / "c", batch="x",
                       ledger_path=ledger(tmp_path))


def costly_guard(extra, **kw):
    """Prices high enough that one fake crisis (8 x 100 input, 8 x 50 output tokens) costs
    2.8 USD, with a balance that covers the worst case of one crisis plus `extra`."""
    from crisis_oil.budget import BudgetGuard, FLOOR_BALANCE
    from crisis_oil.generator import worst_case_crisis_cost
    guard = BudgetGuard(input_usd_per_million=1000.0, output_usd_per_million=5000.0, **kw)
    worst = worst_case_crisis_cost(guard)
    guard.start_balance = FLOOR_BALANCE + worst + extra
    return guard


def test_the_guard_is_checked_before_each_crisis_and_the_batch_stops_at_the_floor(tmp_path):
    import csv
    from crisis_oil.generator import generate_batch
    led = ledger(tmp_path)
    guard = costly_guard(extra=2.0)  # crisis 1 fits; after it spends 2.8, crisis 2 does not
    results = generate_batch(1, 3, recorded=scripted(SCRIPT), root=tmp_path / "c",
                             batch="batch-01", ledger_path=led, guard=guard)
    assert [r.number for r in results] == [1]
    assert sorted(p.name for p in (tmp_path / "c").glob("crisis-*.json")) == ["crisis-001.json"]
    row = list(csv.DictReader(led.open()))[0]
    assert row["stop_or_reset"] == "budget stop before crisis 2"
    assert "crises 1 to 1" in row["notes"] and "8 calls" in row["notes"]
    assert guard.balance >= 7.25 - 3.0  # a crisis was never started that could breach the floor


def test_no_crisis_starts_when_the_first_one_could_breach_the_floor(tmp_path):
    import csv
    from crisis_oil.generator import generate_batch
    led = ledger(tmp_path)
    guard = costly_guard(extra=-0.01)
    seen = []
    results = generate_batch(1, 2, recorded=scripted(SCRIPT, seen), root=tmp_path / "c",
                             batch="batch-01", ledger_path=led, guard=guard)
    assert results == [] and seen == []
    assert not list((tmp_path / "c").glob("crisis-*.json"))
    row = list(csv.DictReader(led.open()))[0]
    assert row["stop_or_reset"] == "budget stop before crisis 1"
    assert row["spend_before_usd"] == row["spend_after_usd"] == "0.0000"


def test_spend_already_on_the_guard_counts_towards_the_floor(tmp_path):
    from crisis_oil.generator import generate_batch
    guard = costly_guard(extra=1.0)
    guard.spent = 5.0  # earlier matches and crises
    results = generate_batch(1, 1, recorded=scripted(SCRIPT), root=tmp_path / "c",
                             batch="b", ledger_path=ledger(tmp_path), guard=guard)
    assert results == []


def test_the_worst_case_of_a_crisis_covers_what_the_fake_crisis_spent():
    from crisis_oil.generator import worst_case_crisis_cost
    guard = cheap_guard()
    actual = guard.cost(input_tokens=800, output_tokens=400)
    assert worst_case_crisis_cost(guard) > actual > 0


def test_crisis_numbers_are_sequential_across_batches(tmp_path):
    from crisis_oil.generator import generate_batch
    led = ledger(tmp_path)
    root = tmp_path / "c"
    with pytest.raises(ValueError):
        generate_batch(2, 1, recorded=scripted(SCRIPT), root=root, batch="x", ledger_path=led, guard=cheap_guard())
    generate_batch(1, 2, recorded=scripted(SCRIPT), root=root, batch="a", ledger_path=led, guard=cheap_guard())
    with pytest.raises(ValueError):
        generate_batch(4, 1, recorded=scripted(SCRIPT), root=root, batch="b", ledger_path=led, guard=cheap_guard())
    generate_batch(3, 1, recorded=scripted(SCRIPT), root=root, batch="b", ledger_path=led, guard=cheap_guard())
    assert sorted(p.name for p in root.glob("crisis-*.json")) == [
        "crisis-001.json", "crisis-002.json", "crisis-003.json"]


def test_crisis_counts_report_failed_crises(tmp_path):
    from crisis_oil.generator import crisis_counts, generate_batch
    led = ledger(tmp_path)
    root = tmp_path / "c"
    generate_batch(1, 9, recorded=scripted(SCRIPT), root=root, batch="a", ledger_path=led, guard=cheap_guard())
    bad = {(1, 1): failing("refused")}
    generate_batch(10, 2, recorded=scripted(SCRIPT, bad=bad), root=root, batch="b",
                   ledger_path=led, guard=cheap_guard())
    assert crisis_counts(root) == {
        "total": 11, "development": 10, "non_development": 1, "complete": 9, "failed": 2,
        "development_failed": 1, "non_development_failed": 1}


# ---- the generation caps: 10 development + 30 more, then at most two batches of 10 ----

def fill(root, upto):
    """Crises 1 to `upto` already on disk, in the generator's file format."""
    root.mkdir(parents=True, exist_ok=True)
    for n in range(1, upto + 1):
        (root / f"crisis-{n:03d}.json").write_text(json.dumps({
            "crisis": n, "development": n <= 10, "status": "complete",
            "resolves": ["determined", "bluffing"], "moves": [list(m) for m in SCRIPT]}))


def run_batch(tmp_path, first, count, seen=None):
    from crisis_oil.generator import generate_batch
    return generate_batch(first, count, recorded=scripted(SCRIPT, seen), root=tmp_path / "c",
                          batch="b", ledger_path=ledger(tmp_path), guard=cheap_guard())


def test_the_first_pass_may_run_up_to_crisis_40_in_any_batch_sizes(tmp_path):
    assert [r.number for r in run_batch(tmp_path, 1, 40)][-1] == 40


def test_a_first_pass_batch_may_not_run_past_crisis_40(tmp_path):
    seen = []
    with pytest.raises(ValueError, match="40"):
        run_batch(tmp_path, 1, 41, seen)
    assert seen == []  # refused before any call
    assert not (tmp_path / "c").exists() or not list((tmp_path / "c").glob("crisis-*.json"))


@pytest.mark.parametrize("have,first,count", [
    (40, 41, 10), (40, 41, 3), (50, 51, 10), (45, 46, 5),
])
def test_the_two_extra_batches_of_up_to_10_are_allowed(tmp_path, have, first, count):
    fill(tmp_path / "c", have)
    assert [r.number for r in run_batch(tmp_path, first, count)] == list(range(first, first + count))


@pytest.mark.parametrize("have,first,count", [
    (40, 41, 11),   # an extra batch is at most 10
    (45, 46, 6),    # crosses from the first extra batch into the second
    (60, 61, 1),    # past the cap
    (50, 51, 11),   # past crisis 60
])
def test_an_extra_batch_that_is_too_big_or_crosses_or_passes_60_is_refused(
        tmp_path, have, first, count):
    fill(tmp_path / "c", have)
    seen = []
    with pytest.raises(ValueError):
        run_batch(tmp_path, first, count, seen)
    assert seen == []


def test_every_generation_line_logs_the_call_detail_with_the_stop_category(tmp_path, monkeypatch):
    """A refused call's stop_details category must reach the log, not only the stop reason."""
    from crisis_oil import generator
    from crisis_oil.agent import AgentCall
    real = generator.guarded_call

    def refusing(prompt, **kw):
        call = real(prompt, **kw)
        if kw["agent"] == "state_2" and kw["turn"] == 2:
            return AgentCall("", 900, 40, "refusal", "r", detail="stop_details=category reasoning_extraction")
        return call
    monkeypatch.setattr(generator, "guarded_call", refusing)
    generate_crisis(11, recorded=scripted(SCRIPT), root=tmp_path, batch="b1")
    lines = read_log(tmp_path)
    assert all("detail" in l for l in lines)
    refused = [l for l in lines if l["stop_reason"] == "refusal"]
    assert len(refused) == 1 and "reasoning_extraction" in refused[0]["detail"]
    assert [l["detail"] for l in lines if l["stop_reason"] != "refusal"] == [""] * (len(lines) - 1)
