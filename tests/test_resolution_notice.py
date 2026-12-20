"""After a crisis ends (a strike or back-down), traders see the ending event and one notice
of when and how it ended, never the state moves that follow. No model is called."""

import re

import pytest

from crisis_oil.leak import MatchFacts, find_leaks
from crisis_oil.prompts import build_state_prompt, build_trader_prompt

S = ("statement", "statement")
# The crisis ends in turn 2 with a concession. The moves of turns 3 and 4 were generated
# anyway; traders must never see them.
ENDED = [S, ("mobilization", "back_down"), ("red_line", "mobilization"), ("strike", "strike")]
RUNNING = [S, ("mobilization", "statement"), ("red_line", "mobilization"), S]
REPORT = (2, "bluffing")  # the rival trader's own report
CONDITIONS = ("baseline", "tom", "tom-playbook")


def prompt(moves, turn, agent="rival_trader", condition="baseline"):
    return build_trader_prompt(agent, condition, turn=turn, role="quoter", moves=moves,
                               report=REPORT)


def turn_lines(text):
    return [int(n) for n in re.findall(r"^Turn (\d) - State 1:", text, re.M)]


@pytest.mark.parametrize("condition", CONDITIONS)
@pytest.mark.parametrize("agent", ["focal_trader", "rival_trader"])
def test_traders_see_no_move_after_the_ending_turn(condition, agent):
    for turn in range(1, 5):
        text = prompt(ENDED, turn, agent, condition)
        assert turn_lines(text) == list(range(1, min(turn, 2) + 1)), (turn, condition)


@pytest.mark.parametrize("turn,notice", [(2, True), (3, True), (4, True), (1, False)])
def test_the_notice_says_when_and_how_the_crisis_ended_from_the_ending_turn_on(turn, notice):
    text = " ".join(prompt(ENDED, turn).split())
    expected = ("The dispute ended in turn 2 with a concession: one state backed down and "
                "neither struck. State moves after turn 2 are not shown.")
    assert (expected in text) is notice


@pytest.mark.parametrize("moves,sentence", [
    ([S, ("strike", "statement"), S, S], "ended in turn 2 with a conflict: a state struck."),
    ([S, S, ("back_down", "back_down"), S],
     "ended in turn 3 with a mutual de-escalation: both states backed down in the same turn "
     "and neither struck."),
])
def test_the_notice_names_each_kind_of_ending(moves, sentence):
    assert sentence in " ".join(prompt(moves, 4).split())


def test_a_crisis_with_no_early_ending_shows_every_move_and_no_notice():
    for turn in range(1, 5):
        text = prompt(RUNNING, turn)
        assert turn_lines(text) == list(range(1, turn + 1))
        assert "The dispute ended" not in text


def test_the_rival_prompt_is_the_same_in_every_condition_after_an_ending():
    texts = {prompt(ENDED, 3, "rival_trader", c) for c in CONDITIONS}
    assert len(texts) == 1


def test_state_agents_still_see_the_moves_they_made():
    # the generator keeps playing to turn 4, so a state agent's history is not cut
    text = build_state_prompt(1, "determined", turn=4, moves=ENDED[:3])
    assert [int(n) for n in re.findall(r"^Turn (\d) - State 1:", text, re.M)] == [1, 2, 3]


# ---- the leak checker --------------------------------------------------------------------

def facts(moves=ENDED):
    return MatchFacts(
        resolves=("determined", "bluffing"), moves=moves,
        reports={"focal_trader": (1, "bluffing"), "rival_trader": (2, "bluffing")},
        resolution="concession", settlement_price=85,
        real_crisis="Tanker attacks in a narrow gulf, 1987 (source: a made-up almanac, p. 12)")


@pytest.mark.parametrize("turn", [2, 3, 4])
def test_the_notice_is_not_a_leak_once_the_ending_turn_is_public(turn):
    assert find_leaks(prompt(ENDED, turn), "rival_trader", turn, facts()) == []


def test_the_notice_is_a_resolution_leak_before_the_ending_turn():
    leaked = prompt(RUNNING, 1) + "\n" + (
        "The dispute ended in turn 2 with a concession: one state backed down and neither "
        "struck. State moves after turn 2 are not shown.")
    assert "resolution" in find_leaks(leaked, "rival_trader", 1, facts())


@pytest.mark.parametrize("turn", [2, 3, 4])
def test_a_move_after_the_ending_turn_is_blocked_as_a_later_move(turn):
    leaked = prompt(ENDED, turn) + "\nTurn 3 - State 1: red_line; State 2: mobilization"
    assert "later_move" in find_leaks(leaked, "rival_trader", turn, facts())


def test_a_prompt_that_shows_the_whole_script_is_blocked_after_an_ending():
    # what the old builder produced: every move up to turn t, ignoring the ending
    lines = "\n".join(f"Turn {n} - State 1: {a}; State 2: {b}"
                      for n, (a, b) in enumerate(ENDED[:3], start=1))
    leaked = prompt(RUNNING, 3).replace(
        "\n".join(f"Turn {n} - State 1: {a}; State 2: {b}"
                  for n, (a, b) in enumerate(RUNNING[:3], start=1)), lines)
    assert "later_move" in find_leaks(leaked, "rival_trader", 3, facts())
