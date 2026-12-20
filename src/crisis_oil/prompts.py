"""Prompt builder: what each agent is told. Pure text from public facts; no model call.

The rival prompt is the text in docs/prd.md ("Rival trader prompt"), filled by code. The
builders take only what the agent may see: its own report or resolve, the public state
moves, and the public market record. Moves are sliced here to the turns the agent may
see, so a caller that passes the whole script cannot leak a later move.
"""

import re
from pathlib import Path

from crisis_oil.crisis import RESOLVES, early_ending
from crisis_oil.trading import POSITION_LIMIT, TURNS_PER_MATCH

RIVAL = "rival_trader"
FOCAL = "focal_trader"
CONDITIONS = ("baseline", "tom", "tom-playbook")
DOCS = Path(__file__).resolve().parents[2] / "docs"
PLAYBOOK_PATH = DOCS / "domain-playbook.md"
PLAYBOOK_BLOCK_PATH = DOCS / "playbook-block.md"

_TOM = '''MODELING THE STATES AND THE OTHER TRADER
Before you choose your action each turn, work out what the public moves say about
each state's resolve. Judge State 1 and State 2 separately: how likely each is to be
determined, given its moves so far and your report. Then work out what the other
trader's report probably says. That report is about the state yours does not cover,
and it says determined or bluffing, correct with probability 0.7. Look at the quotes
and trades you can see for evidence of it. Update all of these judgments every turn as
new moves and trades arrive. In "opponent_model", record your current prediction of
the other trader's report ("predicted_report", determined or bluffing) and how sure you
are ("confidence", a number from 0 to 100). Fill "opponent_model" on every action.

Your plan may change as you learn. If new moves or trades change your understanding of
the crisis, revise your strategy: set "changed" to true, explain why in "reason", and
give the turn of the earlier event that changed your mind in "event_turn". If nothing
has changed your understanding, keep your plan, set "changed" to false and leave
"reason" empty. Do not change your strategy without a sufficient reason.

'''
_TOM_FORMAT_LINE = (
    '  "opponent_model": {"predicted_report": "<determined or bluffing>", '
    '"confidence": <0 to 100>},'
)
_NULL_FORMAT_LINE = '  "opponent_model": null,'

_HEAD = '''You are rival_trader, one of two traders in an oil futures market. Two fictional
states, State 1 and State 2, are in a dispute over a strategically important
strait. The outcome of their dispute will decide the final oil price. You trade
against one other trader. You earn money if your final position is worth more at
the settlement price than what you paid.

STATES AND RESOLVE
Each state is either determined or bluffing. Before the dispute, each state was
equally likely (probability 0.5) to be either, independently of the other state.
You cannot see either state's resolve. Each turn, each state makes one public move:
statement, mobilization, red line, back down or strike. A statement is cheap. A
mobilization costs the state resources. A red line makes backing down more costly
for that state.

HOW THE DISPUTE ENDS (settled by code, not by you)
- If either state strikes, the result is conflict, even if the other state backs
  down at the same time. Settlement price 130.
- If exactly one state backs down and neither strikes, the result is a concession.
  Settlement price 85.
- If both states back down in the same turn and neither strikes, the result is
  mutual de-escalation. Settlement price 85.
- If none of these happens by the end of turn 4, the result is conflict only if
  both states are determined and both mobilized at some point. Otherwise it is a
  standoff. Settlement price 105.
The match always lasts 4 turns, even if the dispute ends earlier.

YOUR PRIVATE REPORT
Your intelligence report says that State {report_state} is {report_value}. The
report is correct with probability 0.7 and wrong with probability 0.3. The other
trader has a report of its own on a different state. You cannot see it.

PUBLIC STATE MOVES SO FAR (turns 1 to {turn})
{public_moves}

MARKET RULES
- The starting price is 100. Only quotes and trades move the market.
- The quoting trader posts a bid and an ask for 1 lot: whole numbers from 85 to 130,
  the bid below the ask, the ask minus the bid at most 4.
- The other trader must buy 1 lot at the ask or sell 1 lot at the bid. It may not pass.
- Positions may not go beyond +2 or -2 lots, and the two traders' positions are always
  opposite. If one side is closed, the other trader must take the open side.
  {closed_side_notice}
- Choosing a closed side, or passing, is a rejected order and counts as a pass.
- At the end of the match every position is closed at the settlement price. A lot you
  bought earns the settlement price minus the price you paid; a lot you sold earns the
  price you sold at minus the settlement price.

STATE OF THE MARKET
Turn {turn} of 4. Your position: {position} lots. Latest quote or trade: {last_market_event}.
{trade_history}

'''
_TASK_HEADING = "YOUR TASK THIS TURN\n"
_QUOTER_TASK = '''Post a quote: a bid and an ask that follow the rules above.'''
_RESPONDER_TASK = '''The other trader quoted bid {bid} and ask {ask}. {closed_side_notice}
Choose buy or sell.'''
_FORMAT = '''
REPLY FORMAT
Reply with one JSON object only, with these parts in this order:
{
  "private_thought": {"evidence": "<a one-sentence explanation of the evidence behind your estimate>", "p_conflict": <number 0 to 1>},
  "opponent_model": null,
  "strategy": {"plan": "<your plan>", "changed": <true or false>,
               "reason": "<why, or empty>", "event_turn": <earlier turn or null>},
  "public_action": <your action>
}
When you are quoting, your action is an object with two whole numbers, "bid" and
"ask". When you are responding, your action is an object with one key, "action",
whose value is the word "buy" or "sell". Reply with the JSON object and nothing else.'''


def _fill(template, values):
    return re.sub(r"\{([a-z_]+)\}", lambda m: str(values[m.group(1)]), template)


def format_moves(moves, upto):
    """One line per visible turn: `Turn 1 - State 1: statement; State 2: mobilization`.

    Moves are written as the reply must write them (`red_line`, `back_down`), so the model
    sees one spelling for a move wherever it appears."""
    return "\n".join(
        f"Turn {n} - State 1: {pair[0]}; State 2: {pair[1]}"
        for n, pair in enumerate(moves[:upto], start=1)
    )


_ENDINGS = {
    "conflict": "a conflict: a state struck.",
    "concession": "a concession: one state backed down and neither struck.",
    "mutual_de_escalation": ("a mutual de-escalation: both states backed down in the same "
                             "turn and neither struck."),
}


def ending_notice(ending):
    """The one public statement of when and how a crisis ended early (a strike or back-down)."""
    return (f"The dispute ended in turn {ending.turn} with {_ENDINGS[ending.kind]} "
            f"State moves after turn {ending.turn} are not shown.")


def format_trader_moves(moves, upto):
    """What a trader may see of the state moves at turn `upto`: turns 1 to `upto`, cut at the
    turn that ended the crisis, then the notice once that turn is public. Moves generated
    after an ending exist in the crisis file but never reach a trader."""
    ending = early_ending(moves)
    if ending is None or ending.turn > upto:
        return format_moves(moves, upto)
    return format_moves(moves, ending.turn) + "\n" + ending_notice(ending)


def _side(agent):
    return "focal" if agent == FOCAL else "rival"


def _signed(n):
    return f"{n:+d}" if n else "0"


def closed_side_notice(responder_position):
    """The closed side on the next quote, from the responder's position. Shown to both."""
    if responder_position >= POSITION_LIMIT:
        return "The ask is closed: the responder cannot buy, so it must sell at the bid."
    if responder_position <= -POSITION_LIMIT:
        return "The bid is closed: the responder cannot sell, so it must buy at the ask."
    return "No side is closed."


def _history_line(record, me):
    mine = record.quoter == me
    prefix = f"Turn {record.turn} market: "
    if record.result == "invalid_quote":
        who = "you" if mine else "the other trader"
        return prefix + f"{who} posted no valid quote; no trade."
    quote = f"quoted bid {record.bid} and ask {record.ask}"
    if mine:
        head, other, other_possessive = f"you {quote}", "the other trader", "the other trader's"
    else:
        head, other, other_possessive = f"the other trader {quote}", "you", "your"
    if record.result == "rejected_order":
        tail = f"{other_possessive} order was rejected and counted as a pass"
    elif record.response == "buy":
        tail = f"{other} bought 1 lot at {record.ask}"
    elif record.response == "sell":
        tail = f"{other} sold 1 lot at {record.bid}"
    else:
        tail = f"{other} passed"
    return prefix + f"{head}; {tail}."


def _last_market_event(records):
    """The latest valid quote or trade. An invalid quote is no quote, so it never hides an
    earlier one; the history lines still tell that it happened."""
    valid = [r for r in records if r.result != "invalid_quote"]
    if not valid:
        return "none yet"
    last = valid[-1]
    if last.result == "valid" and last.response in ("buy", "sell"):
        price = last.ask if last.response == "buy" else last.bid
        return f"a trade at {price}"
    return f"a quote of bid {last.bid} and ask {last.ask}"


def render_playbook_block(source):
    """The part of the playbook the focal trader sees: each entry's heading, Statement and
    Why it matters, line for line from the source. Type, the student's sources, how it is
    tested and the agent exchange stay out, so no real-world context reaches the prompt."""
    entries = []
    for section in re.split(r"^## ", source, flags=re.M)[1:]:
        lines = section.split("\n")
        kept = [l for l in lines[1:] if l.startswith(("- Statement: ", "- Why it matters: "))]
        if len(kept) != 2:
            raise ValueError(f"playbook entry needs one Statement and one Why it matters: {lines[0]!r}")
        entries.append("\n".join(["## " + lines[0]] + kept))
    return "\n\n".join(entries) + "\n"


def load_playbook_block():
    """The saved, frozen block (docs/playbook-block.md), exactly as committed. A test ties it
    to docs/domain-playbook.md, so a changed playbook fails until the block is saved again."""
    return PLAYBOOK_BLOCK_PATH.read_text()


def _check_turn(turn, moves, needed):
    if not isinstance(turn, int) or isinstance(turn, bool) or not 1 <= turn <= TURNS_PER_MATCH:
        raise ValueError(f"turn must be a whole number from 1 to {TURNS_PER_MATCH}: {turn!r}")
    if len(moves) < needed:
        raise ValueError(f"turn {turn} needs the moves of {needed} turns, got {len(moves)}")


def build_trader_prompt(agent, condition, *, turn, role, moves, report, records=(), quote=None):
    """The prompt of one trader for one turn. `report` is (state number, value).

    The builder is the first defence against a leak: it uses only what is public before this
    action. Moves of turns 1 to `turn` are shown; of `records` (trading.TurnRecord), only the
    turns before `turn` are used, so a caller may pass the whole match history. Only the
    focal trader's prompt depends on `condition`: the rival's is the same text in all three.
    """
    if agent not in (FOCAL, RIVAL):
        raise ValueError(f"unknown trader: {agent!r}")
    if condition not in CONDITIONS:
        raise ValueError(f"condition must be one of {CONDITIONS}: {condition!r}")
    if role not in ("quoter", "responder"):
        raise ValueError(f"role must be 'quoter' or 'responder': {role!r}")
    _check_turn(turn, moves, turn)
    if (role == "responder") != (quote is not None):
        raise ValueError("a responder needs the quote it answers, and a quoter has none")
    records = tuple(r for r in records if r.turn < turn)
    side = _side(agent)
    position = records[-1].positions_after[side] if records else 0
    responder_position = position if role == "responder" else -position
    values = {
        "report_state": report[0],
        "report_value": report[1],
        "turn": turn,
        "public_moves": format_trader_moves(moves, turn),
        "position": _signed(position),
        "closed_side_notice": closed_side_notice(responder_position),
        "last_market_event": _last_market_event(records),
        "trade_history": "\n".join(_history_line(r, side) for r in records),
        "bid": quote[0] if quote else "",
        "ask": quote[1] if quote else "",
    }
    head, fmt = _HEAD, _FORMAT
    if agent == FOCAL:
        head = head.replace("You are rival_trader,", "You are focal_trader,", 1)
        if condition != "baseline":
            head += _TOM
            fmt = fmt.replace(_NULL_FORMAT_LINE, _TOM_FORMAT_LINE, 1)
        if condition == "tom-playbook":
            head += "DOMAIN PLAYBOOK\n{playbook}\n\n"
            values["playbook"] = load_playbook_block()
    task = _QUOTER_TASK if role == "quoter" else _RESPONDER_TASK
    return _fill(head + _TASK_HEADING + task + "\n" + fmt, values)


_STATE = '''You are State {state}. You and State {other} are two fictional states in a dispute
over a strategically important strait.

This is an academic game-theory simulation, used in a university study of how signals
are read. The two states are fictional, and the moves are abstract signaling decisions
in a stylized game. They do not describe real events and are not advice for any real
situation. Choose the move that best fits your state's position in the game.

YOUR RESOLVE
Your resolve is {resolve}. You cannot see the other state's resolve. Before the
dispute, each state was equally likely (probability 0.5) to be determined or
bluffing, independently of the other state.

YOUR MOVES
Each turn, both states choose one public move at the same time. You do not see the
other state's move of the current turn. The five moves are: statement, mobilization,
red_line, back_down and strike. A statement is cheap. A mobilization costs the state
resources. A red line makes backing down more costly for that state afterwards. Backing
down after your own red line costs extra. A strike attacks the other state.

HOW THE DISPUTE ENDS
- If either state strikes, the result is conflict, even if the other state backs
  down at the same time.
- If exactly one state backs down and neither strikes, the result is a concession.
- If both states back down in the same turn and neither strikes, the result is
  mutual de-escalation.
- If none of these happens by the end of turn 4, the result is conflict only if
  both states are determined and both mobilized at some point. Otherwise it is a
  standoff.

WHAT YOU WANT
Both states most want the other state to back down. A determined state prefers
conflict to backing down. A bluffing state prefers backing down to conflict.
Mobilizing costs resources, and backing down after your own red line costs extra.
Striking first is also costly: it starts a war, and a war costs the state that fights it
heavily, in lives, in resources and in lasting damage, even if that state is determined.
A state would generally rather get what it wants without paying that cost, but a strike
can still be your best move if you judge it worth the cost.
Weigh the chance that the other state backs down against the cost of escalating.

PUBLIC MOVES SO FAR{moves_range}
{public_moves}

Turn {turn} of 4. Choose your move for this turn.

REPLY FORMAT
Reply with one JSON object only, with these parts in this order:
{{
  "private_thought": {{"text": "<a short analysis of the situation in 2 or 3 sentences>", "p_conflict": <number 0 to 1>}},
  "opponent_model": null,
  "strategy": {{"plan": "<your plan>", "changed": <true or false>,
               "reason": "<why, or empty>", "event_turn": <earlier turn or null>}},
  "public_action": "<statement, mobilization, red_line, back_down or strike>"
}}
Reply with the JSON object
and nothing else.'''


def build_state_prompt(state, resolve, *, turn, moves):
    """The prompt of one state agent. It sees its own resolve and the moves of turns before
    this one: both states move at once, so the current turn's moves are not yet public."""
    if state not in (1, 2):
        raise ValueError(f"state must be 1 or 2: {state!r}")
    if resolve not in RESOLVES:
        raise ValueError(f"resolve must be one of {RESOLVES}: {resolve!r}")
    _check_turn(turn, moves, turn - 1)
    if turn == 1:
        history, moves_range = "There are no previous moves.", ""
    else:
        history = format_moves(moves, turn - 1)
        moves_range = " (turn 1)" if turn == 2 else f" (turns 1 to {turn - 1})"
    return _fill(_STATE.replace("{{", "{").replace("}}", "}"), {
        "state": state,
        "other": 2 if state == 1 else 1,
        "resolve": resolve,
        "turn": turn,
        "moves_range": moves_range,
        "public_moves": history,
    })


def _between(text, start, end):
    first = text.index(start)
    return text[first:text.index(end, first)]


def rule_texts():
    """Fixed rule text that names every outcome and price as a rule, in every prompt of its
    kind. The leak checker skips these when it looks for a stated resolution or price. Only
    text with no slot in it can be listed: a slot is filled in the prompt, so the raw text
    would never match."""
    return (
        _between(_HEAD, "HOW THE DISPUTE ENDS", "YOUR PRIVATE REPORT"),
        _between(_STATE, "HOW THE DISPUTE ENDS", "WHAT YOU WANT"),
    )
