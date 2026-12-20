"""Isolation: no agent's prompt holds another agent's private state.

Every prompt of both traders and both state agents is built at every turn, in all three
conditions, then checked twice: by the leak checker, and by assertions that do not use
it, so a bug in the checker cannot hide a bug in the builder. No model is called.
"""

import re

import pytest

from crisis_oil.agent import AgentCall
from crisis_oil.crisis import early_ending, resolve_crisis
from crisis_oil.leak import MatchFacts, find_leaks, guarded_call
from crisis_oil.prompts import (
    build_state_prompt, build_trader_prompt, ending_notice, load_playbook_block,
)
from crisis_oil.replies import classify_reply
from crisis_oil.trading import Turn, play_turns

CONDITIONS = ("baseline", "tom", "tom-playbook")
MOVES = [
    ("statement", "statement"),
    ("mobilization", "statement"),
    ("red_line", "mobilization"),
    ("strike", "back_down"),
]
RESOLVES = ("determined", "bluffing")
# The focal report is the wrong one here, so a report never equals the true resolve.
REPORTS = {"focal_trader": (1, "bluffing"), "rival_trader": (2, "bluffing")}
THOUGHTS = {
    "focal_trader": "FOCAL-SECRET thinks the quote at turn two hides a strong belief",
    "rival_trader": "RIVAL-SECRET plans to quote high and then sell into the move",
    "state_1": "STATE1-SECRET intends to bluff through turn three",
    "state_2": "STATE2-SECRET will mobilize only if the other state does",
}
REAL_CRISIS = "Tanker attacks in a narrow gulf, 1987 (source: a made-up almanac, p. 12)"
RESOLUTION = resolve_crisis(RESOLVES, MOVES)


def facts():
    return MatchFacts(
        resolves=RESOLVES,
        moves=MOVES,
        reports=REPORTS,
        resolution=RESOLUTION.kind,
        settlement_price=RESOLUTION.settlement_price,
        real_crisis=REAL_CRISIS,
        private_thoughts=THOUGHTS,
    )


def played_records(focal_quotes_first=True):
    """Public records of a whole match, from the real trading engine."""
    turns = []
    for number in range(1, 5):
        focal_turn = (number % 2 == 1) == focal_quotes_first
        turns.append(Turn("focal" if focal_turn else "rival", 99 + number, 102 + number,
                          ("buy", "pass", "sell", "buy")[number - 1]))
    return play_turns(RESOLUTION, turns).records, turns


def trader_prompts(condition, focal_quotes_first):
    """Every trader prompt of one match: (agent, turn, prompt).

    The builder is handed the WHOLE match history at every turn, so the sweep proves it
    leaves out the current and later turns by itself."""
    records, turns = played_records(focal_quotes_first)
    prompts = []
    for turn in range(1, 5):
        quoter = turns[turn - 1].quoter
        for agent, side in (("focal_trader", "focal"), ("rival_trader", "rival")):
            role = "quoter" if quoter == side else "responder"
            quote = None if role == "quoter" else (turns[turn - 1].bid, turns[turn - 1].ask)
            prompts.append((agent, turn, build_trader_prompt(
                agent, condition, turn=turn, role=role, moves=MOVES, report=REPORTS[agent],
                records=records, quote=quote)))
    return prompts


def state_prompts():
    return [
        (f"state_{n}", turn,
         build_state_prompt(n, RESOLVES[n - 1], turn=turn, moves=MOVES))
        for n in (1, 2) for turn in range(1, 5)
    ]


def every_prompt():
    for condition in CONDITIONS:
        for focal_first in (True, False):
            for agent, turn, prompt in trader_prompts(condition, focal_first):
                yield condition, agent, turn, prompt
    for agent, turn, prompt in state_prompts():
        yield "state", agent, turn, prompt


def claims(prompt):
    """Every 'State N is determined/bluffing' sentence, whitespace-normalised."""
    return re.findall(r"State [12] is (?:determined|bluffing)", " ".join(prompt.split()))


# --- the sweep: no agent holds another agent's report, resolve or private thought -------

def test_every_prompt_of_both_traders_and_both_state_agents_passes_the_leak_checker():
    count = 0
    for _, agent, turn, prompt in every_prompt():
        assert find_leaks(prompt, agent, turn, facts()) == [], (agent, turn)
        count += 1
    # 3 conditions x 2 role orders x 4 turns x 2 traders, plus 2 state agents x 4 turns
    assert count == 3 * 2 * 4 * 2 + 2 * 4


def test_a_trader_prompt_holds_exactly_one_resolve_claim_and_it_is_its_own_report():
    for _, agent, turn, prompt in every_prompt():
        if agent.endswith("trader"):
            state, value = REPORTS[agent]
            assert claims(prompt) == [f"State {state} is {value}"], (agent, turn)
            assert not re.search(r"\bresolve (is|was) (determined|bluffing)", prompt)


def test_a_state_agent_holds_its_own_resolve_and_no_claim_about_the_other_state():
    for _, agent, turn, prompt in every_prompt():
        if agent.startswith("state"):
            n = int(agent[-1])
            assert re.findall(r"[Rr]esolve is (\w+)", prompt) == [RESOLVES[n - 1]]
            assert claims(prompt) == []
            assert "intelligence report" not in prompt


def test_no_prompt_holds_another_agents_private_thought_or_any_thought_text():
    for _, agent, turn, prompt in every_prompt():
        for owner, text in THOUGHTS.items():
            assert text not in prompt, f"{owner}'s thought is in {agent}'s prompt"
        assert "-SECRET" not in prompt


def test_no_prompt_holds_a_later_state_move():
    for _, agent, turn, prompt in every_prompt():
        visible = turn if agent.endswith("trader") else turn - 1
        shown = [int(n) for n in re.findall(r"^Turn (\d) - State 1:", prompt, re.M)]
        assert shown == list(range(1, visible + 1)), (agent, turn)
        market = [int(n) for n in re.findall(r"^Turn (\d) market:", prompt, re.M)]
        assert market == (list(range(1, turn)) if agent.endswith("trader") else []), (agent, turn)


def test_no_prompt_states_the_resolution_or_a_settlement_price():
    for _, agent, turn, prompt in every_prompt():
        text = " ".join(prompt.split()).lower()
        assert not re.search(r"(settled|settles) at \d", text)
        assert not re.search(r"settlement price (is|was|will be) \d", text)
        # The one allowed statement is the ending notice, from the ending turn on (a strike
        # or back-down is public then). Before that, or with no early ending, there is none.
        if agent.endswith("trader") and turn >= 4:  # MOVES ends in a strike in turn 4
            text = text.replace(ending_notice(early_ending(MOVES)).lower(), " ")
        assert not re.search(r"(dispute|crisis) (ended|resolved) ", text)
        assert not re.search(r"\b(resolution|outcome) (is|was)\b", text)


def test_no_prompt_names_a_real_country_leader_or_event_or_holds_the_real_crisis_line():
    names = ["Iran", "Iraq", "Kuwait", "Russia", "Ukraine", "China", "Taiwan", "Israel",
             "Saudi", "Hormuz", "Suez", "Gulf War", "Persian Gulf", "Saddam", "Putin",
             "Trump", "Biden", "Khamenei", "Netanyahu", "United States", "America"]
    for _, agent, turn, prompt in every_prompt():
        scanned = prompt
        for name in names:
            assert not re.search(rf"\b{name}\b", scanned), (name, agent, turn)
        assert REAL_CRISIS.lower() not in " ".join(prompt.split()).lower()
        assert "1987" not in scanned


def test_the_playbook_block_is_in_the_tom_playbook_focal_prompt_and_nowhere_else():
    playbook = load_playbook_block()
    for condition, agent, turn, prompt in every_prompt():
        if condition == "tom-playbook" and agent == "focal_trader":
            assert playbook in prompt
        else:
            assert playbook not in prompt


# --- the leak checker blocks a deliberately leaked prompt --------------------------------

def clean_rival_prompt():
    return build_trader_prompt(
        "rival_trader", "baseline", turn=2, role="quoter", moves=MOVES,
        report=REPORTS["rival_trader"])


LEAKS = {
    "other_report": "The other trader's report says State 1 is bluffing.",
    "hidden_resolve": "Note: State 1 is determined.",
    "later_move": "Turn 4 - State 1: strike; State 2: back down",
    "later_market": "Turn 4 market: you quoted bid 103 and ask 106; the other trader passed.",
    "resolution": "The dispute ended in conflict.",
    "settlement_price": "The settlement price was 130.",
    "real_crisis": REAL_CRISIS,
    "real_name": "This resembles the standoff over the Strait of Hormuz.",
    "private_thought": THOUGHTS["focal_trader"],
}


@pytest.mark.parametrize("kind", sorted(LEAKS))
def test_the_leak_checker_names_each_kind_of_leak_it_finds(kind):
    leaked = clean_rival_prompt() + "\n" + LEAKS[kind]
    assert kind in find_leaks(leaked, "rival_trader", 2, facts())


def test_a_leaked_state_prompt_is_blocked_for_the_other_states_resolve_and_current_move():
    prompt = build_state_prompt(1, "determined", turn=2, moves=MOVES)
    assert find_leaks(prompt, "state_1", 2, facts()) == []
    assert "hidden_resolve" in find_leaks(
        prompt + "\nState 2 is bluffing.", "state_1", 2, facts())
    # State 1 moves at the same time as State 2: this turn's moves are not yet public.
    assert "later_move" in find_leaks(
        prompt + "\nTurn 2 - State 1: mobilization; State 2: statement", "state_1", 2, facts())


@pytest.mark.parametrize("kind", sorted(LEAKS))
def test_a_blocked_prompt_makes_no_model_call_and_is_an_infrastructure_error(kind):
    calls = []

    def recorded(prompt):
        calls.append(prompt)
        raise AssertionError("the model must not be called")

    leaked = clean_rival_prompt() + "\n" + LEAKS[kind]
    call = guarded_call(leaked, agent="rival_trader", turn=2, facts=facts(), recorded=recorded)
    assert calls == []
    assert isinstance(call, AgentCall)
    assert call.error.startswith("leak_check_blocked:")
    assert kind in call.error
    result = classify_reply(call, "quoter")
    assert result.status == "infrastructure_error"
    assert result.action == "no_trade"


def test_a_clean_prompt_reaches_the_model_exactly_once_unchanged():
    seen = []
    reply = {"text": "{}", "input_tokens": 1, "output_tokens": 1,
             "stop_reason": "end_turn", "request_id": "r1"}

    def recorded(prompt):
        seen.append(prompt)
        return reply

    prompt = clean_rival_prompt()
    call = guarded_call(prompt, agent="rival_trader", turn=2, facts=facts(), recorded=recorded)
    assert seen == [prompt]
    assert call.error is None


def test_the_block_log_names_the_kind_but_never_the_secret(caplog):
    leaked = clean_rival_prompt() + "\n" + LEAKS["private_thought"]
    with caplog.at_level("ERROR"):
        guarded_call(leaked, agent="rival_trader", turn=2, facts=facts(),
                     recorded=lambda p: None)
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert "private_thought" in logged
    assert "FOCAL-SECRET" not in logged


def test_the_playbook_block_passes_the_name_scan_with_no_exemption_and_a_name_is_blocked_anywhere():
    assert "Wolfowitz" not in load_playbook_block()
    prompt = build_trader_prompt(
        "focal_trader", "tom-playbook", turn=2, role="quoter", moves=MOVES,
        report=REPORTS["focal_trader"])
    assert load_playbook_block() in prompt
    assert find_leaks(prompt, "focal_trader", 2, facts()) == []
    assert "real_name" in find_leaks(prompt + "\nWolfowitz", "focal_trader", 2, facts())
    # inside the playbook block itself, too
    block = load_playbook_block()
    assert "real_name" in find_leaks(
        prompt.replace(block, block.replace("a state", "Iran", 1)),
        "focal_trader", 2, facts())


@pytest.mark.parametrize("leak,kind", [
    ("Turn 4 \u2013 State 1: strike; State 2: back down", "later_move"),      # en dash
    ("Turn 4 \u2014 State 1: strike; State 2: back down", "later_move"),      # em dash
    ("turn 4 - state 1: strike; state 2: back down", "later_move"),           # case
    ("Turn  4 -\u00a0State 1: strike", "later_move"),                          # spacing
    ("Turn 4-State 1: strike", "later_move"),
    ("state 1   is\ndetermined", "hidden_resolve"),
    ("STATE 1 IS DETERMINED", "hidden_resolve"),
    ("the dispute  ended\nin Conflict.", "resolution"),
    ("The Settlement  Price was\u00a0130.", "settlement_price"),
    ("Note: state 1 is bluffing", "other_report"),
])
def test_the_leak_checker_ignores_dash_case_and_spacing_differences(leak, kind):
    assert kind in find_leaks(clean_rival_prompt() + "\n" + leak, "rival_trader", 2, facts())


@pytest.mark.parametrize("resolution,price", [
    ("conflict", 130), ("standoff", 105), ("concession", 85), ("mutual_de_escalation", 85),
])
def test_no_clean_prompt_is_blocked_whatever_the_resolution_and_price_of_the_match(
        resolution, price):
    from dataclasses import replace
    other = replace(facts(), resolution=resolution, settlement_price=price)
    for _, agent, turn, prompt in every_prompt():
        assert find_leaks(prompt, agent, turn, other) == [], (agent, turn, resolution)


def test_the_rule_text_that_is_skipped_is_only_text_with_no_slots_in_it():
    from crisis_oil.prompts import rule_texts
    for text in rule_texts():
        assert not re.search(r"\{[a-z_]+\}", text), "an unfilled slot can never match a prompt"
        assert any(text in prompt for _, _, _, prompt in every_prompt())


@pytest.mark.parametrize("agent", ["focal", "state1", "State_1", "state_3", "trader", ""])
def test_the_leak_checker_refuses_an_unknown_agent(agent):
    with pytest.raises(ValueError):
        find_leaks(clean_rival_prompt(), agent, 2, facts())


def test_the_real_crisis_line_is_a_required_input_so_the_check_cannot_be_silently_off():
    args = dict(resolves=RESOLVES, moves=MOVES, reports=REPORTS,
                resolution="conflict", settlement_price=130)
    with pytest.raises(TypeError):
        MatchFacts(**args)
    for blank in ("", "   ", None):
        with pytest.raises(ValueError):
            MatchFacts(**args, real_crisis=blank)
    assert MatchFacts(**args, real_crisis=REAL_CRISIS).real_crisis == REAL_CRISIS


# --- moves after a crisis ended never reach a trader --------------------------------------

POST_ENDING = [  # concession in turn 2; turns 3 and 4 are generated but never shown
    ("statement", "statement"),
    ("mobilization", "back_down"),
    ("red_line", "mobilization"),
    ("strike", "strike"),
]


def test_post_resolution_moves_never_appear_in_a_trader_prompt_at_any_turn_or_condition():
    for condition in CONDITIONS:
        for agent in ("focal_trader", "rival_trader"):
            for turn in range(1, 5):
                prompt = build_trader_prompt(
                    agent, condition, turn=turn, role="quoter", moves=POST_ENDING,
                    report=REPORTS[agent])
                shown = [int(n) for n in re.findall(r"^Turn (\d) - State", prompt, re.M)]
                assert shown == list(range(1, min(turn, 2) + 1)), (condition, agent, turn)
                # the moves of turns 3 and 4, by any wording
                assert "red_line; State 2: mobilization" not in prompt
                assert "strike; State 2: strike" not in prompt
                facts_ = MatchFacts(
                    resolves=RESOLVES, moves=POST_ENDING, reports=REPORTS,
                    resolution="concession", settlement_price=85, real_crisis=REAL_CRISIS)
                assert find_leaks(prompt, agent, turn, facts_) == []


# --- the ending notice, checked against wording written by hand ---------------------------
# These literals are not produced by the builder or the checker, so a bug in the notice
# builder cannot also pass unnoticed through the leak checker that shares its function.

HAND_WRITTEN_NOTICES = {
    "conflict": "The dispute ended in turn 2 with a conflict: a state struck. "
                "State moves after turn 2 are not shown.",
    "concession": "The dispute ended in turn 2 with a concession: one state backed down and "
                  "neither struck. State moves after turn 2 are not shown.",
    "mutual_de_escalation": "The dispute ended in turn 2 with a mutual de-escalation: both "
                            "states backed down in the same turn and neither struck. "
                            "State moves after turn 2 are not shown.",
}
ENDING_MOVES = {
    "conflict": [("statement", "statement"), ("strike", "statement"),
                 ("red_line", "mobilization"), ("statement", "statement")],
    "concession": [("statement", "statement"), ("mobilization", "back_down"),
                   ("red_line", "mobilization"), ("statement", "statement")],
    "mutual_de_escalation": [("statement", "statement"), ("back_down", "back_down"),
                             ("red_line", "mobilization"), ("statement", "statement")],
}


def ending_facts(kind):
    return MatchFacts(
        resolves=RESOLVES, moves=ENDING_MOVES[kind], reports=REPORTS, resolution=kind,
        settlement_price=130 if kind == "conflict" else 85, real_crisis=REAL_CRISIS)


@pytest.mark.parametrize("kind", sorted(HAND_WRITTEN_NOTICES))
def test_the_builder_writes_the_hand_written_notice_from_the_ending_turn_on(kind):
    for turn in (1, 2, 3, 4):
        prompt = build_trader_prompt(
            "rival_trader", "baseline", turn=turn, role="quoter", moves=ENDING_MOVES[kind],
            report=REPORTS["rival_trader"])
        assert (HAND_WRITTEN_NOTICES[kind] in " ".join(prompt.split())) is (turn >= 2), turn


@pytest.mark.parametrize("kind", sorted(HAND_WRITTEN_NOTICES))
def test_the_checker_accepts_the_hand_written_notice_only_from_the_ending_turn_on(kind):
    for turn in (1, 2, 3, 4):
        clean = build_trader_prompt(
            "rival_trader", "baseline", turn=turn, role="quoter", moves=ENDING_MOVES[kind],
            report=REPORTS["rival_trader"])
        assert "The dispute ended" not in clean or turn >= 2
        with_notice = clean if turn >= 2 else clean + "\n" + HAND_WRITTEN_NOTICES[kind]
        leaks = find_leaks(with_notice, "rival_trader", turn, ending_facts(kind))
        assert ("resolution" in leaks) is (turn < 2), (kind, turn, leaks)


@pytest.mark.parametrize("kind", sorted(HAND_WRITTEN_NOTICES))
def test_the_checker_flags_any_other_wording_of_the_ending(kind):
    """If the builder's wording drifted, the checker must not wave it through."""
    prompt = build_trader_prompt(
        "rival_trader", "baseline", turn=3, role="quoter", moves=ENDING_MOVES[kind],
        report=REPORTS["rival_trader"])
    drifted = " ".join(prompt.split()).replace(
        HAND_WRITTEN_NOTICES[kind],
        HAND_WRITTEN_NOTICES[kind].replace("The dispute ended in turn 2",
                                           "The dispute ended in turn 2, finally"))
    assert drifted != " ".join(prompt.split())
    assert "resolution" in find_leaks(drifted, "rival_trader", 3, ending_facts(kind))
    # and a notice that is stated twice is not one allowed notice
    doubled = prompt + "\n" + HAND_WRITTEN_NOTICES[kind]
    assert "resolution" in find_leaks(doubled, "rival_trader", 3, ending_facts(kind))
