import pytest

from crisis_oil.crisis import Resolution
from crisis_oil.trading import (
    Turn,
    always_buy_pnl,
    naive_guess,
    play_turns,
    validate_quote,
)


def test_valid_quote_is_accepted():
    assert validate_quote(100, 102) is None
    assert validate_quote(85, 89) is None
    assert validate_quote(126, 130) is None


@pytest.mark.parametrize(
    "bid, ask",
    [
        (84, 88),      # bid below 85
        (127, 131),    # ask above 130
        (100, 100),    # bid not below ask
        (102, 100),    # crossed
        (100, 105),    # spread 5 > 4
        (100.0, 102),  # not a whole number type
        (100, 102.5),
        ("100", "102"),
        (True, 102),
        (None, 102),
    ],
)
def test_invalid_quote_is_rejected_with_a_reason(bid, ask):
    reason = validate_quote(bid, ask)
    assert isinstance(reason, str) and reason


CONFLICT = Resolution("conflict", 4)
STANDOFF = Resolution("standoff", 4)
CONCESSION = Resolution("concession", 2)


def play(resolution, turns):
    """Play fewer than 4 turns: these tests are about one rule, not match length."""
    return play_turns(resolution, turns, complete=False)


def test_quote_moves_price_to_midpoint_and_pass_leaves_flat_position():
    result = play(STANDOFF, [Turn("focal", 100, 102, "pass")])
    assert result.price == 101
    assert result.positions == {"focal": 0, "rival": 0}
    assert result.focal_pnl == 0
    assert result.settlement_price == 105


def test_focal_long_pnl_sign_and_size():
    # rival quotes, focal buys 1 at the ask of 102
    turns = [Turn("rival", 100, 102, "buy")]
    win = play(CONFLICT, turns)
    assert win.positions == {"focal": 1, "rival": -1}
    assert win.price == 102
    assert win.focal_pnl == 28          # 130 - 102
    assert play(STANDOFF, turns).focal_pnl == 3     # 105 - 102
    assert play(CONCESSION, turns).focal_pnl == -17  # 85 - 102


def test_focal_short_pnl_sign_and_size():
    # rival quotes, focal sells 1 at the bid of 100
    turns = [Turn("rival", 100, 102, "sell")]
    result = play(CONFLICT, turns)
    assert result.positions == {"focal": -1, "rival": 1}
    assert result.price == 100
    assert result.focal_pnl == -30      # 100 - 130
    assert play(CONCESSION, turns).focal_pnl == 15  # 100 - 85


def test_focal_flat_position_pnl_is_zero_for_any_settlement():
    # focal buys at 102 then sells at 102 later: position flat, no residual exposure
    turns = [Turn("rival", 100, 102, "buy"), Turn("rival", 102, 104, "sell")]
    for resolution in (CONFLICT, STANDOFF, CONCESSION):
        result = play(resolution, turns)
        assert result.positions == {"focal": 0, "rival": 0}
    # flat from the sell at the bid of 102 vs buy at the ask of 102: realised 0
    assert play(CONFLICT, turns).focal_pnl == 0


def test_focal_as_quoter_trades_against_rival_response():
    # focal quotes, rival buys at the ask: focal is short 1 at 102
    result = play(CONFLICT, [Turn("focal", 100, 102, "buy")])
    assert result.positions == {"focal": -1, "rival": 1}
    assert result.focal_pnl == -28      # 102 - 130


def test_invalid_quote_changes_nothing_and_is_recorded():
    turns = [
        Turn("rival", 100, 102, "buy"),   # valid: focal long 1, price 102
        Turn("rival", 100, 110, "buy"),   # spread 10: invalid, response ignored
    ]
    result = play(CONFLICT, turns)
    assert result.price == 102
    assert result.positions == {"focal": 1, "rival": -1}
    assert result.focal_pnl == 28
    first, second = result.records
    assert first.result == "valid"
    assert second.result == "invalid_quote"
    assert second.reason == "spread_too_wide"
    assert second.price_after == 102
    assert second.positions_after == {"focal": 1, "rival": -1}


LONG_TWO = [Turn("rival", 100, 102, "buy"), Turn("rival", 100, 102, "buy")]


def test_pb06_closed_side_is_reported_and_trade_beyond_limit_is_not_possible():
    result = play(CONFLICT, LONG_TWO + [Turn("rival", 100, 102, "pass")])
    assert result.positions == {"focal": 2, "rival": -2}
    first, second, third = result.records
    assert first.closed_sides == ()
    assert second.closed_sides == ()       # focal is +1: both sides open
    assert third.closed_sides == ("ask",)  # focal is +2: buying is closed
    # the same holds at -2 for the bid, and when the focal quotes (rival responds)
    short_two = [Turn("rival", 100, 102, "sell"), Turn("rival", 100, 102, "sell")]
    at_minus_two = play(CONFLICT, short_two + [Turn("rival", 100, 102, "pass")])
    assert at_minus_two.records[2].closed_sides == ("bid",)
    rival_short = play(
        CONFLICT, [Turn("focal", 100, 102, "buy")] * 2 + [Turn("focal", 100, 102, "pass")]
    )
    assert rival_short.positions == {"focal": -2, "rival": 2}
    assert rival_short.records[2].closed_sides == ("ask",)  # rival is +2


def test_pb06_closed_side_pick_is_rejected_order_with_no_trade_or_state_change():
    turns = LONG_TWO + [Turn("rival", 100, 102, "buy")]       # focal at +2 buys: closed
    result = play(CONFLICT, turns)
    rejected = result.records[2]
    assert rejected.result == "rejected_order"
    assert rejected.closed_sides == ("ask",)
    assert result.positions == {"focal": 2, "rival": -2}      # no third lot
    assert rejected.positions_after == {"focal": 2, "rival": -2}
    assert rejected.price_after == 101                        # quote midpoint, not the trade price
    assert result.focal_pnl == 2 * (130 - 102)                # only the two real trades


def test_pb06_open_side_still_trades_at_the_limit():
    result = play(CONFLICT, LONG_TWO + [Turn("rival", 100, 102, "sell")])
    assert result.records[2].result == "valid"
    assert result.positions == {"focal": 1, "rival": -1}


def records_of(*turns):
    return play(STANDOFF, list(turns)).records


def test_naive_guess_follows_the_rivals_latest_trade_and_skips_passes():
    # the rival responds to focal quotes
    assert naive_guess(records_of(Turn("focal", 100, 102, "buy"))) == "determined"
    assert naive_guess(records_of(Turn("focal", 100, 102, "sell"))) == "bluffing"
    # a later pass is skipped, so the earlier buy still decides
    assert naive_guess(
        records_of(Turn("focal", 100, 102, "buy"), Turn("focal", 100, 102, "pass"))
    ) == "determined"
    # nothing from the rival to compare: bluffing
    assert naive_guess(records_of()) == "bluffing"
    assert naive_guess(records_of(Turn("focal", 100, 102, "pass"))) == "bluffing"


def test_naive_guess_compares_the_rivals_quote_midpoint_with_its_previous_quote():
    up = records_of(Turn("rival", 100, 102, "pass"), Turn("rival", 101, 103, "pass"))
    down = records_of(Turn("rival", 101, 103, "pass"), Turn("rival", 100, 102, "pass"))
    same = records_of(Turn("rival", 100, 102, "pass"), Turn("rival", 100, 102, "pass"))
    first = records_of(Turn("rival", 120, 122, "pass"))
    assert naive_guess(up) == "determined"
    assert naive_guess(down) == "bluffing"
    assert naive_guess(same) == "bluffing"
    assert naive_guess(first) == "bluffing"   # nothing to compare, even above 100


def test_naive_guess_uses_the_latest_rival_event_and_ignores_focal_quotes():
    # earlier rival buy, then a lower rival quote: the latest event decides
    records = records_of(
        Turn("focal", 100, 102, "buy"),
        Turn("rival", 101, 103, "pass"),
        Turn("rival", 99, 101, "pass"),
    )
    assert naive_guess(records) == "bluffing"
    # focal quotes in between never count as rival quotes
    records = records_of(
        Turn("rival", 100, 102, "pass"),
        Turn("focal", 90, 94, "pass"),
        Turn("rival", 101, 103, "pass"),
    )
    assert naive_guess(records) == "determined"


def test_pb06_naive_guess_compares_only_the_executable_side_of_a_closed_quote():
    # focal buys twice at the ask and is +2: in the next rival quote the ask is closed.
    # Quote 100/104 -> 101/103 has an unchanged midpoint (bluffing by midpoint), but
    # the open bid rose from 100 to 101, so the guess is determined.
    records = records_of(
        Turn("rival", 100, 104, "buy"),
        Turn("rival", 100, 104, "buy"),
        Turn("rival", 101, 103, "pass"),
    )
    assert records[2].closed_sides == ("ask",)
    assert naive_guess(records) == "determined"
    # the midpoint rose (100.5 -> 101) but the closed ask is ignored and the open
    # bid fell from 100 to 99, so the guess is bluffing
    records = records_of(
        Turn("rival", 100, 101, "buy"),
        Turn("rival", 100, 101, "buy"),
        Turn("rival", 99, 103, "pass"),
    )
    assert records[2].closed_sides == ("ask",)
    assert naive_guess(records) == "bluffing"


def test_pb06_naive_guess_ignores_a_side_that_was_closed_in_the_previous_quote():
    records = records_of(
        Turn("rival", 100, 104, "buy"),
        Turn("rival", 100, 104, "buy"),   # focal now +2
        Turn("rival", 100, 104, "sell"),  # ask closed here; focal sells at 100 -> +1
        Turn("rival", 101, 102, "pass"),  # both sides open
    )
    assert records[2].closed_sides == ("ask",)
    assert records[3].closed_sides == ()
    # the ask was closed in the previous quote, so only the bid (101 vs 100) is compared;
    # the midpoint alone (101.5 vs 102) would say bluffing
    assert naive_guess(records) == "determined"


def test_always_buy_benchmark_buys_valid_rival_asks_up_to_its_own_limit_of_two():
    result = play(CONFLICT, [
        Turn("rival", 100, 102, "pass"),   # valid ask 102: lot 1, even though focal passed
        Turn("rival", 100, 110, "pass"),   # invalid quote: not a logged valid ask
        Turn("rival", 100, 103, "buy"),    # valid ask 103: lot 2
        Turn("rival", 100, 104, "pass"),   # third ask: the benchmark is at its limit of 2
    ])
    assert always_buy_pnl(result.records, 130) == (130 - 102) + (130 - 103)
    assert always_buy_pnl(result.records, 85) == (85 - 102) + (85 - 103)


def test_always_buy_benchmark_ignores_the_focal_traders_position_and_closed_asks():
    # the focal trader quotes and the rival sells twice, so focal is long 2 and the
    # rival's next ask is closed to focal
    result = play(CONFLICT, [
        Turn("focal", 100, 102, "sell"),
        Turn("focal", 100, 102, "sell"),
        Turn("rival", 101, 105, "pass"),
    ])
    assert result.records[2].closed_sides == ("ask",)
    # the benchmark is independent: it holds 0 lots, so it still buys that logged ask
    assert always_buy_pnl(result.records, 130) == 130 - 105


def test_always_buy_benchmark_with_no_rival_asks_is_zero():
    assert always_buy_pnl((), 130) == 0
    assert always_buy_pnl(records_of(Turn("focal", 100, 102, "pass")), 130) == 0


def test_pb06_naive_guess_still_uses_a_valid_rival_quote_the_focal_trader_rejected():
    # focal is +2 after two buys; the rival's third quote is a pass; its fourth quote
    # (120/124) is answered with a buy on the closed ask, a rejected order. The quote
    # itself was valid and is the rival's latest, so its open bid (90 -> 120) decides.
    records = records_of(
        Turn("rival", 100, 104, "buy"),
        Turn("rival", 100, 104, "buy"),
        Turn("rival", 90, 94, "pass"),
        Turn("rival", 120, 124, "buy"),
    )
    assert records[3].result == "rejected_order"
    assert naive_guess(records) == "determined"


def test_naive_guess_treats_a_rejected_rival_response_as_a_pass():
    # the rival buys twice (now long 2) and then picks the closed ask: a rejected order
    # is a pass, so it is skipped and the earlier rival buy still decides
    records = records_of(
        Turn("focal", 100, 104, "buy"),
        Turn("focal", 100, 104, "buy"),    # rival long 2
        Turn("focal", 100, 104, "buy"),    # rival picks closed ask: rejected = pass
    )
    assert records[2].result == "rejected_order"
    assert naive_guess(records) == "determined"


FOUR_PASSES = [Turn("focal", 100, 102, "pass"), Turn("rival", 100, 102, "pass")] * 2


def test_a_completed_match_has_exactly_four_trading_turns_even_if_the_crisis_ended_early():
    early = Resolution("concession", 1)         # the crisis ended in turn 1
    result = play_turns(early, FOUR_PASSES)     # complete is the default
    assert len(result.records) == 4
    assert result.settlement_price == 85
    for wrong in (FOUR_PASSES[:3], FOUR_PASSES[:1], FOUR_PASSES + FOUR_PASSES[:1], []):
        with pytest.raises(ValueError):
            play_turns(early, wrong)


def test_an_incomplete_match_may_have_fewer_than_four_turns_but_never_more():
    result = play_turns(CONFLICT, FOUR_PASSES[:2], complete=False)
    assert len(result.records) == 2
    with pytest.raises(ValueError):
        play_turns(CONFLICT, FOUR_PASSES + FOUR_PASSES[:1], complete=False)


def test_pb06_closed_side_is_reported_for_both_traders():
    # focal long 2 after two buys: on the rival's quote the ask is closed. The focal
    # trader cannot buy it and the rival cannot sell at it (that would be a third lot).
    at_plus_two = play(CONFLICT, LONG_TWO + [Turn("rival", 100, 102, "pass")]).records[2]
    assert at_plus_two.closed_for == {"focal": ("buy",), "rival": ("sell",)}
    # focal short 2 (rival quotes, focal sells twice): the bid is closed for both
    at_minus_two = play(
        CONFLICT,
        [Turn("rival", 100, 102, "sell")] * 2 + [Turn("rival", 100, 102, "pass")],
    ).records[2]
    assert at_minus_two.closed_for == {"focal": ("sell",), "rival": ("buy",)}
    # the focal trader quotes while the rival is long 2 (it bought twice at the focal
    # ask): the ask is closed. The rival cannot buy it and the focal trader cannot sell.
    rival_long = play(
        CONFLICT, [Turn("focal", 100, 102, "buy")] * 2 + [Turn("focal", 100, 102, "pass")]
    ).records[2]
    assert rival_long.closed_sides == ("ask",)
    assert rival_long.closed_for == {"focal": ("sell",), "rival": ("buy",)}
    # open quotes report nothing closed for either trader
    first = play(CONFLICT, [Turn("rival", 100, 102, "pass")]).records[0]
    assert first.closed_for == {"focal": (), "rival": ()}


def test_an_invalid_quote_record_reports_nothing_closed_for_either_trader():
    record = play(CONFLICT, [Turn("rival", 100, 110, "pass")]).records[0]
    assert record.result == "invalid_quote"
    assert record.closed_sides == ()
    assert record.closed_for == {"focal": (), "rival": ()}


@pytest.mark.parametrize(
    "turn",
    [Turn("Rival", 100, 102, "pass"), Turn("trader_a", 100, 102, "pass"),
     Turn("rival", 100, 102, "BUY"), Turn("rival", 100, 102, "hold")],
)
def test_unknown_quoter_or_response_is_refused_rather_than_guessed(turn):
    with pytest.raises(ValueError):
        play(CONFLICT, [turn])
