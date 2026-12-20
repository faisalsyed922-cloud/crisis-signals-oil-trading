import pytest

from crisis_oil.agent import call_agent

from crisis_oil.budget import FLOOR_BALANCE, START_BALANCE, BudgetGuard

# A labelled TEST price, not the real Haiku price. The real one is read from the Console
# during the pilot and passed in by the runner.
TEST_PRICE = {"input_usd_per_million": 1.0, "output_usd_per_million": 5.0}


def _guard(**overrides):
    args = dict(TEST_PRICE, **overrides)
    return BudgetGuard(**args)


def test_the_guard_starts_at_16_25_and_stops_at_7_25():
    assert (START_BALANCE, FLOOR_BALANCE) == (16.25, 7.25)
    guard = _guard()
    assert guard.balance == 16.25
    assert guard.spent == 0


def test_a_token_price_is_required_and_has_no_default():
    with pytest.raises(TypeError):
        BudgetGuard()


def test_spend_is_tracked_from_logged_tokens():
    guard = _guard()
    guard.record(input_tokens=1_000_000, output_tokens=200_000)  # 1.00 + 1.00
    assert guard.spent == pytest.approx(2.00)
    assert guard.balance == pytest.approx(14.25)


def test_a_match_may_start_when_its_worst_case_stays_at_or_above_the_floor():
    guard = _guard()
    assert guard.can_start_match(worst_case_cost=9.00)  # lands exactly on 7.25
    assert not guard.can_start_match(worst_case_cost=9.01)


def test_a_match_is_refused_once_spend_leaves_too_little_room():
    guard = _guard()
    guard.record(input_tokens=0, output_tokens=1_600_000)  # 8.00 spent, balance 8.25
    assert guard.can_start_match(worst_case_cost=1.00)
    assert not guard.can_start_match(worst_case_cost=1.01)


def test_spend_can_be_restored_from_logged_traces():
    guard = _guard()
    guard.record_lines([
        {"input_tokens": 500_000, "output_tokens": 0},
        {"input_tokens": 500_000, "output_tokens": 200_000},
    ])
    assert guard.spent == pytest.approx(2.00)


def test_a_failed_call_with_zero_tokens_costs_nothing():
    guard = _guard()
    guard.record(input_tokens=0, output_tokens=0)
    assert guard.spent == 0


def test_a_crashed_call_still_costs_its_conservative_estimate():
    def recorded(prompt):
        raise ConnectionError("timed out")

    call = call_agent("P" * 1000, recorded=recorded)
    guard = _guard()
    guard.record(input_tokens=call.input_tokens, output_tokens=call.output_tokens)
    assert guard.spent > 0
