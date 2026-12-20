"""The batch runner on a fake agent. No model, no API key, no cost."""

import csv
import io
import json
from pathlib import Path

import pytest

from crisis_oil.budget import BudgetGuard
from crisis_oil.match import Scenario
from crisis_oil.batch import main as batch_main
from crisis_oil.batch import run_batch, run_pilot

MOVE_SETS = [
    [("statement", "statement")] * 4,
    [("statement", "statement"), ("mobilization", "statement"),
     ("mobilization", "statement"), ("strike", "statement")],
    [("red_line", "statement"), ("statement", "statement"),
     ("mobilization", "statement"), ("back_down", "statement")],
    [("mobilization", "statement"), ("mobilization", "mobilization"),
     ("mobilization", "mobilization"), ("mobilization", "statement")],
    [("mobilization", "statement"), ("back_down", "statement"),
     ("statement", "statement"), ("statement", "statement")],
]
SCENARIOS = [
    Scenario(name=f"scenario-{n}", seed=n, resolves=("determined", "bluffing"), moves=moves,
             reports={"focal_trader": (1, "determined"), "rival_trader": (2, "bluffing")},
             real_crisis=f"made-up crisis {n} (source: none)")
    for n, moves in enumerate(MOVE_SETS, start=1)
]


class FakeAgent:
    """Quotes 98/102 when asked to quote, buys when asked to respond. Counts its calls."""

    def __init__(self, input_tokens=100, output_tokens=50):
        self.calls = 0
        self.prompts = []
        self.tokens = (input_tokens, output_tokens)

    def __call__(self, prompt):
        self.calls += 1
        self.prompts.append(prompt)
        quoting = "The other trader quoted bid" not in prompt
        action = {"bid": 98, "ask": 102} if quoting else {"action": "buy"}
        model = None
        if '"predicted_report": "<' in prompt:
            model = {"predicted_report": "determined", "confidence": 60}
        text = json.dumps({
            "private_thought": {"evidence": "a short thought here", "p_conflict": 0.4},
            "opponent_model": model,
            "strategy": {"plan": "hold", "changed": False, "reason": "", "event_turn": None},
            "public_action": action,
        })
        return {"text": text, "input_tokens": self.tokens[0], "output_tokens": self.tokens[1],
                "stop_reason": "end_turn", "request_id": f"req_{self.calls}"}


def guard(**kwargs):
    return BudgetGuard(input_usd_per_million=1.0, output_usd_per_million=5.0, **kwargs)


def lines_of(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_a_batch_plays_every_scenario_and_replicate_into_its_condition_folder(tmp_path):
    agent = FakeAgent()
    result = run_batch("baseline", SCENARIOS, recorded=agent, guard=guard(),
                       trace_root=tmp_path, worst_case_cost=0.01)
    assert result.stopped is False
    files = sorted((tmp_path / "baseline").glob("*.jsonl"))
    assert len(files) == 20  # 5 scenarios x 4 replicates
    assert not (tmp_path / "tom").exists()
    for path in files:
        lines = lines_of(path)
        assert len(lines) == 8  # 4 turns x 2 traders
        assert lines[-1]["complete"] is True
    assert agent.calls == 20 * 8


def test_all_three_conditions_use_the_same_scenarios_seeds_and_rival_prompts(tmp_path):
    seen = {}
    for condition in ("baseline", "tom", "tom-playbook"):
        agent = FakeAgent()
        run_batch(condition, SCENARIOS, recorded=agent, guard=guard(), trace_root=tmp_path,
                  worst_case_cost=0.01)
        for path in (tmp_path / condition).glob("*.jsonl"):
            for line in lines_of(path):
                key = (line["scenario"], line["seed"], line["replicate"])
                seen.setdefault(key, {})[condition] = seen.get(key, {}).get(condition, 0) + 1
    assert len(seen) == 20
    assert all(set(counts) == {"baseline", "tom", "tom-playbook"} for counts in seen.values())
    assert all(counts["baseline"] == counts["tom"] == counts["tom-playbook"] == 8
               for counts in seen.values())


def test_budget_stop_before_a_match_that_could_pass_the_floor_marks_it_incomplete(tmp_path):
    # Balance 7.30, floor 7.25. A match costs 8 calls x 0.0035 = 0.028; the guard assumes a
    # worst case of 0.03. The first match starts (7.27 >= 7.25); after it the balance is
    # 7.272, and 7.272 - 0.03 is below the floor, so the second is refused.
    agent = FakeAgent(input_tokens=1000, output_tokens=500)
    g = guard(start_balance=7.30, floor_balance=7.25)
    result = run_batch("baseline", SCENARIOS, recorded=agent, guard=g, trace_root=tmp_path,
                       worst_case_cost=0.03)
    assert result.stopped is True
    files = sorted((tmp_path / "baseline").glob("*.jsonl"))
    assert len(files) == 2
    first, stopped = (lines_of(p) for p in files)
    assert len(first) == 8 and first[-1]["complete"] is True
    assert len(stopped) == 1
    assert stopped[0]["action_result"] == "infrastructure_error"
    assert stopped[0]["raw_reply"] == "budget_stop"
    assert stopped[0]["complete"] is False
    assert stopped[0]["input_tokens"] == 0 and stopped[0]["output_tokens"] == 0
    assert agent.calls == 8  # nothing was called for the refused match


def test_resume_plays_nothing_that_is_already_complete(tmp_path):
    run_batch("baseline", SCENARIOS, recorded=FakeAgent(), guard=guard(), trace_root=tmp_path,
              worst_case_cost=0.01)
    before = {p: p.read_text() for p in (tmp_path / "baseline").glob("*.jsonl")}
    again = FakeAgent()
    g = guard()
    result = run_batch("baseline", SCENARIOS, recorded=again, guard=g, trace_root=tmp_path,
                       worst_case_cost=0.01)
    assert again.calls == 0
    assert result.stopped is False
    assert before == {p: p.read_text() for p in (tmp_path / "baseline").glob("*.jsonl")}
    # The money already spent is still counted: 160 calls x 0.00035.
    assert round(g.spent, 6) == round(160 * 350 / 1_000_000, 6)


def test_resume_after_a_budget_stop_reruns_only_the_refused_matches(tmp_path):
    first = FakeAgent(input_tokens=1000, output_tokens=500)
    run_batch("baseline", SCENARIOS, recorded=first, guard=guard(start_balance=7.30),
              trace_root=tmp_path, worst_case_cost=0.03)
    assert first.calls == 8
    paid = (tmp_path / "baseline" / "scenario-1-baseline-r1.jsonl").read_text()
    second = FakeAgent()
    result = run_batch("baseline", SCENARIOS, recorded=second, guard=guard(),
                       trace_root=tmp_path, worst_case_cost=0.01)
    assert result.stopped is False
    assert second.calls == 19 * 8  # the one paid-for match is not replayed
    assert (tmp_path / "baseline" / "scenario-1-baseline-r1.jsonl").read_text() == paid
    for path in (tmp_path / "baseline").glob("*.jsonl"):
        assert len(lines_of(path)) == 8


def test_a_match_that_broke_mid_way_is_not_replayed(tmp_path):
    class Breaks(FakeAgent):
        def __call__(self, prompt):
            if self.calls == 2:
                self.calls += 1
                raise ConnectionError("service fault")
            return super().__call__(prompt)

    run_batch("baseline", SCENARIOS[:1], recorded=Breaks(), guard=guard(),
              trace_root=tmp_path, worst_case_cost=0.01)
    broken = tmp_path / "baseline" / "scenario-1-baseline-r1.jsonl"
    assert lines_of(broken)[-1]["complete"] is False
    kept = broken.read_text()
    again = FakeAgent()
    run_batch("baseline", SCENARIOS[:1], recorded=again, guard=guard(), trace_root=tmp_path,
              worst_case_cost=0.01)
    assert broken.read_text() == kept  # no second call for a failed action
    assert again.calls == 0  # the other three replicates were complete in the first run


def test_each_batch_writes_one_ledger_row_with_spend_before_and_after(tmp_path):
    ledger = tmp_path / "usage-ledger.csv"
    ledger.write_text("date,session_id,stage,model,minutes,spend_before_usd,"
                      "spend_after_usd,stop_or_reset,notes\n")
    g = guard()
    g.spent = 1.5  # money already spent by earlier work
    run_batch("tom", SCENARIOS, recorded=FakeAgent(), guard=g, trace_root=tmp_path / "m",
              worst_case_cost=0.01, ledger_path=ledger)
    rows = ledger.read_text().splitlines()
    assert len(rows) == 2
    row = next(csv.DictReader(io.StringIO("\n".join(rows))))
    assert row["stage"] == "batch tom"
    assert row["model"] == "claude-haiku-5-5"
    assert float(row["spend_before_usd"]) == 1.5
    assert float(row["spend_after_usd"]) == round(1.5 + 160 * 350 / 1_000_000, 6)
    assert row["stop_or_reset"] == ""


def test_a_budget_stop_is_noted_in_the_ledger_row(tmp_path):
    ledger = tmp_path / "usage-ledger.csv"
    run_batch("baseline", SCENARIOS, recorded=FakeAgent(1000, 500),
              guard=guard(start_balance=7.30), trace_root=tmp_path / "m",
              worst_case_cost=0.03, ledger_path=ledger)
    row = list(csv.DictReader(ledger.read_text().splitlines()))[-1]
    assert row["stop_or_reset"] == "budget stop"


def test_a_resumed_batch_row_counts_only_the_money_of_this_run(tmp_path):
    ledger = tmp_path / "usage-ledger.csv"
    run_batch("baseline", SCENARIOS[:1], recorded=FakeAgent(), guard=guard(),
              trace_root=tmp_path / "m", worst_case_cost=0.01)  # 4 matches, no row
    run_batch("baseline", SCENARIOS, recorded=FakeAgent(), guard=guard(),
              trace_root=tmp_path / "m", worst_case_cost=0.01, ledger_path=ledger)
    row = list(csv.DictReader(ledger.read_text().splitlines()))[-1]
    new_spend = 16 * 8 * 350 / 1_000_000
    assert round(float(row["spend_after_usd"]) - float(row["spend_before_usd"]), 6) == \
        round(new_spend, 6)


def test_the_pilot_plays_one_match_per_condition_into_the_pilot_folder(tmp_path):
    agent = FakeAgent(1000, 500)
    report = run_pilot(SCENARIOS, recorded=agent, guard=guard(), trace_root=tmp_path / "pilot")
    files = sorted(str(p.relative_to(tmp_path)) for p in (tmp_path / "pilot").glob("*/*.jsonl"))
    assert files == [
        "pilot/baseline/scenario-1-baseline-r1.jsonl",
        "pilot/tom-playbook/scenario-1-tom-playbook-r1.jsonl",
        "pilot/tom/scenario-1-tom-r1.jsonl",
    ]
    assert agent.calls == 3 * 8
    assert set(report.cost_per_match) == {"baseline", "tom", "tom-playbook"}
    assert all(round(c, 6) == round(8 * 3500 / 1_000_000, 6)
               for c in report.cost_per_match.values())
    assert round(report.projected_60, 6) == round(60 * 0.028, 6)


def test_the_pilot_projection_is_checked_against_the_budget_with_a_20_percent_reserve(tmp_path):
    cheap = run_pilot(SCENARIOS, recorded=FakeAgent(1000, 500), guard=guard(),
                      trace_root=tmp_path / "a")
    assert cheap.fits_budget is True  # 60 x 0.028 x 1.2 = 2.02 <= 9
    dear = run_pilot(SCENARIOS, recorded=FakeAgent(200_000, 20_000), guard=guard(),
                     trace_root=tmp_path / "b")
    assert dear.fits_budget is False  # 60 x 2.4 x 1.2 is far above 9


SCENARIO_DIR = Path(__file__).resolve().parent.parent / "scenarios"


def cli(tmp_path, *extra, recorded=None):
    argv = ["--input-price", "1", "--output-price", "5", "--matches-root", str(tmp_path / "m"),
            "--scenario-dir", str(SCENARIO_DIR), "--ledger", str(tmp_path / "ledger.csv"),
            *extra]
    return batch_main(argv, recorded=recorded or FakeAgent())


def test_the_command_plays_one_condition_into_matches_condition(tmp_path, capsys):
    code = cli(tmp_path, "--condition", "tom", "--worst-case-cost", "0.05")
    assert code == 0
    assert len(list((tmp_path / "m" / "tom").glob("*.jsonl"))) == 20
    assert not (tmp_path / "m" / "baseline").exists()
    assert (tmp_path / "ledger.csv").exists()


def test_the_command_pilot_writes_three_matches_to_matches_pilot_and_reports_cost(
        tmp_path, capsys):
    code = cli(tmp_path, "--pilot")
    assert code == 0
    assert len(list((tmp_path / "m" / "pilot").glob("*/*.jsonl"))) == 3
    assert not (tmp_path / "m" / "baseline").exists()
    out = capsys.readouterr().out
    assert "cost per match" in out and "x 60" in out


def test_the_command_has_no_default_token_price(tmp_path):
    with pytest.raises(SystemExit):
        batch_main(["--condition", "tom", "--worst-case-cost", "0.05",
                    "--matches-root", str(tmp_path)], recorded=FakeAgent())


def test_the_command_counts_money_already_spent_by_other_conditions_and_the_pilot(tmp_path):
    cli(tmp_path, "--pilot")  # 3 matches under m/pilot
    cli(tmp_path, "--condition", "baseline", "--worst-case-cost", "0.05")
    rows = list(csv.DictReader((tmp_path / "ledger.csv").read_text().splitlines()))
    pilot_spend = 3 * 8 * 350 / 1_000_000
    assert float(rows[-1]["spend_before_usd"]) == round(pilot_spend, 6)
