from dataclasses import dataclass

STATE_MOVES = ("statement", "mobilization", "red_line", "back_down", "strike")
RESOLVES = ("determined", "bluffing")
TURNS_PER_CRISIS = 4
SETTLEMENT_PRICES = {"conflict": 130, "standoff": 105, "concession": 85,
                     "mutual_de_escalation": 85}


@dataclass(frozen=True)
class Resolution:
    kind: str
    turn: int

    @property
    def settlement_price(self):
        return SETTLEMENT_PRICES[self.kind]


def _validate(resolves, moves):
    if len(resolves) != 2 or any(r not in RESOLVES for r in resolves):
        raise ValueError(f"resolves must be two of {RESOLVES}: {resolves!r}")
    if not 1 <= len(moves) <= TURNS_PER_CRISIS:
        raise ValueError(f"a crisis has 1 to {TURNS_PER_CRISIS} turns of moves: {len(moves)}")
    for turn_moves in moves:
        if (isinstance(turn_moves, str) or len(turn_moves) != 2
                or any(m not in STATE_MOVES for m in turn_moves)):
            raise ValueError(f"each turn needs two of {STATE_MOVES}: {turn_moves!r}")


def resolve_crisis(resolves, moves):
    """First resolving event wins; state moves after it are not this function's concern."""
    _validate(resolves, moves)
    for turn, turn_moves in enumerate(moves, start=1):
        if "strike" in turn_moves:
            return Resolution("conflict", turn)
        backers = turn_moves.count("back_down")
        if backers == 2:
            return Resolution("mutual_de_escalation", turn)
        if backers == 1:
            return Resolution("concession", turn)
    if len(moves) != TURNS_PER_CRISIS:
        raise ValueError("a crisis with no resolving event needs all "
                         f"{TURNS_PER_CRISIS} turns of moves: {len(moves)}")
    first_mobilized = any(m[0] == "mobilization" for m in moves)
    second_mobilized = any(m[1] == "mobilization" for m in moves)
    if all(r == "determined" for r in resolves) and first_mobilized and second_mobilized:
        return Resolution("conflict", len(moves))
    return Resolution("standoff", len(moves))


def early_ending(moves):
    """The first strike or back-down, as a Resolution, or None. It reads moves only: before
    the end of turn 4 the resolution never depends on a resolve, so the classifier, the trader
    prompt and the leak checker can use it without seeing one. The turn-4 default (conflict or
    standoff from the resolves) is not an early ending."""
    for turn, turn_moves in enumerate(moves, start=1):
        if "strike" in turn_moves:
            return Resolution("conflict", turn)
        backers = list(turn_moves).count("back_down")
        if backers == 2:
            return Resolution("mutual_de_escalation", turn)
        if backers == 1:
            return Resolution("concession", turn)
    return None
