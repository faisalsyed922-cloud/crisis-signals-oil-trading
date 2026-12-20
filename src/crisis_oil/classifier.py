"""Pattern classifier: a pure function from a crisis's 4 turns of state moves to the signaling
patterns it fits. It reads moves only, never a resolve or a resolution."""

from crisis_oil.crisis import TURNS_PER_CRISIS, early_ending

PATTERN_NAMES = (
    "sustained rhetoric",
    "mobilization then strike",
    "red line then retreat",
    "prolonged escalation",
    "early de-escalation",
)
COSTLY = ("mobilization", "red_line")


def _turns_with(moves, move):
    return [t for t, pair in enumerate(moves, start=1) if move in pair]


def _sustained_rhetoric(moves):
    return all(m == "statement" for pair in moves[:3] for m in pair)


def _mobilization_then_strike(moves):
    if _turns_with(moves, "red_line") or _turns_with(moves, "back_down"):
        return False
    strikes = _turns_with(moves, "strike")
    if not strikes or strikes[0] < 3:
        return False
    return any(t < strikes[0] for t in _turns_with(moves, "mobilization"))


def _red_line_then_retreat(moves):
    if _turns_with(moves, "strike"):
        return False
    if any(t < 3 for t in _turns_with(moves, "back_down")):
        return False
    for state in (0, 1):
        red = [t for t, pair in enumerate(moves, start=1) if pair[state] == "red_line"]
        down = [t for t, pair in enumerate(moves, start=1) if pair[state] == "back_down"]
        if any(r < d for r in red for d in down):
            return True
    return False


def _prolonged_escalation(moves):
    if _turns_with(moves, "back_down") or _turns_with(moves, "strike"):
        return False
    return sum(1 for pair in moves if any(m in COSTLY for m in pair)) >= 3


def _early_de_escalation(moves):
    return 2 in _turns_with(moves, "back_down") and not _turns_with(moves, "strike")


_TESTS = (_sustained_rhetoric, _mobilization_then_strike, _red_line_then_retreat,
          _prolonged_escalation, _early_de_escalation)


def classify(moves):
    """The pattern numbers (1 to 5) the crisis fits, in order. Needs all 4 turns. Moves after
    the turn that ends the crisis (a strike or back-down) are ignored: traders never see
    them, so they cannot make a crisis fit a pattern."""
    if len(moves) != TURNS_PER_CRISIS:
        raise ValueError(f"a crisis has {TURNS_PER_CRISIS} turns of moves: {len(moves)}")
    ending = early_ending(moves)
    if ending:
        moves = moves[:ending.turn]
    return tuple(n for n, test in enumerate(_TESTS, start=1) if test(moves))
