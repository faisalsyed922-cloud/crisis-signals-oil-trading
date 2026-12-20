import pytest

from crisis_oil.classifier import PATTERN_NAMES, classify

S = ("statement", "statement")
M1 = ("mobilization", "statement")
M2 = ("mobilization", "mobilization")
R1 = ("red_line", "statement")
B1 = ("back_down", "statement")
K1 = ("strike", "statement")


def test_pattern_names_are_in_the_fixed_order():
    assert PATTERN_NAMES == (
        "sustained rhetoric",
        "mobilization then strike",
        "red line then retreat",
        "prolonged escalation",
        "early de-escalation",
    )


@pytest.mark.parametrize(
    "moves, patterns",
    [
        # 1 sustained rhetoric: only statements in turns 1 to 3, turn 4 free
        ([S, S, S, S], (1,)),
        ([S, S, S, M1], (1,)),
        ([S, S, M1, S], ()),
        ([S, S, S, K1], (1,)),
        # 2 mobilization, no red line, no back-down, then a strike in turn 3 or 4
        ([S, M1, K1, S], (2,)),
        ([M1, S, S, K1], (2,)),
        ([S, S, K1, S], ()),                                   # no mobilization before the strike
        ([S, S, M1, K1], (2,)),
        ([M1, S, ("strike", "red_line"), S], ()),               # red line in the strike turn
        ([M1, R1, K1, S], ()),                                  # a red line rules it out
        ([M1, S, ("strike", "back_down"), S], ()),              # a back-down rules it out
        ([K1, S, S, S], ()),                                    # strike before turn 3
        ([M1, K1, S, S], ()),                                   # strike in turn 2: not pattern 2
        ([S, S, K1, M1], ()),                                   # mobilization only after the strike
        # 3 red line then retreat: same state, red line first, back down in turn 3 or 4, no strike
        ([R1, S, B1, S], (3,)),
        ([S, R1, S, B1], (3,)),
        ([S, R1, ("statement", "mobilization"), ("back_down", "statement")], (3,)),
        ([R1, S, ("statement", "back_down"), S], ()),           # the other state backs down
        ([S, B1, R1, S], (5,)),                                 # back-down before the red line
        ([R1, B1, S, S], (5,)),                                 # back-down in turn 2, not 3 or 4
        ([R1, S, ("back_down", "strike"), S], ()),              # a strike rules out pattern 3
        ([B1, R1, S, B1], ()),                                  # back-down in turn 1: only pattern 5
        # 4 prolonged escalation: mobilization or red line in 3+ turns, no back-down, no strike
        ([M1, R1, M2, S], (4,)),
        ([S, M1, M1, M1], (4,)),
        ([M1, S, R1, M1], (4,)),
        ([M1, M1, S, S], ()),                                   # only 2 turns
        ([M1, M1, M1, K1], (2,)),                               # a strike rules out 4; it is pattern 2
        ([M1, M1, M1, B1], ()),                                 # a back-down rules it out
        # 5 early de-escalation: back-down in turn 2, no strike
        ([S, B1, S, S], (5,)),
        ([S, ("statement", "back_down"), M1, M1], (5,)),
        ([S, ("back_down", "back_down"), S, S], (5,)),
        ([S, B1, K1, S], (5,)),                                 # a strike after the end is ignored
        ([S, S, B1, K1], ()),                                   # ends in turn 3: no pattern
        ([B1, S, S, S], ()),                                    # back-down in turn 1 only
        ([K1, B1, S, S], ()),
        # moves after the crisis ended (a strike or back-down) never change the pattern
        ([R1, S, B1, K1], (3,)),
        ([M1, S, K1, B1], (2,)),
        ([M1, S, K1, R1], (2,)),
        ([R1, S, B1, ("statement", "strike")], (3,)),
        # nothing fits
        ([M1, S, S, S], ()),
    ],
)
def test_classify_table(moves, patterns):
    assert classify(moves) == patterns


def test_classify_needs_four_turns():
    with pytest.raises(ValueError):
        classify([S, S, S])
