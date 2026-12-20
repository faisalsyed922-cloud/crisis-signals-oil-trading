import pytest

from crisis_oil.scenarios import choose_seed_block, draw_reports, report_value

TRADERS = ("focal_trader", "rival_trader")


def test_each_trader_reports_on_a_different_state():
    for seed in range(1, 60):
        draw = draw_reports(seed)
        assert {draw[t][0] for t in TRADERS} == {1, 2}


def test_the_draw_depends_on_the_seed_only_and_is_correct_about_70_percent():
    assert draw_reports(7) == draw_reports(7)
    draws = [draw_reports(s) for s in range(1, 2001)]
    for trader in TRADERS:
        right = sum(d[trader][1] for d in draws) / len(draws)
        assert 0.66 < right < 0.74


def test_a_report_is_the_true_resolve_when_correct_and_the_other_value_when_wrong():
    assert report_value("determined", True) == "determined"
    assert report_value("determined", False) == "bluffing"
    assert report_value("bluffing", True) == "bluffing"
    assert report_value("bluffing", False) == "determined"


def all_right(seed):
    return {t: (1 if t == "focal_trader" else 2, True) for t in TRADERS}


def test_seeds_one_to_five_are_used_when_each_trader_has_a_wrong_report():
    def draw(seed):
        right = seed != 3
        return {"focal_trader": (1, right), "rival_trader": (2, seed != 4)}
    assert choose_seed_block(draw=draw) == (1, 2, 3, 4, 5)


def test_the_next_block_is_tried_when_a_trader_has_no_wrong_report():
    def draw(seed):
        # block 1 (seeds 1 to 5): the rival is never wrong. Block 2 (6 to 10): the focal
        # trader is never wrong. Block 3 (11 to 15): both are wrong once.
        focal_wrong = seed in (3, 12)
        rival_wrong = seed in (14,)
        return {"focal_trader": (1, not focal_wrong), "rival_trader": (2, not rival_wrong)}
    assert choose_seed_block(draw=draw) == (11, 12, 13, 14, 15)


def test_the_real_draw_gives_a_block_where_both_traders_have_a_wrong_report():
    seeds = choose_seed_block()
    assert len(seeds) == 5 and seeds[0] % 5 == 1
    assert seeds == tuple(range(seeds[0], seeds[0] + 5))
    for trader in TRADERS:
        assert any(not draw_reports(s)[trader][1] for s in seeds)
    # and every earlier block fails
    for first in range(1, seeds[0], 5):
        block = range(first, first + 5)
        assert not all(any(not draw_reports(s)[t][1] for s in block) for t in TRADERS)


# ---- selection and scenario files ----

import json
from pathlib import Path

from crisis_oil.scenarios import NoCrisisFits, load_scenario, select_scenarios

REAL = Path(__file__).resolve().parents[1] / "notes" / "real-crises.md"
S = ("statement", "statement")
M1 = ("mobilization", "statement")
M2 = ("mobilization", "mobilization")
R1 = ("red_line", "statement")
B1 = ("back_down", "statement")
K1 = ("strike", "statement")
P1, P2, P3, P4, P5 = ([S, S, S, S], [S, M1, K1, S], [R1, S, B1, S], [M1, R1, M2, S],
                      [S, B1, S, S])
NONE = [M1, S, S, S]
PATTERN_SLUGS = ["sustained-rhetoric", "mobilization-then-strike", "red-line-then-retreat",
                 "prolonged-escalation", "early-de-escalation"]


def put(root, number, moves, resolves=("determined", "bluffing"), failed=False):
    root.mkdir(parents=True, exist_ok=True)
    record = {"crisis": number, "development": number <= 10}
    if failed:
        record.update(status="failed", failure={"turn": 1, "state": 1,
                                                "kind": "parse_failure", "reason": "x"})
    else:
        record.update(status="complete", resolves=list(resolves),
                      moves=[list(m) for m in moves])
    (root / f"crisis-{number:03d}.json").write_text(json.dumps(record))


def pool(root, **kw):
    for n in range(1, 11):
        put(root, n, P1)  # development crises fit pattern 1 but must never be chosen
    put(root, 11, NONE)
    for n, moves in ((12, P1), (13, P1), (14, P2), (15, P3), (16, P4), (17, P5), (18, P5)):
        put(root, n, moves, **kw)


def run(tmp_path, **kw):
    return select_scenarios(crisis_root=tmp_path / "c", scenario_dir=tmp_path / "s",
                            real_crises_path=REAL, **kw)


def stored(tmp_path):
    return [json.loads((tmp_path / "s" / f"{slug}.json").read_text()) for slug in PATTERN_SLUGS]


def test_selection_takes_the_lowest_numbered_non_development_crisis_per_pattern(tmp_path):
    pool(tmp_path / "c")
    run(tmp_path)
    files = stored(tmp_path)
    assert [f["crisis"] for f in files] == [12, 14, 15, 16, 17]
    assert [f["pattern"] for f in files] == [1, 2, 3, 4, 5]
    assert len({f["crisis"] for f in files}) == 5


def test_a_failed_crisis_is_never_selected(tmp_path):
    pool(tmp_path / "c")
    put(tmp_path / "c", 12, P1, failed=True)
    run(tmp_path)
    assert stored(tmp_path)[0]["crisis"] == 13


def test_no_fit_raises_and_writes_no_scenario(tmp_path):
    root = tmp_path / "c"
    pool(root)
    (root / "crisis-016.json").unlink()  # no prolonged escalation left
    with pytest.raises(NoCrisisFits) as err:
        run(tmp_path)
    assert "prolonged escalation" in str(err.value)
    assert not (tmp_path / "s").exists() or not list((tmp_path / "s").glob("*.json"))


def test_crises_past_the_two_extra_batches_are_not_eligible(tmp_path):
    root = tmp_path / "c"
    pool(root)
    (root / "crisis-016.json").unlink()
    put(root, 61, P4)  # a 61st crisis would be a third extra batch
    with pytest.raises(NoCrisisFits):
        run(tmp_path)
    put(root, 60, P4)
    run(tmp_path)
    assert stored(tmp_path)[3]["crisis"] == 60


def test_selection_does_not_look_at_resolves(tmp_path):
    pool(tmp_path / "c", resolves=("determined", "determined"))
    run(tmp_path)
    first = [f["crisis"] for f in stored(tmp_path)]
    other = tmp_path / "other"
    pool(other / "c", resolves=("bluffing", "bluffing"))
    select_scenarios(crisis_root=other / "c", scenario_dir=other / "s", real_crises_path=REAL)
    assert [json.loads((other / "s" / f"{s}.json").read_text())["crisis"]
            for s in PATTERN_SLUGS] == first


def test_a_scenario_file_holds_the_design_fields(tmp_path):
    pool(tmp_path / "c")
    run(tmp_path)
    files = stored(tmp_path)
    seeds = choose_seed_block()
    assert [f["seed"] for f in files] == list(seeds)
    first = files[0]
    assert first["name"] == "sustained-rhetoric"
    assert first["pattern_name"] == "sustained rhetoric"
    assert first["real_crisis"].startswith("US-Iran tensions over the Strait of Hormuz (July 2018)")
    assert "R45281" in first["source"] and first["source"].count("http") == 1
    assert files[4]["real_crisis"].startswith("US-Iran naval detention incident")
    assert len({f["real_crisis"] for f in files}) == 5
    for f in files:
        resolves = f["resolves"]
        assert len(resolves) == 2
        draw = draw_reports(f["seed"])
        for trader in TRADERS:
            state, correct = draw[trader]
            held = f["reports"][trader]
            assert held == {"state": state, "value": report_value(resolves[state - 1], correct),
                            "correct": correct}
        assert f["reports"]["focal_trader"]["state"] != f["reports"]["rival_trader"]["state"]
        assert "development" not in json.dumps(f).lower()
        assert f["crisis"] > 10


def test_a_frozen_scenario_is_never_overwritten(tmp_path):
    pool(tmp_path / "c")
    run(tmp_path)
    with pytest.raises(FileExistsError):
        run(tmp_path)


def test_load_scenario_gives_the_match_runner_its_scenario(tmp_path):
    from crisis_oil.match import Scenario
    from crisis_oil.crisis import resolve_crisis
    pool(tmp_path / "c")
    run(tmp_path)
    scenario = load_scenario(tmp_path / "s" / "mobilization-then-strike.json")
    assert isinstance(scenario, Scenario)
    assert scenario.name == "mobilization-then-strike"
    assert scenario.seed == choose_seed_block()[1]
    assert scenario.resolves == ("determined", "bluffing")
    assert [tuple(m) for m in scenario.moves] == P2
    assert set(scenario.reports) == set(TRADERS)
    assert all(isinstance(v, tuple) and len(v) == 2 for v in scenario.reports.values())
    assert scenario.real_crisis.startswith("Iraqi invasion of Kuwait (1990)")
    assert resolve_crisis(scenario.resolves, scenario.moves).kind == "conflict"
