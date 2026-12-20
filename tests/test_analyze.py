"""The analysis on hand-built traces with known answers. No model, no API key."""

import csv
import importlib.util
import re
from pathlib import Path

import pytest

from crisis_oil.analyze import build_summary, interval, plot_replicates
from crisis_oil.analyze import main as analyze_main
from trace_builders import turn, write_crisis, write_match, write_scenario

REFERENCE = Path(__file__).resolve().parent.parent / "tools" / "fp_intervals.py"
needs_reference = pytest.mark.skipif(
    not REFERENCE.exists(), reason="the course's reference script is not redistributed here")
CONDITIONS = ("baseline", "tom", "tom-playbook")
QUIET = [turn("focal" if t % 2 else "rival", 98, 102, "pass") for t in range(1, 5)]
MOVES = [["statement", "statement"]] * 4


def reference():
    spec = importlib.util.spec_from_file_location("fp_intervals", REFERENCE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def setup_world(tmp_path, outcomes, *, scenarios=("s1", "s2"), replicates=(1, 2),
                resolution="standoff", turns=QUIET, overrides=None, **match_kwargs):
    """outcomes[condition][(scenario, replicate)] -> number. `overrides` maps
    (condition, scenario, replicate) to keyword arguments of write_match for that match."""
    overrides = overrides or {}
    for seed, name in enumerate(scenarios, start=1):
        write_scenario(tmp_path / "scenarios", name, seed, MOVES, ["determined", "bluffing"],
                       {"focal_trader": {"state": 1, "value": "determined", "correct": True},
                        "rival_trader": {"state": 2, "value": "bluffing", "correct": True}})
    for condition in CONDITIONS:
        for seed, name in enumerate(scenarios, start=1):
            for replicate in replicates:
                kwargs = {"turns": turns, "resolution": resolution, **match_kwargs,
                          **overrides.get((condition, name, replicate), {})}
                write_match(tmp_path / "matches", condition, name, seed, replicate,
                            kwargs.pop("turns"),
                            outcome=outcomes[condition][(name, replicate)], **kwargs)
    return tmp_path / "matches", tmp_path / "scenarios", tmp_path / "crises"


def summary(tmp_path, outcomes, **kwargs):
    matches, scenarios, crises = setup_world(tmp_path, outcomes, **kwargs)
    return {row["row"]: row for row in build_summary(matches, scenarios, crises)}


BASE = {("s1", 1): 2, ("s1", 2): 4, ("s2", 1): 0, ("s2", 2): 2}
TOM = {("s1", 1): 3, ("s1", 2): 5, ("s2", 1): 1, ("s2", 2): 3}
OUTCOMES = {"baseline": BASE, "tom": TOM, "tom-playbook": TOM}


@needs_reference
def test_the_five_outcome_rows_have_the_estimates_and_intervals_of_the_reference(tmp_path):
    rows = summary(tmp_path, OUTCOMES)
    assert rows["baseline"]["estimate"] == 2.0
    assert rows["tom"]["estimate"] == 3.0
    assert rows["tom-playbook"]["estimate"] == 3.0
    assert rows["tom minus baseline"]["estimate"] == 1.0
    assert rows["tom-playbook minus tom"]["estimate"] == 0.0
    assert rows["tom minus baseline"]["excludes_zero"] == "yes"
    assert rows["tom-playbook minus tom"]["excludes_zero"] == "no"
    assert rows["baseline"]["n"] == 4 and rows["tom minus baseline"]["n"] == 4
    ref = reference()
    data = [{"condition": c, "scenario": s, "seed": 1 if s == "s1" else 2, "replicate": r,
             "outcome": v} for c in CONDITIONS for (s, r), v in OUTCOMES[c].items()]
    expected = {name: (n, mean, low, high) for name, n, mean, low, high
                in ref.outcome_rows(data)}
    for name in ("baseline", "tom", "tom-playbook", "tom minus baseline",
                 "tom-playbook minus tom"):
        n, mean, low, high = expected[name]
        got = rows[name]
        assert (got["n"], got["estimate"], got["ci_low"], got["ci_high"]) == (n, mean, low, high)


@needs_reference
def test_the_interval_matches_the_reference_on_uneven_groups():
    groups = [[1.0, 2.0, 5.0], [0.0, 4.0], [3.0, 3.5, 9.0, -2.0]]
    assert interval(groups) == reference().interval(groups)


def test_parse_rate_failed_actions_and_the_error_counts(tmp_path):
    broken = [turn("focal", 98, 102, "pass"),
              turn("rival", 98, 102, "pass", focal_status="parse_failure"),
              turn("focal", 98, 102, "pass", rival_status="rejected_order"),
              turn("rival", 98, 102, "pass", rival_status="infrastructure_error")]
    rows = summary(tmp_path, OUTCOMES, overrides={
        ("baseline", "s1", 1): {"turns": broken},
        ("tom", "s1", 1): {"auto_pass_turns": (2,)},
    })
    assert (rows["parse rate"]["n"], rows["parse rate"]["count"]) == (96, 94)
    assert rows["parse rate"]["estimate"] == 94 / 96
    assert rows["parse rate"]["failed_actions"] == 2
    assert (rows["parse rate baseline"]["n"], rows["parse rate baseline"]["count"]) == (32, 30)
    assert rows["baseline"]["failed_actions"] == 2
    assert rows["tom"]["failed_actions"] == 0
    assert rows["rejected orders baseline"]["count"] == 1
    assert rows["infrastructure errors baseline"]["count"] == 1
    assert rows["infrastructure errors tom"]["count"] == 0
    assert rows["auto_pass tom"]["count"] == 1
    assert rows["auto_pass baseline"]["count"] == 0


def test_every_row_is_repeated_without_the_incomplete_matches(tmp_path):
    rows = summary(tmp_path, OUTCOMES, overrides={
        ("baseline", "s1", 1): {"complete": False}})
    assert rows["baseline"]["n"] == 4  # the incomplete match stays in the required rows
    assert rows["baseline (complete only)"]["n"] == 3
    assert rows["baseline (complete only)"]["estimate"] == 2.0
    assert rows["tom (complete only)"]["n"] == 4
    assert rows["tom minus baseline"]["n"] == 4
    assert rows["tom minus baseline (complete only)"]["n"] == 3
    assert rows["tom minus baseline (complete only)"]["estimate"] == 1.0
    assert rows["parse rate (complete only)"]["n"] == 88  # 11 matches x 8 lines


def turns_with_p(p):
    return [turn("focal" if t % 2 else "rival", 98, 102, "pass", p=p) for t in range(1, 5)]


def test_brier_score_on_p_conflict_by_condition_skips_auto_pass_lines(tmp_path):
    overrides = {}
    for name in ("s1", "s2"):
        for r in (1, 2):
            overrides[("baseline", name, r)] = {"turns": turns_with_p(0.8)}
            overrides[("tom", name, r)] = {"turns": turns_with_p(0.5)}
            overrides[("tom-playbook", name, r)] = {"turns": turns_with_p(1.0)}
    overrides[("tom", "s1", 1)]["auto_pass_turns"] = (2,)  # the focal responder, no p
    rows = summary(tmp_path, OUTCOMES, resolution="conflict", overrides=overrides)
    assert rows["brier baseline"]["n"] == 16
    assert rows["brier baseline"]["estimate"] == pytest.approx(0.04)
    assert rows["brier tom"]["n"] == 15
    assert rows["brier tom"]["estimate"] == pytest.approx(0.25)
    assert rows["brier tom-playbook"]["estimate"] == pytest.approx(0.0)


def test_brier_scores_a_standoff_against_zero(tmp_path):
    overrides = {(c, n, r): {"turns": turns_with_p(0.3)} for c in CONDITIONS
                 for n in ("s1", "s2") for r in (1, 2)}
    rows = summary(tmp_path, OUTCOMES, resolution="standoff", overrides=overrides)
    assert rows["brier baseline"]["estimate"] == pytest.approx(0.09)


HIT_TURNS = [  # truth: the rival reports "bluffing"
    turn("focal", 98, 102, "buy", predict="determined"),             # naive: bluffing (no quote to compare)
    turn("rival", 99, 103, "pass", predict="bluffing"),              # naive: bluffing (first rival quote)
    turn("focal", 98, 102, "pass", predict=None, changed=True),      # no guess -> a miss
    turn("rival", 101, 105, "pass", predict="bluffing"),             # rival rose -> naive: determined
]


def hit_world(tmp_path):
    overrides = {}
    for name in ("s1", "s2"):
        for r in (1, 2):
            overrides[("tom", name, r)] = {"turns": HIT_TURNS}
            overrides[("tom-playbook", name, r)] = {"turns": [
                {**t, "predict": "bluffing", "changed": False} for t in HIT_TURNS]}
    # one focal reply broke: not scorable for either method
    overrides[("tom-playbook", "s2", 2)]["turns"] = [
        *overrides[("tom-playbook", "s2", 2)]["turns"][:3],
        {**overrides[("tom-playbook", "s2", 2)]["turns"][3],
         "focal_status": "infrastructure_error"}]
    overrides[("tom", "s1", 2)] = {"turns": [{**t, "changed": False} for t in HIT_TURNS]}
    return summary(tmp_path, OUTCOMES, overrides=overrides)


def test_hit_rate_is_exact_equality_with_the_rivals_report_against_the_naive_guess(tmp_path):
    rows = hit_world(tmp_path)
    assert (rows["hit rate tom"]["n"], rows["hit rate tom"]["count"]) == (16, 8)
    assert rows["hit rate tom"]["estimate"] == 0.5
    assert (rows["naive hit rate tom"]["n"], rows["naive hit rate tom"]["count"]) == (16, 12)
    assert rows["naive hit rate tom"]["estimate"] == 0.75
    assert rows["hit rate tom-playbook"]["n"] == 15
    assert rows["hit rate tom-playbook"]["count"] == 15
    assert rows["naive hit rate tom-playbook"]["count"] == 12
    assert "unscorable 1" in rows["hit rate tom-playbook"]["notes"]
    assert rows["hit rate tom minus naive"]["estimate"] == -0.25
    assert "hit rate baseline" not in rows  # only the two ToM conditions are scored


def test_strategy_changes_per_tom_batch_count_matches_with_a_valid_change(tmp_path):
    rows = hit_world(tmp_path)
    assert (rows["strategy changes tom"]["n"], rows["strategy changes tom"]["count"]) == (4, 3)
    assert rows["strategy changes tom"]["estimate"] == 0.75
    assert rows["strategy changes tom-playbook"]["count"] == 0


S, M, R, X, B = "statement", "mobilization", "red_line", "strike", "back_down"
Q = [S, S]


def crisis(directory, number, moves, resolves=("determined", "determined"), **kwargs):
    write_crisis(directory, number, [list(m) for m in moves], list(resolves), **kwargs)


def mispricing_world(tmp_path):
    crises = tmp_path / "crises"
    crisis(crises, 1, [Q, [M, S], Q, [X, S]])
    crisis(crises, 2, [Q, [M, S], Q, Q], ("determined", "bluffing"))
    crisis(crises, 3, [Q, Q, [R, S], Q], ("bluffing", "bluffing"))
    crisis(crises, 4, [Q, Q, [R, S], [X, S]])
    crisis(crises, 5, [Q, Q, Q, Q], ("bluffing", "bluffing"))
    crisis(crises, 6, [Q, [X, S], Q, Q])
    crisis(crises, 7, [Q, Q, [B, S], Q])
    crisis(crises, 8, [Q, [M, S], Q, [X, S]], development=True)  # never counted
    crisis(crises, 9, [Q, [M, S], Q, [X, S]], status="failed")  # never counted
    scenarios = {"s1": [Q, [M, S], [R, S], [X, S]], "s2": [Q, Q, Q, Q]}
    reports = {"focal_trader": {"state": 1, "value": "determined", "correct": True},
               "rival_trader": {"state": 2, "value": "bluffing", "correct": True}}
    for seed, (name, moves) in enumerate(scenarios.items(), start=1):
        write_scenario(tmp_path / "scenarios", name, seed, moves, ["determined", "bluffing"],
                       reports)
    path = {"s1": [0.5, 0.7, 0.9, 1.0], "s2": [0.5, 0.4, 0.3, 0.3]}
    for condition in CONDITIONS:
        for seed, name in enumerate(scenarios, start=1):
            for replicate in (1, 2):
                turns = [turn("focal" if t % 2 else "rival", 98, 102, "pass", p=path[name][t - 1])
                         for t in range(1, 5)]
                write_match(tmp_path / "matches", condition, name, seed, replicate, turns,
                            resolution="conflict" if name == "s1" else "standoff", outcome=0.0)
    rows = build_summary(tmp_path / "matches", tmp_path / "scenarios", crises)
    return {row["row"]: row for row in rows}


def test_mispricing_is_update_minus_the_true_shift_of_the_same_turn_pooled_by_type(tmp_path):
    rows = mispricing_world(tmp_path)
    assert rows["mispricing mobilization baseline"]["n"] == 2
    assert rows["mispricing mobilization baseline"]["estimate"] == pytest.approx(0.2 - 1 / 14)
    assert rows["mispricing red_line baseline"]["n"] == 2
    assert rows["mispricing red_line baseline"]["estimate"] == pytest.approx(0.2 - 1 / 6)
    # statement: turns 2, 3, 4 of scenario s2 (2 replicates each): -0.1+5/28, -0.1-0, 0+0.4
    assert rows["mispricing statement baseline"]["n"] == 6
    assert rows["mispricing statement baseline"]["estimate"] == pytest.approx(
        ((-0.1 + 5 / 28) + (-0.1) + 0.4) / 3)
    assert rows["mispricing statement tom"]["n"] == 6  # every condition


def test_the_strike_turn_is_not_a_mispricing_observation(tmp_path):
    rows = mispricing_world(tmp_path)
    # s1 has a strike in turn 4: only its turns 2 and 3 count, two replicates each
    total = sum(rows[f"mispricing {t} baseline"]["n"] for t in ("statement", "mobilization",
                                                                 "red_line"))
    assert total == 2 + 2 + 6


def test_signal_separation_is_the_rate_of_costly_moves_determined_minus_bluffing(tmp_path):
    rows = mispricing_world(tmp_path)
    row = rows["signal separation"]
    assert row["n"] == 56  # 7 crises x 2 states x 4 turns; the development and failed ones out
    assert row["count"] == 4  # costly moves: mobilization or red line
    assert row["estimate"] == pytest.approx(3 / 36 - 1 / 20)
    assert "determined 3/36" in row["notes"] and "bluffing 1/20" in row["notes"]
    assert row["ci_low"] <= row["estimate"] <= row["ci_high"]
    again = {r["row"]: r for r in build_summary(
        tmp_path / "matches", tmp_path / "scenarios", tmp_path / "crises")}
    assert again["signal separation"] == row  # fixed seed, so reproducible


def test_always_buy_benchmark_rows_and_the_focal_difference(tmp_path):
    rows = summary(tmp_path, OUTCOMES, always_buy=1.0)
    assert rows["always-buy baseline"]["estimate"] == 1.0
    assert rows["always-buy baseline"]["n"] == 4
    assert rows["baseline minus always-buy"]["estimate"] == 1.0  # 2.0 - 1.0
    assert rows["tom minus always-buy"]["estimate"] == 2.0


def test_p_conflict_change_after_statement_only_turns_by_scenario_and_condition(tmp_path):
    rows = mispricing_world(tmp_path)
    name = "p_conflict change after statement-only turns s2 baseline"
    assert rows[name]["n"] == 6  # turns 2 to 4, 2 replicates
    assert rows[name]["estimate"] == pytest.approx((-0.1 - 0.1 + 0.0) / 3)
    assert rows[name]["ci_low"] == "N/A"  # one scenario cannot be resampled by scenario
    assert rows["p_conflict change after statement-only turns s1 tom"]["n"] == 0


def test_the_replicate_figure_has_one_point_per_match_and_both_figures_exist(tmp_path):
    matches, scenarios, crises = setup_world(tmp_path, OUTCOMES)
    out = tmp_path / "results"
    code = analyze_main(["--matches", str(matches), "--scenarios", str(scenarios),
                         "--crises", str(crises), "--out", str(out)])
    assert code == 0
    figures = out / "figures"
    assert (figures / "replicate_outcomes.png").stat().st_size > 0
    assert (figures / "mispricing_by_signal_type.png").stat().st_size > 0
    plotted = list(csv.DictReader((figures / "replicate_outcomes.csv").open()))
    assert len(plotted) == 12  # 2 scenarios x 2 replicates x 3 conditions
    assert {r["condition"] for r in plotted} == set(CONDITIONS)
    drawn = plot_replicates(
        [(r["scenario"], r["condition"], int(r["replicate"]), float(r["outcome"]))
         for r in plotted], tmp_path / "again.png")
    assert drawn == 12  # the points actually drawn on the axes, one per match


def test_the_summary_file_has_the_required_columns_and_every_printed_number_is_in_it(
        tmp_path, capsys):
    matches, scenarios, crises = setup_world(tmp_path, OUTCOMES)
    out = tmp_path / "results"
    analyze_main(["--matches", str(matches), "--scenarios", str(scenarios),
                  "--crises", str(crises), "--out", str(out)])
    text = (out / "summary.csv").read_text()
    header = text.splitlines()[0].split(",")
    for column in ("row", "n", "count", "estimate", "ci_low", "ci_high", "excludes_zero",
                   "failed_actions"):
        assert column in header
    assert len(header) == len(set(header))
    printed = capsys.readouterr().out
    numbers = re.findall(r"-?\d+\.\d+|-?\d+", printed)
    assert numbers, "the command prints its headline numbers"
    fields = {f for line in csv.reader(text.splitlines()) for f in line}
    assert all(n in fields for n in numbers)


def test_the_pilot_folder_is_never_read(tmp_path):
    matches, scenarios, crises = setup_world(tmp_path, OUTCOMES)
    write_match(matches / "pilot", "baseline", "s1", 1, 1, QUIET, resolution="standoff",
                outcome=99.0)
    rows = {r["row"]: r for r in build_summary(matches, scenarios, crises)}
    assert rows["baseline"]["n"] == 4 and rows["baseline"]["estimate"] == 2.0


def run_main(tmp_path, overrides=None):
    matches, scenarios, crises = setup_world(tmp_path, OUTCOMES, overrides=overrides)
    out = tmp_path / "results"
    assert analyze_main(["--matches", str(matches), "--scenarios", str(scenarios),
                         "--crises", str(crises), "--out", str(out)]) == 0
    summary_rows = {r["row"]: r for r in csv.DictReader((out / "summary.csv").open())}
    return out, summary_rows


def test_figure_2_is_mean_focal_pnl_by_condition_with_the_summary_intervals(tmp_path):
    out, rows = run_main(tmp_path)
    assert (out / "figures" / "mean_pnl_by_condition.png").stat().st_size > 0
    plotted = list(csv.DictReader((out / "figures" / "mean_pnl_by_condition.csv").open()))
    assert [r["condition"] for r in plotted] == list(CONDITIONS)
    for r in plotted:  # every plotted number is the summary file's, character for character
        source = rows[r["condition"]]
        assert (r["n"], r["estimate"], r["ci_low"], r["ci_high"]) == (
            source["n"], source["estimate"], source["ci_low"], source["ci_high"])
    assert float(plotted[0]["estimate"]) == 2.0  # baseline, by hand: (2+4+0+2)/4


def test_figure_3_is_tom_hit_rate_against_the_naive_guess_with_counts(tmp_path):
    overrides = {}
    for name in ("s1", "s2"):
        for r in (1, 2):
            overrides[("tom", name, r)] = {"turns": HIT_TURNS}
            overrides[("tom-playbook", name, r)] = {"turns": [
                {**t, "predict": "bluffing", "changed": False} for t in HIT_TURNS]}
    out, rows = run_main(tmp_path, overrides)
    assert (out / "figures" / "hit_rate_vs_naive.png").stat().st_size > 0
    plotted = list(csv.DictReader((out / "figures" / "hit_rate_vs_naive.csv").open()))
    assert [(r["condition"], r["method"], r["count"], r["n"]) for r in plotted] == [
        ("tom", "model", "8", "16"), ("tom", "naive", "12", "16"),
        ("tom-playbook", "model", "16", "16"), ("tom-playbook", "naive", "12", "16")]
    for r in plotted:
        source = rows[("hit rate " if r["method"] == "model" else "naive hit rate ")
                      + r["condition"]]
        assert (r["count"], r["n"], r["estimate"], r["ci_low"], r["ci_high"]) == (
            source["count"], source["n"], source["estimate"], source["ci_low"],
            source["ci_high"])


def test_the_new_figures_leave_the_summary_unchanged(tmp_path):
    matches, scenarios, crises = setup_world(tmp_path, OUTCOMES)
    before = [dict(r) for r in build_summary(matches, scenarios, crises)]
    out = tmp_path / "results"
    analyze_main(["--matches", str(matches), "--scenarios", str(scenarios),
                  "--crises", str(crises), "--out", str(out)])
    first = (out / "summary.csv").read_text()
    analyze_main(["--matches", str(matches), "--scenarios", str(scenarios),
                  "--crises", str(crises), "--out", str(out)])
    assert (out / "summary.csv").read_text() == first  # reproducible
    assert len(before) == len(first.splitlines()) - 1


CALIBRATION_TURNS = [  # truth: the rival reports "bluffing"; confidence is 0 to 100
    turn("focal", 98, 102, "buy", predict="determined", confidence=10),   # miss, bin 0-20
    turn("rival", 99, 103, "pass", predict="bluffing", confidence=20),    # hit, 20 is in 20-40
    turn("focal", 98, 102, "pass", predict="bluffing", confidence=100),   # hit, 100 is in 80-100
    turn("rival", 101, 105, "pass", predict=None),                        # no opponent model
]


def calibration_world(tmp_path):
    from crisis_oil.analyze import calibration_rows, load_matches, load_scenarios
    overrides = {}
    for name in ("s1", "s2"):
        for r in (1, 2):
            overrides[("tom", name, r)] = {"turns": CALIBRATION_TURNS}
            overrides[("tom-playbook", name, r)] = {"turns": [
                {**CALIBRATION_TURNS[0], "predict": "bluffing", "confidence": 55},
                *CALIBRATION_TURNS[1:]]}
    # an automatic pass is not a reply and is not binned
    overrides[("tom", "s2", 2)] = {"turns": CALIBRATION_TURNS, "auto_pass_turns": (2,)}
    matches, scenarios, crises = setup_world(tmp_path, OUTCOMES, overrides=overrides)
    return {(r["condition"], r["bin"]): r
            for r in calibration_rows(load_matches(matches), load_scenarios(scenarios))}


def test_calibration_bins_confidence_into_five_bins_per_tom_condition(tmp_path):
    rows = calibration_world(tmp_path)
    assert sorted({c for c, _ in rows}) == ["tom", "tom-playbook"]  # baseline has no model
    assert [b for c, b in rows if c == "tom"] == ["0-20", "20-40", "40-60", "60-80", "80-100"]


def test_calibration_counts_mean_confidence_and_hit_rate_per_bin_by_hand(tmp_path):
    rows = calibration_world(tmp_path)
    low = rows[("tom", "0-20")]
    assert (low["n"], low["hits"], low["mean_confidence"], low["hit_rate"]) == (4, 0, 10.0, 0.0)
    assert rows[("tom", "20-40")]["n"] == 3  # the automatic pass of one match is skipped
    assert rows[("tom", "20-40")]["hit_rate"] == 1.0
    top = rows[("tom", "80-100")]  # 100 falls in the last bin
    assert (top["n"], top["hits"], top["mean_confidence"]) == (4, 4, 100.0)
    assert rows[("tom", "40-60")]["n"] == 0 and rows[("tom", "40-60")]["hit_rate"] is None
    assert rows[("tom-playbook", "40-60")]["n"] == 4
    assert rows[("tom-playbook", "40-60")]["mean_confidence"] == 55.0
    assert rows[("tom-playbook", "0-20")]["n"] == 0  # its first reply now has confidence 55


def test_the_calibration_figure_and_csv_are_written_and_the_summary_is_unchanged(tmp_path):
    matches, scenarios, crises = setup_world(tmp_path, OUTCOMES)
    first, second = tmp_path / "r1", tmp_path / "r2"
    args = ["--matches", str(matches), "--scenarios", str(scenarios), "--crises", str(crises)]
    analyze_main([*args, "--out", str(first)])
    assert (first / "figures" / "calibration.png").stat().st_size > 0
    plotted = list(csv.DictReader((first / "figures" / "calibration.csv").open()))
    assert [(r["condition"], r["bin"]) for r in plotted][:2] == [("tom", "0-20"), ("tom", "20-40")]
    assert set(plotted[0]) == {"condition", "bin", "n", "mean_confidence", "hits", "hit_rate"}
    analyze_main([*args, "--out", str(second)])
    assert (first / "summary.csv").read_text() == (second / "summary.csv").read_text()


def _png_size(path):
    import struct
    return struct.unpack(">II", Path(path).read_bytes()[16:24])


def test_the_poster_figures_are_6_by_6_3_inches_at_300_dpi_and_the_regular_ones_are_unchanged(tmp_path):
    out, rows = run_main(tmp_path)
    poster = out / "figures" / "poster"
    assert _png_size(poster / "mean_pnl_by_condition.png") == (1800, 1890)
    assert _png_size(poster / "hit_rate_vs_naive.png") == (1800, 1890)
    assert _png_size(out / "figures" / "mean_pnl_by_condition.png") == (900, 675)  # 6 x 4.5 at 150
    assert _png_size(out / "figures" / "hit_rate_vs_naive.png") == (975, 675)  # 6.5 x 4.5 at 150


def test_the_poster_figures_draw_the_same_data_as_the_regular_ones(tmp_path):
    from crisis_oil.analyze import plot_hit_rates, plot_mean_pnl
    rows = list(build_summary(*setup_world(tmp_path, OUTCOMES)))
    assert plot_mean_pnl(rows, tmp_path / "a.png", poster=True) == plot_mean_pnl(rows, tmp_path / "b.png")
    assert plot_hit_rates(rows, tmp_path / "c.png", poster=True) == plot_hit_rates(rows, tmp_path / "d.png")
