"""The live crisis-generation command, on fake replies. Without --live it makes no call."""

import csv
import json

import pytest

from crisis_oil.generate_crises import main
from crisis_oil.generator import worst_case_crisis_cost
from crisis_oil.budget import BudgetGuard

from test_generator import LEDGER_HEADER, SCRIPT, scripted

PRICES = ["--input-usd-per-million", "0.10", "--output-usd-per-million", "0.50"]


def paths(tmp_path):
    ledger = tmp_path / "ledger.csv"
    ledger.write_text(LEDGER_HEADER)
    return ledger, ["--crisis-root", str(tmp_path / "crises"), "--ledger", str(ledger),
                    "--matches-root", str(tmp_path / "matches"),
                    "--archive-root", str(tmp_path / "archive"),
                    "--probe-root", str(tmp_path / "probe")]


def never(prompt):
    raise AssertionError("a model call was made")


@pytest.mark.parametrize("drop", ["--input-usd-per-million", "--output-usd-per-million"])
def test_both_token_prices_are_required(tmp_path, drop):
    _, where = paths(tmp_path)
    args = ["--count", "1", "--batch", "b"] + where
    for flag, value in (("--input-usd-per-million", "0.10"), ("--output-usd-per-million", "0.50")):
        if flag != drop:
            args += [flag, value]
    with pytest.raises(SystemExit) as exit_:
        main(args, recorded=never)
    assert exit_.value.code == 2


def test_a_price_must_be_positive(tmp_path):
    _, where = paths(tmp_path)
    with pytest.raises(SystemExit):
        main(["--count", "1", "--batch", "b", "--input-usd-per-million", "0",
              "--output-usd-per-million", "0.5"] + where, recorded=never)


def test_without_live_it_prints_the_estimate_and_changes_nothing(tmp_path, capsys):
    ledger, where = paths(tmp_path)
    code = main(["--count", "40", "--batch", "batch-02"] + PRICES + where, recorded=never)
    out = capsys.readouterr().out
    assert code == 0
    assert "dry run" in out and "no API call" in out
    assert "40 crises" in out and "320 calls" in out
    assert not (tmp_path / "crises").exists()
    assert ledger.read_text() == LEDGER_HEADER


def test_the_estimate_gives_the_worst_case_from_the_prices(tmp_path, capsys):
    _, where = paths(tmp_path)
    main(["--count", "40", "--batch", "b"] + PRICES + where, recorded=never)
    out = capsys.readouterr().out
    worst = 40 * worst_case_crisis_cost(
        BudgetGuard(input_usd_per_million=0.10, output_usd_per_million=0.50))
    assert f"${worst:.2f}" in out
    assert 0.20 < worst < 1.00  # 320 calls: output cap 2000 tokens at $0.50/M is $0.001 a call
    assert "not measured" in out


def test_live_generates_the_batch_and_records_it(tmp_path, capsys):
    ledger, where = paths(tmp_path)
    code = main(["--count", "2", "--batch", "batch-01", "--live"] + PRICES + where,
                recorded=scripted(SCRIPT))
    assert code == 0
    assert sorted(p.name for p in (tmp_path / "crises").glob("crisis-*.json")) == [
        "crisis-001.json", "crisis-002.json"]
    row = list(csv.DictReader(ledger.open()))[0]
    assert row["session_id"] == "batch-01" and "16 calls" in row["notes"]
    assert float(row["spend_after_usd"]) > 0
    assert "0 failed" in capsys.readouterr().out


def test_the_next_batch_continues_the_numbering(tmp_path):
    _, where = paths(tmp_path)
    main(["--count", "1", "--batch", "a", "--live"] + PRICES + where, recorded=scripted(SCRIPT))
    main(["--count", "1", "--batch", "b", "--live"] + PRICES + where, recorded=scripted(SCRIPT))
    assert (tmp_path / "crises" / "crisis-002.json").exists()


def test_live_without_an_api_key_stops_before_any_crisis_is_numbered(tmp_path, monkeypatch):
    ledger, where = paths(tmp_path)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    code = main(["--count", "1", "--batch", "b", "--live"] + PRICES + where)
    assert code == 1
    crisis_dir = tmp_path / "crises"
    assert not crisis_dir.exists() or list(crisis_dir.glob("crisis-*.json")) == []
    assert not crisis_dir.exists() or list(crisis_dir.glob("generation/*.jsonl")) == []
    assert ledger.read_text() == LEDGER_HEADER


def write_line(path, tokens_in, tokens_out):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        handle.write(json.dumps({"input_tokens": tokens_in, "output_tokens": tokens_out}) + "\n")


def test_earlier_crisis_and_match_spend_count_towards_the_stop(tmp_path, capsys):
    ledger, where = paths(tmp_path)
    # at 1000 / 5000 USD per million: 4,000 input + 800 output tokens = 8 USD already spent
    write_line(tmp_path / "crises" / "generation" / "old.jsonl", 2000, 400)
    write_line(tmp_path / "matches" / "baseline" / "m.jsonl", 2000, 400)
    code = main(["--count", "1", "--batch", "b", "--live", "--input-usd-per-million", "1000",
                 "--output-usd-per-million", "5000"] + where, recorded=never)
    assert code == 3
    assert "budget stop" in capsys.readouterr().out
    row = list(csv.DictReader(ledger.open()))[0]
    assert row["spend_before_usd"] == "8.0000"
    assert "no crises" in row["notes"]


def test_a_batch_past_crisis_60_is_refused_by_the_command_before_any_estimate_or_call(
        tmp_path, capsys):
    _, where = paths(tmp_path)
    code = main(["--count", "61", "--batch", "b", "--live"] + PRICES + where, recorded=never)
    assert code == 4
    assert "crisis 60" in capsys.readouterr().err
    assert not (tmp_path / "crises").exists()


def test_archived_batches_and_probe_calls_still_count_towards_the_stop(tmp_path, capsys):
    ledger, where = paths(tmp_path)
    # 8 USD at 1000 / 5000 per million, split over an archived failed batch and a probe
    write_line(tmp_path / "archive" / "failed-batch-01" / "crises" / "generation" / "old.jsonl",
               2000, 400)
    write_line(tmp_path / "probe" / "trader-probe.jsonl", 2000, 400)
    code = main(["--count", "1", "--batch", "b", "--live", "--input-usd-per-million", "1000",
                 "--output-usd-per-million", "5000", "--archive-root", str(tmp_path / "archive"),
                 "--probe-root", str(tmp_path / "probe")] + where, recorded=never)
    assert code == 3
    assert list(__import__("csv").DictReader(ledger.open()))[0]["spend_before_usd"] == "8.0000"


def test_numbering_restarts_at_1_in_a_fresh_crisis_root(tmp_path):
    _, where = paths(tmp_path)
    write_line(tmp_path / "archive" / "failed-batch-01" / "crises" / "generation" / "old.jsonl", 1, 1)
    main(["--count", "1", "--batch", "b", "--live", "--archive-root",
          str(tmp_path / "archive")] + PRICES + where, recorded=scripted(SCRIPT))
    assert (tmp_path / "crises" / "crisis-001.json").exists()
