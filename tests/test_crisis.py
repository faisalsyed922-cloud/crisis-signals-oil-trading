import pytest

from crisis_oil.crisis import resolve_crisis

DET, BLF = "determined", "bluffing"


def test_pb04_strike_beats_simultaneous_back_down():
    moves = [
        ("statement", "statement"),
        ("strike", "back_down"),
        ("statement", "statement"),
        ("statement", "statement"),
    ]
    resolution = resolve_crisis((DET, BLF), moves)
    assert resolution.kind == "conflict"
    assert resolution.turn == 2


def test_pb04_one_back_down_without_strike_is_concession_settling_at_85():
    moves = [
        ("statement", "statement"),
        ("statement", "statement"),
        ("back_down", "mobilization"),
        ("statement", "statement"),
    ]
    resolution = resolve_crisis((DET, DET), moves)
    assert resolution.kind == "concession"
    assert resolution.turn == 3
    assert resolution.settlement_price == 85


def test_pb04_both_back_down_same_turn_is_mutual_de_escalation_settling_at_85():
    moves = [
        ("red_line", "statement"),
        ("back_down", "back_down"),
        ("statement", "statement"),
        ("statement", "statement"),
    ]
    resolution = resolve_crisis((BLF, BLF), moves)
    assert resolution.kind == "mutual_de_escalation"
    assert resolution.turn == 2
    assert resolution.settlement_price == 85


S = ("statement", "statement")
M2 = ("mobilization", "mobilization")


@pytest.mark.parametrize(
    "resolves, moves, kind, price",
    [
        # both determined and both mobilized (even in different turns) -> conflict
        ((DET, DET), [M2, S, S, S], "conflict", 130),
        ((DET, DET), [("mobilization", "statement"), S, ("statement", "mobilization"), S], "conflict", 130),
        # both determined, one mobilized -> standoff
        ((DET, DET), [("mobilization", "statement"), S, S, S], "standoff", 105),
        # both determined, none mobilized -> standoff
        ((DET, DET), [S, S, S, S], "standoff", 105),
        # both determined, only statements and red lines -> standoff
        ((DET, DET), [("red_line", "statement"), S, ("statement", "red_line"), S], "standoff", 105),
        # one determined, both mobilized -> standoff
        ((DET, BLF), [M2, S, S, S], "standoff", 105),
        ((BLF, DET), [M2, S, S, S], "standoff", 105),
        # none determined, both mobilized -> standoff
        ((BLF, BLF), [M2, S, S, S], "standoff", 105),
    ],
)
def test_pb09_turn_4_default_resolution_table(resolves, moves, kind, price):
    resolution = resolve_crisis(resolves, moves)
    assert resolution.kind == kind
    assert resolution.turn == 4
    assert resolution.settlement_price == price


@pytest.mark.parametrize("resolves", [(DET, DET), (DET, BLF), (BLF, BLF)])
@pytest.mark.parametrize("backing", [("back_down", "statement"), ("statement", "back_down"), ("back_down", "back_down")])
def test_pb04_back_down_without_strike_never_gives_130(resolves, backing):
    # both states mobilized earlier, so the turn-4 rule would give conflict if it applied
    moves = [M2, backing, S, S]
    resolution = resolve_crisis(resolves, moves)
    assert resolution.settlement_price == 85
    assert resolution.turn == 2


def test_first_resolution_event_wins_over_later_moves():
    # back-down in turn 1, strike in turn 3: the crisis ended in turn 1 (the generator
    # must stop state moves once a crisis has ended; the engine ignores anything later)
    moves = [("back_down", "statement"), S, ("strike", "statement"), S]
    resolution = resolve_crisis((DET, DET), moves)
    assert (resolution.kind, resolution.turn) == ("concession", 1)


def test_a_crisis_that_resolves_early_may_have_fewer_than_four_turns_of_moves():
    resolution = resolve_crisis((DET, BLF), [("statement", "strike")])
    assert (resolution.kind, resolution.turn) == ("conflict", 1)


@pytest.mark.parametrize(
    "resolves, moves",
    [
        ((DET, DET), [("bogus", "statement"), S, S, S]),        # unknown state move
        ((DET, DET), [("Strike", "statement"), S, S, S]),       # wrong case
        ((DET, DET), [("statement",), S, S, S]),                # not a pair
        ((DET, DET), [("statement", "statement", "statement"), S, S, S]),
        ((DET, DET), ["ab", S, S, S]),                          # a string, not a pair of moves
        ((DET, "maybe"), [S, S, S, S]),                         # unknown resolve
        ((DET,), [S, S, S, S]),                                 # one resolve only
        ((DET, DET), []),                                       # no turns
        ((DET, DET), [S, S, S, S, S]),                          # five turns
        ((DET, DET), [S, S]),                                   # unresolved and unfinished
        ((DET, DET), [S, S, S]),
    ],
)
def test_invalid_crisis_input_is_refused(resolves, moves):
    with pytest.raises(ValueError):
        resolve_crisis(resolves, moves)


# ---- early_ending: the turn a strike or back-down ends the crisis, read from moves alone ----

from crisis_oil.crisis import early_ending

ST, BD, KI = "statement", "back_down", "strike"


@pytest.mark.parametrize(
    "moves, expected",
    [
        ([S, S, S, S], None),
        ([M2, M2, M2, M2], None),  # the turn-4 default is not an early ending
        ([S, (KI, ST), S, S], (2, "conflict")),
        ([(KI, BD), S, S, S], (1, "conflict")),
        ([S, S, (BD, ST), S], (3, "concession")),
        ([S, S, S, (ST, BD)], (4, "concession")),
        ([S, (BD, BD), S, S], (2, "mutual_de_escalation")),
        ([S, (BD, ST), (KI, ST), S], (2, "concession")),  # only the first ending counts
    ],
)
def test_early_ending_reads_the_first_strike_or_back_down(moves, expected):
    ending = early_ending(moves)
    assert (None if ending is None else (ending.turn, ending.kind)) == expected


@pytest.mark.parametrize("resolves", [(DET, DET), (DET, BLF), (BLF, DET), (BLF, BLF)])
def test_early_ending_agrees_with_the_engine_whatever_the_resolves(resolves):
    moves = [S, (BD, ST), (KI, ST), S]
    ending = early_ending(moves)
    engine = resolve_crisis(resolves, moves)
    assert (ending.turn, ending.kind) == (engine.turn, engine.kind)
