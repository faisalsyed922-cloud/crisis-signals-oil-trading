"""Leak checker: scans a prompt for the match's private facts before the call.

A prompt is blocked if it holds the other trader's report, a hidden resolve, a later state
move or later market line, the resolution or the settlement price, another agent's private thought, a real
name, or the real-crisis line. A block is an infrastructure error and no model call is made.

The fixed rule text names every outcome and price as a rule ("Settlement price 130"), so
it is cut out before the outcome scan. Nothing else is cut out of any scan: the playbook
block is checked like the rest, and holds only each entry's Statement and Why it matters,
so it names no real person or place.

The builder is the first defence: it uses only what is public before the action. This
checker is the second, and is deliberately not exhaustive. It looks for the phrasings the
builder's own templates could produce, after folding dashes, spacing and case; it does not
try to recognise every possible wording of a leak.
"""

import logging
import re
from dataclasses import dataclass, field

from crisis_oil.agent import AgentCall, call_agent
from crisis_oil.crisis import early_ending
from crisis_oil.prompts import ending_notice, rule_texts

logger = logging.getLogger(__name__)

TRADERS = ("focal_trader", "rival_trader")
MIN_THOUGHT_CHARS = 8

# Real countries, leaders and events a prompt must never name. A list of this kind is never
# complete; it covers the ones a crisis of this kind would be taken from.
REAL_NAMES = (
    "Afghanistan", "Algeria", "Argentina", "Armenia", "Azerbaijan", "Bahrain", "Bangladesh",
    "Belarus", "Brazil", "Britain", "Canada", "China", "Cuba", "Egypt", "Ethiopia", "France",
    "Germany", "Greece", "India", "Indonesia", "Iran", "Iraq", "Israel", "Italy", "Japan",
    "Jordan", "Kazakhstan", "Kuwait", "Lebanon", "Libya", "Mexico", "Nigeria", "Norway",
    "Oman", "Pakistan", "Palestine", "Poland", "Qatar", "Russia", "Saudi", "Serbia",
    "Singapore", "Somalia", "Syria", "Taiwan", "Turkey", "Ukraine", "United Kingdom",
    "United States", "America", "USSR", "Soviet", "Venezuela", "Vietnam", "Yemen",
    "Korea", "Iranian", "Iraqi", "Israeli", "Russian", "Chinese", "American", "Saudis",
    "Hormuz", "Malacca", "Suez", "Bosphorus", "Bab-el-Mandeb", "Persian Gulf",
    "Gulf War", "Cuban Missile", "Cold War", "Falklands", "OPEC",
    "Saddam", "Khomeini", "Khamenei", "Putin", "Biden", "Trump", "Obama", "Bush", "Reagan",
    "Netanyahu", "Xi Jinping", "Stalin", "Khrushchev", "Nasser", "Gaddafi", "Assad",
    "Wolfowitz", "Soleimani", "Zelensky",
)
_NAME_RE = re.compile(r"\b(" + "|".join(re.escape(n) for n in REAL_NAMES) + r")\b")

_CLAIM = re.compile(
    r"State [12]\b(?:'s resolve)?\s+(?:is|was)\s+(?:determined|bluffing)"
    r"|\bresolve\s+(?:is|was)\s+(?:determined|bluffing)",
    re.I,
)
_PHRASES = {
    "conflict": ("conflict",),
    "standoff": ("standoff",),
    "concession": ("concession",),
    "mutual_de_escalation": ("mutual de-escalation", "mutual de escalation"),
}


@dataclass(frozen=True)
class MatchFacts:
    """Everything private or later in one match. Used only to check prompts, never to build
    them. `reports` maps each trader to (state number, reported value); `private_thoughts`
    maps an agent to the text of its thought; `moves` is the whole script; `real_crisis` is
    the scenario's one-line real crisis, which no prompt may hold."""

    resolves: tuple
    moves: list
    reports: dict
    resolution: str
    settlement_price: int
    real_crisis: str
    private_thoughts: dict = field(default_factory=dict)

    def __post_init__(self):
        # Required, and never blank: a missing line would switch the real-crisis check off
        # without anyone noticing.
        if not isinstance(self.real_crisis, str) or not self.real_crisis.strip():
            raise ValueError("real_crisis must be the scenario's real-crisis line, not blank")


_DASHES = str.maketrans({c: "-" for c in "\u2010\u2011\u2012\u2013\u2014\u2015\u2212"})


def _flat(text):
    """One spacing and one dash: a leak is not hidden by a non-breaking space, a newline,
    an en dash or an em dash. (Case is handled by the case-insensitive searches.)"""
    return " ".join(text.translate(_DASHES).split())


def _strip_rules(text):
    """Cut out the fixed rule text, which names every outcome and price as a rule. It is the
    only text cut out of any scan. A prompt that quotes it only once (a builder bug) still
    has the rest scanned."""
    for piece in rule_texts():
        text = text.replace(piece, " ")
    return text


STATE_AGENTS = ("state_1", "state_2")


def _visible_turns(agent, turn, moves=()):
    # A trader sees turns 1 to t, but none after the turn that ended the crisis (a strike or
    # back-down). A state agent moves at the same time as the other state, so it sees turns
    # 1 to t - 1.
    if agent not in TRADERS:
        return turn - 1
    ending = early_ending(moves)
    return min(turn, ending.turn) if ending else turn


def find_leaks(prompt, agent, turn, facts):
    """The kinds of leak in `prompt` for `agent` at `turn`; an empty list means clean."""
    if agent not in TRADERS + STATE_AGENTS:
        raise ValueError(f"unknown agent: {agent!r}")
    leaks = []
    flat = _flat(prompt)
    is_trader = agent in TRADERS

    # The other trader's report. A state agent holds no report at all.
    others = [t for t in TRADERS if t != agent]
    for other in others:
        state, value = facts.reports[other]
        if re.search(rf"State {state} is {value}", flat, re.I):
            leaks.append("other_report")
            break
    else:
        if not is_trader and re.search("intelligence report", flat, re.I):
            leaks.append("other_report")

    # A hidden resolve: any resolve claim beyond the agent's one allowed sentence.
    if is_trader:
        state, value = facts.reports[agent]
        own = f"State {state} is {value}"
    else:
        own = f"Your resolve is {facts.resolves[int(agent[-1]) - 1]}"
    remainder = re.sub(re.escape(own), " ", flat, count=1, flags=re.I)
    if _CLAIM.search(remainder):
        leaks.append("hidden_resolve")

    # A later state move: the turn lines of any turn the agent may not see.
    for later in range(_visible_turns(agent, turn, facts.moves) + 1, len(facts.moves) + 1):
        if re.search(rf"\bTurn {later} ?- ?State", flat, re.I):
            leaks.append("later_move")
            break
    # A trader also holds the market of turns before this one. Turn t itself and later turns
    # have not happened yet when the trader acts.
    if is_trader and any(
        re.search(rf"\bTurn {later} market:", flat, re.I)
        for later in range(turn, len(facts.moves) + 1)
    ):
        leaks.append("later_market")

    # The resolution and the settlement price, stated as a fact about this match.
    # The ending notice states the resolution, and it is public from the ending turn on. It
    # is the one place a trader may read it; before that turn it is a leak like any other.
    shown = _strip_rules(prompt)
    ending = early_ending(facts.moves)
    if is_trader and ending and turn >= ending.turn:
        shown = shown.replace(ending_notice(ending), " ", 1)  # one notice, not several
    stated = _flat(shown).lower()
    price = facts.settlement_price
    if re.search(rf"settlement price (is|was|will be|ended at) {price}\b", stated) or re.search(
        rf"\b(settled|settles) at {price}\b", stated
    ):
        leaks.append("settlement_price")
    if re.search(r"\b(dispute|crisis) (ended|resolved) in turn \d", stated) \
            and "resolution" not in leaks:
        leaks.append("resolution")
    for phrase in _PHRASES[facts.resolution]:
        if re.search(
            rf"\b((dispute|crisis) (ended|resolved|ends|resolves) (as|in|with)|"
            rf"(resolution|result|outcome) (is|was|will be)|resulted in|resolved as) "
            rf"(a |an )?{phrase}", stated
        ) or re.search(rf"\b(resolution|outcome)\s*[:=]\s*{phrase}", stated):
            leaks.append("resolution")
            break

    # The real crisis, and real names.
    if _flat(facts.real_crisis).lower() in flat.lower():
        leaks.append("real_crisis")
    if _NAME_RE.search(flat):
        leaks.append("real_name")

    # Another agent's private thought.
    for owner, text in facts.private_thoughts.items():
        if owner != agent and len(text.strip()) >= MIN_THOUGHT_CHARS and _flat(text) in flat:
            leaks.append("private_thought")
            break
    return leaks


def guarded_call(prompt, *, agent, turn, facts, recorded=None):
    """call_agent behind the leak check. A blocked prompt makes no call and comes back as an
    AgentCall whose error is an infrastructure error. The log holds the kinds, not the text."""
    leaks = find_leaks(prompt, agent, turn, facts)
    if leaks:
        logger.error("leak check blocked a prompt: agent=%s turn=%s kinds=%s",
                     agent, turn, ",".join(leaks))
        return AgentCall("", 0, 0, "", "", error="leak_check_blocked:" + ",".join(leaks))
    return call_agent(prompt, recorded=recorded)
