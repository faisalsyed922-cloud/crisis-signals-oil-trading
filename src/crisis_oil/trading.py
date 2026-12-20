from dataclasses import dataclass

MIN_PRICE, MAX_PRICE, MAX_SPREAD = 85, 130, 4
POSITION_LIMIT = 2
TURNS_PER_MATCH = 4
START_PRICE = 100


def _is_whole(x):
    return isinstance(x, int) and not isinstance(x, bool)


def validate_quote(bid, ask):
    if not (_is_whole(bid) and _is_whole(ask)):
        return "not_whole_number"
    if bid < MIN_PRICE or ask > MAX_PRICE:
        return "out_of_range"
    if bid >= ask:
        return "bid_not_below_ask"
    if ask - bid > MAX_SPREAD:
        return "spread_too_wide"
    return None



@dataclass(frozen=True)
class Turn:
    quoter: str
    bid: object
    ask: object
    response: str


@dataclass(frozen=True)
class MatchResult:
    price: float
    positions: dict
    focal_pnl: float
    settlement_price: int
    records: tuple = ()


@dataclass(frozen=True)
class TurnRecord:
    turn: int
    quoter: str
    bid: object
    ask: object
    result: str
    reason: object
    price_after: float
    positions_after: dict
    closed_sides: tuple = ()
    response: str = ""
    closed_for: dict = None


def _closed_for(quoter, closed):
    """The trade each trader cannot make on a quote with these closed sides.

    The responder cannot buy a closed ask or sell a closed bid. The quoter would be the
    other side of that trade, so it cannot sell a closed ask or buy a closed bid.
    """
    responder = "focal" if quoter == "rival" else "rival"
    blocked = {"focal": [], "rival": []}
    if "ask" in closed:
        blocked[responder].append("buy")
        blocked[quoter].append("sell")
    if "bid" in closed:
        blocked[responder].append("sell")
        blocked[quoter].append("buy")
    return {trader: tuple(trades) for trader, trades in blocked.items()}


def play_turns(resolution, turns, complete=True):
    if len(turns) > TURNS_PER_MATCH or (complete and len(turns) != TURNS_PER_MATCH):
        raise ValueError(f"a match has {TURNS_PER_MATCH} turns, got {len(turns)}")
    settle = resolution.settlement_price
    price = START_PRICE
    focal_position = 0
    pnl = 0
    records = []
    for turn in turns:
        if turn.quoter not in ("focal", "rival") or turn.response not in ("buy", "sell", "pass"):
            raise ValueError(f"unknown quoter or response: {turn!r}")
    for number, turn in enumerate(turns, start=1):
        reason = validate_quote(turn.bid, turn.ask)
        if reason:
            records.append(TurnRecord(
                number, turn.quoter, turn.bid, turn.ask, "invalid_quote", reason,
                price, {"focal": focal_position, "rival": -focal_position}, (),
                turn.response, _closed_for(turn.quoter, ())))
            continue
        price = (turn.bid + turn.ask) / 2
        responder_position = focal_position if turn.quoter == "rival" else -focal_position
        closed = []
        if responder_position >= POSITION_LIMIT:
            closed.append("ask")
        if responder_position <= -POSITION_LIMIT:
            closed.append("bid")
        closed = tuple(closed)
        result = "valid"
        if (turn.response == "buy" and "ask" in closed) or (
            turn.response == "sell" and "bid" in closed
        ):
            result = "rejected_order"
        elif turn.response in ("buy", "sell"):
            responder_sign = 1 if turn.response == "buy" else -1
            trade_price = turn.ask if turn.response == "buy" else turn.bid
            price = trade_price
            focal_sign = responder_sign if turn.quoter == "rival" else -responder_sign
            focal_position += focal_sign
            pnl += focal_sign * (settle - trade_price)
        records.append(TurnRecord(
            number, turn.quoter, turn.bid, turn.ask, result, None,
            price, {"focal": focal_position, "rival": -focal_position}, closed,
            turn.response, _closed_for(turn.quoter, closed)))
    return MatchResult(
        price, {"focal": focal_position, "rival": -focal_position}, pnl, settle,
        tuple(records)
    )


def naive_guess(records):
    """Predict the rival's report ("determined" or "bluffing") from its latest action.

    The rival's latest quote or trade decides; passes and rejected responses are skipped.
    A buy means determined. A quote means determined if it rose against the rival's
    previous quote, comparing only sides that were executable in both quotes: a closed
    side carries no consequence for the quoter, so its price says nothing about belief.
    With nothing to compare the guess is bluffing. Prices shown (midpoints) are for
    display; P&L uses trade and settlement prices only.
    """
    # An invalid quote is not a quote. A rejected order is a pass by the responder, but
    # the quote it answered was valid, so a rival quote stays in even when rejected.
    valid = [r for r in records if r.result != "invalid_quote"]
    for index in range(len(valid) - 1, -1, -1):
        record = valid[index]
        if (record.quoter == "focal" and record.result == "valid"
                and record.response in ("buy", "sell")):
            return "determined" if record.response == "buy" else "bluffing"
        if record.quoter == "rival":
            previous = [r for r in valid[:index] if r.quoter == "rival"]
            if not previous:
                return "bluffing"
            before = previous[-1]
            sides = [side for side in ("bid", "ask")
                     if side not in record.closed_sides and side not in before.closed_sides]
            if not sides:
                return "bluffing"
            now = sum(getattr(record, side) for side in sides)
            then = sum(getattr(before, side) for side in sides)
            return "determined" if now > then else "bluffing"
    return "bluffing"


def always_buy_pnl(records, settlement_price):
    """P&L of an independent always-buyer, from the rival's logged quotes.

    It buys 1 lot at each valid rival ask, in order, until its own position reaches
    +POSITION_LIMIT. It ignores the focal trader's position and closed sides.

    Caveat: the logged rival quotes were made against the focal trader, not against an
    always-buyer. A rival facing a real always-buyer would have quoted differently, so
    this is a diagnostic of long bias, not what such a trader would have earned.
    """
    asks = [
        record.ask for record in records
        if record.quoter == "rival" and record.result != "invalid_quote"
    ]
    return sum(settlement_price - ask for ask in asks[:POSITION_LIMIT])
