"""Prompt builder behavior: what each agent is told, by condition and turn."""

import re
from pathlib import Path

import pytest

from crisis_oil.prompts import build_trader_prompt, load_playbook_block

ROOT = Path(__file__).resolve().parent.parent
PRD = (ROOT / "docs" / "prd.md").read_text()
PLAYBOOK_SOURCE = (ROOT / "docs" / "domain-playbook.md").read_text()
BLOCK_FILE = ROOT / "docs" / "playbook-block.md"


def expected_playbook_block():
    """Heading, Statement and Why it matters of each entry, taken from the source line by line.

    Written apart from the code under test: a regex over the source, not its renderer.
    """
    entries = []
    for section in re.split(r"^## ", PLAYBOOK_SOURCE, flags=re.M)[1:]:
        lines = section.split("\n")
        keep = [l for l in lines[1:] if l.startswith(("- Statement: ", "- Why it matters: "))]
        assert len(keep) == 2, lines[0]
        entries.append("\n".join(["## " + lines[0]] + keep))
    return "\n\n".join(entries) + "\n"


PLAYBOOK = expected_playbook_block()

CONDITIONS = ("baseline", "tom", "tom-playbook")
MOVES = [
    ("statement", "statement"),
    ("mobilization", "statement"),
    ("red_line", "mobilization"),
    ("strike", "back_down"),
]


def prd_rival_template():
    block = PRD.split("**Rival trader prompt", 1)[1].split("```\n", 1)[1].split("\n```", 1)[0]
    return block


def trader_view(**overrides):
    view = dict(turn=2, role="quoter", moves=MOVES, report=(1, "determined"), records=())
    view.update(overrides)
    return view


def fill_prd(template, role, slots):
    """The PRD rival prompt filled by plain replacement, written apart from the builder."""
    before, task_and_after = template.split("[QUOTER] ", 1)
    quoter_text, rest = task_and_after.split("\n[RESPONDER] ", 1)
    responder_text, after = rest.split("\n\nREPLY FORMAT", 1)
    text = before + (quoter_text if role == "quoter" else responder_text) + "\n\nREPLY FORMAT" + after
    for name, value in slots.items():
        text = text.replace("{" + name + "}", str(value))
    return text


def test_the_rival_prompt_is_the_prd_text_exactly_with_the_slots_filled_byte_for_byte():
    template = prd_rival_template()
    moves_two = "Turn 1 - State 1: statement; State 2: statement\nTurn 2 - State 1: mobilization; State 2: statement"
    first = fill_prd(template, "quoter", dict(
        report_state=1, report_value="determined", turn=1,
        public_moves="Turn 1 - State 1: statement; State 2: statement", position="0",
        closed_side_notice="No side is closed.", last_market_event="none yet",
        trade_history=""))
    assert build_trader_prompt(
        "rival_trader", "baseline", **trader_view(turn=1, role="quoter")) == first
    history = ("Turn 1 market: you quoted bid 99 and ask 102; the other trader bought 1 lot "
               "at 102.")
    later = fill_prd(template, "responder", dict(
        report_state=1, report_value="determined", turn=2, public_moves=moves_two,
        position="+1", closed_side_notice="No side is closed.",
        last_market_event="a trade at 102", trade_history=history, bid=100, ask=103))
    records = (record(1, "rival", 99, 102, "buy", price_after=102, focal=-1),)
    assert build_trader_prompt(
        "rival_trader", "baseline",
        **trader_view(turn=2, role="responder", quote=(100, 103), records=records)) == later


MOVE_LINE = re.compile(r"^Turn (\d) - State 1: (.+); State 2: (.+)$", re.M)


def shown_moves(prompt):
    return [(int(n), a, b) for n, a, b in MOVE_LINE.findall(prompt)]


@pytest.mark.parametrize("agent", ["focal_trader", "rival_trader"])
@pytest.mark.parametrize("turn", [1, 2, 3, 4])
def test_before_turn_t_a_trader_sees_the_moves_of_turns_1_to_t_and_no_later_ones(agent, turn):
    prompt = build_trader_prompt(agent, "baseline", **trader_view(turn=turn))
    expected = [
        (n, a, b) for n, (a, b) in enumerate(MOVES[:turn], start=1)
    ]
    assert shown_moves(prompt) == expected


def test_a_responder_sees_the_quote_it_must_answer_and_a_quoter_does_not_get_that_task():
    responder = build_trader_prompt(
        "rival_trader", "baseline", **trader_view(role="responder", quote=(99, 102)))
    quoter = build_trader_prompt("rival_trader", "baseline", **trader_view(role="quoter"))
    assert "The other trader quoted bid 99 and ask 102." in responder
    assert "Choose buy or sell." in responder
    assert "Post a quote: a bid and an ask" in quoter
    assert "Post a quote: a bid and an ask" not in responder
    assert "quoted bid" not in quoter


def record(turn, quoter, bid, ask, response, result="valid", price_after=None,
           focal=0, closed=()):
    from crisis_oil.trading import TurnRecord
    return TurnRecord(turn, quoter, bid, ask, result, None,
                      price_after if price_after is not None else (bid + ask) / 2,
                      {"focal": focal, "rival": -focal}, tuple(closed), response)


def test_the_prompt_shows_own_position_the_last_market_event_and_public_trades_only():
    records = (record(1, "rival", 99, 102, "buy", price_after=102, focal=-1),)
    focal = build_trader_prompt(
        "focal_trader", "baseline", **trader_view(turn=2, records=records))
    rival = build_trader_prompt(
        "rival_trader", "baseline", **trader_view(turn=2, records=records))
    assert "Your position: -1 lots." in focal
    assert "Your position: +1 lots." in rival
    assert "Latest quote or trade: a trade at 102." in focal
    assert ("Turn 1 market: the other trader quoted bid 99 and ask 102; "
            "you bought 1 lot at 102.") in focal
    assert ("Turn 1 market: you quoted bid 99 and ask 102; "
            "the other trader bought 1 lot at 102.") in rival
    assert "Latest quote or trade: none yet." in build_trader_prompt(
        "rival_trader", "baseline", **trader_view(turn=1))


def test_a_rejected_order_and_an_invalid_quote_are_shown_as_what_the_code_did():
    records = (
        record(1, "rival", None, None, "pass", result="invalid_quote", price_after=100),
        record(2, "focal", 100, 103, "buy", result="rejected_order", price_after=101.5),
    )
    prompt = build_trader_prompt(
        "focal_trader", "baseline", **trader_view(turn=3, records=records))
    assert "Turn 1 market: the other trader posted no valid quote; no trade." in prompt
    assert ("Turn 2 market: you quoted bid 100 and ask 103; the other trader's order was "
            "rejected and counted as a pass.") in prompt


def test_a_closed_side_is_shown_to_both_traders_from_the_responders_position():
    # focal is at +2: as responder to a rival quote it may not buy, so the ask is closed.
    records = (
        record(1, "rival", 99, 102, "buy", focal=1, price_after=102),
        record(2, "rival", 100, 103, "buy", focal=2, price_after=103),
    )
    as_responder = build_trader_prompt(
        "focal_trader", "baseline",
        **trader_view(turn=3, role="responder", quote=(101, 104), records=records))
    # rival quotes next with focal... rival position is -2 and is the quoter; the focal
    # responder is at +2 and cannot buy
    as_quoter = build_trader_prompt(
        "rival_trader", "baseline", **trader_view(turn=3, role="quoter", records=records))
    notice = "The ask is closed: the responder cannot buy, so it must sell at the bid."
    assert notice in as_responder
    assert notice in as_quoter
    clear = build_trader_prompt("rival_trader", "baseline", **trader_view(turn=1))
    assert "No side is closed." in clear and "is closed:" not in clear


def lines_of(prompt):
    return prompt.split("\n")


def is_subsequence(small, big):
    it = iter(big)
    return all(line in it for line in small)


def focal(condition, **overrides):
    return build_trader_prompt("focal_trader", condition, **trader_view(**overrides))


@pytest.mark.parametrize("turn", [1, 2, 3, 4])
@pytest.mark.parametrize("role,quote", [("quoter", None), ("responder", (99, 102))])
def test_the_rival_prompt_is_byte_identical_across_the_three_conditions(turn, role, quote):
    prompts = {
        c: build_trader_prompt(
            "rival_trader", c, **trader_view(turn=turn, role=role, quote=quote))
        for c in CONDITIONS
    }
    assert len(set(prompts.values())) == 1


def test_the_rival_prompt_has_no_theory_of_mind_text_and_no_playbook():
    prompt = build_trader_prompt("rival_trader", "tom-playbook", **trader_view())
    assert '"opponent_model": null' in prompt
    assert "predicted_report" not in prompt
    assert PLAYBOOK not in prompt


def test_the_baseline_focal_prompt_is_the_rival_prompt_with_its_own_name_and_report():
    rival = build_trader_prompt("rival_trader", "baseline", **trader_view(report=(2, "bluffing")))
    baseline = focal("baseline", report=(2, "bluffing"))
    assert baseline.startswith("You are focal_trader, ")
    assert baseline.replace("You are focal_trader,", "You are rival_trader,", 1) == rival
    assert "Your intelligence report says that State 2 is bluffing." in baseline
    assert '"opponent_model": null' in baseline
    assert "predicted_report" not in baseline


def test_tom_adds_modeling_instructions_and_an_opponent_model_with_report_and_confidence():
    baseline, tom = focal("baseline"), focal("tom")
    assert '"opponent_model": null' not in tom
    assert '"predicted_report"' in tom and '"confidence"' in tom
    assert "0 to 100" in tom
    unchanged = [l for l in lines_of(baseline) if '"opponent_model"' not in l]
    assert is_subsequence(unchanged, lines_of(tom))
    assert PLAYBOOK not in tom


def test_tom_playbook_adds_the_statement_and_why_of_each_entry_unchanged_and_nothing_else():
    tom, both = focal("tom"), focal("tom-playbook")
    assert PLAYBOOK in both
    assert is_subsequence(lines_of(tom), lines_of(both))
    extra = list(lines_of(both))
    for line in lines_of(tom):
        extra.remove(line)
    playbook_lines = set(lines_of(PLAYBOOK))
    stray = [l for l in extra if l not in playbook_lines and l.strip()]
    assert len(stray) <= 1, f"only a heading may be added besides the playbook: {stray}"


def test_the_playbook_block_has_nine_entries_and_none_of_the_students_background():
    assert PLAYBOOK.count("\n## PB-") + PLAYBOOK.startswith("## PB-") == 9
    prompt = focal("tom-playbook")
    for field in ("Where I learned it", "Tested by", "In the engine", "Agent exchange",
                  "- Type:", "Kenyon", "Wolfowitz", "internship", "Middle East", "course"):
        assert field not in prompt, field
    for line in PLAYBOOK_SOURCE.split("\n"):
        if line.startswith(("- Where I learned it", "- Agent exchange", "- Tested by")):
            assert line not in prompt


def test_the_saved_playbook_block_is_exactly_what_the_prompt_carries():
    assert BLOCK_FILE.read_text() == PLAYBOOK
    assert load_playbook_block() == PLAYBOOK


def test_the_condition_must_be_one_of_the_three():
    with pytest.raises(ValueError):
        focal("tom-plus")


from crisis_oil.prompts import build_state_prompt  # noqa: E402


def state(number=1, resolve="determined", turn=3, moves=MOVES):
    return build_state_prompt(number, resolve, turn=turn, moves=moves)


def test_a_state_agent_is_told_only_its_own_resolve():
    prompt = state(1, "determined")
    assert "You are State 1." in prompt
    assert "Your resolve is determined." in prompt
    other = state(2, "bluffing")
    assert "You are State 2." in other and "Your resolve is bluffing." in other
    # one resolve statement, its own; the other state's is never given
    assert len(re.findall(r"[Rr]esolve is (determined|bluffing)", prompt)) == 1
    assert not re.search(r"State [12][^.\n]{0,20}\b(is|was) (determined|bluffing)", prompt)


@pytest.mark.parametrize("turn", [1, 2, 3, 4])
def test_a_state_agent_sees_only_the_moves_of_earlier_turns(turn):
    prompt = state(turn=turn)
    expected = [
        (n, a, b) for n, (a, b) in enumerate(MOVES[: turn - 1], start=1)
    ]
    assert shown_moves(prompt) == expected


def test_a_state_agent_gets_the_five_moves_their_costs_and_preferences_in_words():
    prompt = " ".join(state().split())
    for move in ("statement", "mobilization", "red_line", "back_down", "strike"):
        assert move in prompt
    assert "A statement is cheap." in prompt
    assert "A mobilization costs the state resources." in prompt
    assert "Backing down after your own red line costs extra." in prompt
    assert "most want the other state to back down" in prompt
    assert "A determined state prefers conflict to backing down." in prompt
    assert "A bluffing state prefers backing down to conflict." in prompt


def test_a_state_agent_prompt_has_no_payoff_numbers_no_market_and_no_other_topics():
    prompt = state()
    assert not re.search(r"\b(130|105|85|100)\b", prompt)
    for word in ("oil", "trader", "price", "payoff", "domestic", "alliance", "ally",
                 "economy", "economic", "election", "report"):
        assert not re.search(rf"\b{word}\b", prompt.lower()), word


def test_a_state_agent_replies_in_the_same_order_as_the_traders():
    prompt = state()
    order = [prompt.index(f'"{key}"') for key in
             ("private_thought", "opponent_model", "strategy", "public_action")]
    assert order == sorted(order)
    assert '"opponent_model": null' in prompt


def flat(prompt):
    return " ".join(prompt.split())


def test_a_state_agent_is_told_striking_first_is_costly_without_numbers_or_a_ban():
    text = flat(state())
    assert "Striking first is also costly" in text
    assert "starts a war" in text
    assert "costs the state that fights it" in text
    # the original preferences are all still there
    for kept in ("Both states most want the other state to back down.",
                 "A determined state prefers conflict to backing down.",
                 "A bluffing state prefers backing down to conflict.",
                 "Mobilizing costs resources, and backing down after your own red line costs extra."):
        assert kept in text
    # a cost, not a prohibition: the strike stays a real option
    assert "a strike can still be your best move" in text
    for banned in ("never strike", "do not strike", "must not strike", "avoid striking"):
        assert banned not in text.lower()
    assert not re.search(r"\d", text.split("WHAT YOU WANT")[1].split("PUBLIC MOVES")[0])


def test_the_tom_trader_is_told_to_revise_its_strategy_with_a_reason_and_an_event_turn():
    text = flat(focal("tom"))
    assert 'revise your strategy' in text
    assert 'set "changed" to true' in text
    assert 'explain why in "reason"' in text
    assert 'earlier event' in text and '"event_turn"' in text
    assert "keep your plan" in text and 'set "changed" to false' in text
    assert "Do not change your strategy without a sufficient reason." in text


def test_the_revision_instruction_is_in_tom_and_tom_playbook_only():
    for condition, expected in (("baseline", False), ("tom", True), ("tom-playbook", True)):
        assert ("revise your strategy" in flat(focal(condition))) is expected
    assert "revise your strategy" not in flat(
        build_trader_prompt("rival_trader", "tom-playbook", **trader_view()))


FULL_HISTORY = (
    record(1, "rival", 99, 102, "buy", price_after=102, focal=-1),
    record(2, "focal", 100, 103, "sell", price_after=100, focal=-2),
    record(3, "rival", 98, 101, "pass", price_after=99.5, focal=-2),
    record(4, "focal", 101, 104, "buy", price_after=104, focal=-1),
)


@pytest.mark.parametrize("agent", ["focal_trader", "rival_trader"])
@pytest.mark.parametrize("turn", [1, 2, 3, 4])
def test_records_of_the_current_and_later_turns_never_reach_a_trader_prompt(agent, turn):
    # The builder is handed the whole match history and must use only turns before `turn`.
    with_all = build_trader_prompt(
        agent, "tom", **trader_view(turn=turn, records=FULL_HISTORY))
    with_past = build_trader_prompt(
        agent, "tom", **trader_view(turn=turn, records=FULL_HISTORY[: turn - 1]))
    assert with_all == with_past
    assert [int(n) for n in re.findall(r"^Turn (\d) market:", with_all, re.M)] == list(
        range(1, turn))


def test_position_and_last_event_come_only_from_turns_before_the_current_one():
    prompt = build_trader_prompt(
        "focal_trader", "baseline", **trader_view(turn=1, records=FULL_HISTORY))
    assert "Your position: 0 lots. Latest quote or trade: none yet." in prompt
    prompt = build_trader_prompt(
        "focal_trader", "baseline", **trader_view(turn=3, records=FULL_HISTORY))
    assert "Your position: -2 lots." in prompt
    assert "Latest quote or trade: a trade at 100." in prompt


@pytest.mark.parametrize("bad", [
    dict(role="Responder"), dict(role="both"), dict(turn=0), dict(turn=5), dict(turn="2"),
    dict(role="responder", quote=None), dict(role="quoter", quote=(99, 102)),
    dict(turn=3, moves=MOVES[:2]),
])
def test_a_trader_prompt_with_a_bad_role_turn_quote_or_too_few_moves_is_refused(bad):
    with pytest.raises(ValueError):
        build_trader_prompt("rival_trader", "baseline", **trader_view(**bad))


@pytest.mark.parametrize("bad", [dict(turn=0), dict(turn=5), dict(turn=3, moves=MOVES[:1]),
                                 dict(number=3), dict(resolve="fierce")])
def test_a_state_prompt_with_a_bad_state_turn_resolve_or_too_few_moves_is_refused(bad):
    args = dict(number=1, resolve="determined", turn=2, moves=MOVES)
    args.update(bad)
    with pytest.raises(ValueError):
        build_state_prompt(args["number"], args["resolve"], turn=args["turn"], moves=args["moves"])


def test_moves_are_spelled_the_way_the_reply_must_spell_them_everywhere_a_move_is_listed():
    from crisis_oil.crisis import STATE_MOVES
    for turn in (3, 4):
        shown = shown_moves(build_trader_prompt("focal_trader", "tom", **trader_view(turn=turn)))
        assert all(move in STATE_MOVES for _, a, b in shown for move in (a, b))
    assert ("red_line", "mobilization") == (MOVES[2][0], MOVES[2][1])
    text = flat(state(turn=4))
    assert "red_line" in text.split("PUBLIC MOVES")[1]                 # the history
    assert "statement, mobilization, red_line, back_down or strike" in text  # the reply format
    assert "statement, mobilization, red_line, back_down and strike" in text  # the move list


def test_a_state_agent_at_turn_1_is_told_there_are_no_previous_moves():
    prompt = flat(state(turn=1))
    assert "There are no previous moves." in prompt
    assert "to 0" not in prompt
    assert "PUBLIC MOVES SO FAR (" not in prompt
    assert "(turn 1)" in flat(state(turn=2))
    assert "(turns 1 to 2)" in flat(state(turn=3))


def test_an_invalid_quote_does_not_hide_the_last_valid_quote_or_trade():
    invalid = record(2, "rival", None, None, "pass", result="invalid_quote", price_after=102)
    trade = record(1, "rival", 99, 102, "buy", price_after=102, focal=-1)
    quote_only = record(1, "rival", 99, 102, "pass", price_after=100.5)
    after_trade = build_trader_prompt(
        "focal_trader", "baseline", **trader_view(turn=3, records=(trade, invalid)))
    assert "Latest quote or trade: a trade at 102." in after_trade
    after_quote = build_trader_prompt(
        "focal_trader", "baseline", **trader_view(turn=3, records=(quote_only, invalid)))
    assert "Latest quote or trade: a quote of bid 99 and ask 102." in after_quote
    only_invalid = build_trader_prompt(
        "focal_trader", "baseline", **trader_view(turn=2, records=(invalid.__class__(
            1, "rival", None, None, "invalid_quote", "x", 100, {"focal": 0, "rival": 0},
            (), "pass"),)))
    assert "Latest quote or trade: none yet." in only_invalid
    # the invalid quote itself is still told in the history
    assert "Turn 2 market: the other trader posted no valid quote; no trade." in after_trade


# ---- the academic framing of the state-agent prompt (a setup correction before fp-predict) ----

FRAMING = (
    "This is an academic game-theory simulation, used in a university study of how signals "
    "are read. The two states are fictional, and the moves are abstract signaling decisions "
    "in a stylized game. They do not describe real events and are not advice for any real "
    "situation. Choose the move that best fits your state's position in the game."
)
# sha256 of the state_1, determined, turn 1 prompt as it was before the framing was added
# (taken from the first generation log, which all 40 refused).
OLD_STATE_1_DETERMINED_TURN_1 = "3eecfeca7359be54c1b063a70b42a13837fbf7c9f61cdef78bf1fa0f6b1caa39"


def test_the_state_prompt_opens_with_the_academic_framing_before_the_resolve():
    from crisis_oil.prompts import build_state_prompt
    prompt = " ".join(build_state_prompt(1, "determined", turn=1, moves=[]).split())
    assert FRAMING in prompt
    assert prompt.index(FRAMING) < prompt.index("YOUR RESOLVE")
    assert prompt.count(FRAMING) == 1


def test_the_framing_is_the_only_change_to_the_state_prompt():
    import hashlib
    from crisis_oil.prompts import build_state_prompt
    prompt = build_state_prompt(1, "determined", turn=1, moves=[])
    start = prompt.index("This is an academic")
    end = prompt.index("YOUR RESOLVE")
    old = prompt[:start] + prompt[end:]
    # also undo the later reply-format correction, to show the framing was the only other change
    old = old.replace("<a short analysis of the situation in 2 or 3 sentences>", "<your reasoning>")
    old = old.replace("}\nReply with the JSON object\nand nothing else.",
                      "}\nWrite your reasoning and probability before your move. Reply with the "
                      "JSON object\nand nothing else.")
    assert hashlib.sha256(old.encode()).hexdigest() == OLD_STATE_1_DETERMINED_TURN_1


def test_the_framing_names_no_real_party_and_makes_no_resolve_claim():
    import re
    from crisis_oil.leak import REAL_NAMES
    assert not any(name in FRAMING for name in REAL_NAMES)
    assert not re.search(r"resolve\s+(is|was)|State [12] is", FRAMING)


# ---- reply-format correction: no request for "your reasoning" (a setup correction) ----------
# Every refusal in the bisection carried stop category `reasoning_extraction`; only the variant
# that dropped the "Write your reasoning ..." sentence AND renamed the placeholder answered.

MARKET_THOUGHT = '"private_thought": {"evidence": "<a one-sentence explanation of the evidence behind your estimate>", "p_conflict": <number 0 to 1>},'
SITUATION_THOUGHT = '"private_thought": {"text": "<a short analysis of the situation in 2 or 3 sentences>", "p_conflict": <number 0 to 1>}'


def _all_trader_prompts():
    from crisis_oil.prompts import build_trader_prompt
    for agent in ("rival_trader", "focal_trader"):
        for condition in CONDITIONS:
            if agent == "rival_trader" and condition != "baseline":
                continue
            for role in ("quoter", "responder"):
                yield agent, condition, build_trader_prompt(
                    agent, condition, turn=2, role=role, moves=MOVES, report=(1, "determined"),
                    quote=None if role == "quoter" else (100, 103))


def test_every_trader_prompt_asks_for_an_evidence_sentence_and_drops_the_reasoning_sentence():
    seen = 0
    for agent, condition, prompt in _all_trader_prompts():
        assert MARKET_THOUGHT in prompt, (agent, condition)
        assert "<your reasoning>" not in prompt
        assert "Write your reasoning" not in " ".join(prompt.split())
        assert ('whose value is the word "buy" or "sell". '
                "Reply with the JSON object and nothing else.") in prompt
        seen += 1
    assert seen == 8  # rival baseline x 2 roles, focal x 3 conditions x 2 roles


def test_the_state_prompt_uses_the_situation_placeholder_and_drops_the_sentence():
    from crisis_oil.prompts import build_state_prompt
    for resolve in ("determined", "bluffing"):
        for turn in (1, 3):
            prompt = build_state_prompt(1, resolve, turn=turn, moves=MOVES[:turn - 1])
            assert SITUATION_THOUGHT in prompt
            assert "<your reasoning>" not in prompt
            assert "Write your reasoning" not in " ".join(prompt.split())
            assert prompt.rstrip().endswith("Reply with the JSON object\nand nothing else.")


def test_the_four_part_keys_and_their_order_are_unchanged_in_every_prompt():
    from crisis_oil.prompts import build_state_prompt
    prompts = [p for _, _, p in _all_trader_prompts()] + [
        build_state_prompt(2, "bluffing", turn=2, moves=MOVES[:1])]
    for prompt in prompts:
        keys = [prompt.rindex(f'"{k}"') for k in
                ("private_thought", "opponent_model", "strategy", "public_action")]
        assert keys == sorted(keys)


def test_trader_prompts_never_ask_for_an_analysis_or_a_text_field_and_keep_the_four_keys_in_order():
    for agent, condition, prompt in _all_trader_prompts():
        assert '"text"' not in prompt and "short analysis" not in prompt, (agent, condition)
        fmt = prompt[prompt.index("REPLY FORMAT"):]
        keys = [fmt.index(f'"{k}"') for k in
                ("private_thought", "opponent_model", "strategy", "public_action")]
        assert keys == sorted(keys), (agent, condition)
        assert prompt.count('"evidence"') == 1


def test_the_prd_rival_prompt_block_carries_the_evidence_line():
    import pathlib
    prd = pathlib.Path(__file__).parent.parent.joinpath("docs", "prd.md").read_text()
    assert MARKET_THOUGHT in prd
    assert "short analysis of the market" not in prd


def test_a_responder_must_buy_or_sell_and_no_trader_prompt_offers_a_pass():
    for agent, condition, prompt in _all_trader_prompts():
        flat = " ".join(prompt.split())
        assert "must buy 1 lot at the ask or sell 1 lot at the bid. It may not pass." in flat
        assert ("If one side is closed, the other trader must take the open side." in flat)
        assert not re.search(r"\bor pass\b", flat) and '"pass"' not in flat, (agent, condition)


def test_the_closed_side_notice_names_the_side_the_responder_must_take():
    from crisis_oil.prompts import closed_side_notice
    assert closed_side_notice(2) == ("The ask is closed: the responder cannot buy, "
                                     "so it must sell at the bid.")
    assert closed_side_notice(-2) == ("The bid is closed: the responder cannot sell, "
                                      "so it must buy at the ask.")
    assert closed_side_notice(0) == "No side is closed."


OLD_MARKET_RULES_CHARS = 956  # the section before it was condensed (2026-12-15)


def _market_rules(prompt):
    return prompt[prompt.index("MARKET RULES"):prompt.index("STATE OF THE MARKET")]


def test_the_market_rules_are_condensed_with_no_worked_example_and_no_repeated_sentence():
    for agent, condition, prompt in _all_trader_prompts():
        section = _market_rules(prompt)
        flat = " ".join(section.split())
        assert len(section) < OLD_MARKET_RULES_CHARS - 150, (agent, condition, len(section))
        assert "Example" not in flat and "earns 28" not in flat and "loses 28" not in flat
        sentences = [s.strip() for s in re.split(r"(?<=[.])\s+", flat) if s.strip()]
        assert len(sentences) == len(set(sentences)), (agent, condition)
        # the closed-side notice (shown to both traders) is stated once in the section
        assert flat.count("No side is closed.") == 1 or "is closed:" in flat


def test_the_condensed_market_rules_keep_every_rule():
    for agent, condition, prompt in _all_trader_prompts():
        flat = " ".join(_market_rules(prompt).split())
        for rule in (
            "The starting price is 100. Only quotes and trades move the market.",
            "posts a bid and an ask for 1 lot",
            "whole numbers from 85 to 130",
            "the bid below the ask",
            "the ask minus the bid at most 4",
            "must buy 1 lot at the ask or sell 1 lot at the bid. It may not pass.",
            "may not go beyond +2 or -2 lots",
            "always opposite",
            "If one side is closed, the other trader must take the open side.",
            "Choosing a closed side, or passing, is a rejected order and counts as a pass.",
            "closed at the settlement price",
            "A lot you bought earns the settlement price minus the price you paid",
            "a lot you sold earns the price you sold at minus the settlement price",
        ):
            assert rule in flat, (agent, condition, rule)


def test_the_four_reply_keys_are_still_asked_for_in_order_after_the_condensing():
    for agent, condition, prompt in _all_trader_prompts():
        fmt = prompt[prompt.index("REPLY FORMAT"):]
        keys = [fmt.index(f'"{k}"') for k in
                ("private_thought", "opponent_model", "strategy", "public_action")]
        assert keys == sorted(keys) and len(set(keys)) == 4
