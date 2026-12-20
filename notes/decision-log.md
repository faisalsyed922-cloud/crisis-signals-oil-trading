# Decision log

## 2026-12-15: session-close secret scan false positive (agent-written record)

This entry is a factual record written by the agent. It is not one of the student's "my words" lines.

- **What:** the old session-close scan pattern `sk-ant-[A-Za-z0-9_-]{20,}` matched the ordinary test string `"desk-ant-colony-optimisation-heuristic"` at `tests/test_trace.py:154`, because the pattern had no word boundary and read the tail of "desk-ant-..." (the letters "sk" ending the word "desk") as the start of a key. The same string appears in the session transcript `transcripts/1223fd64-94a6-4f64-862d-0e737cd7cfd6.jsonl`, which records the commands that wrote it.
- **Where in history:** the string entered the repo in commit `520a50e` ("Agent call, failure rule, trace, budget guard, replay. Closes #2"), so a history search with the old pattern lists that commit.
- **Not a key:** the string is a test input that checks ordinary hyphenated text is not redacted (`test_ordinary_text_is_written_unchanged_and_not_flagged`). With a word boundary before `sk-ant-`, the scan finds nothing in the working tree or in history. No key was ever written.
- **Change made:** the scan in `.claude/skills/session-close/SKILL.md` now requires that `sk-ant-`, `ghp_` and `github_pat_` do not continue a word. A scan without the boundary, such as the manual's, will flag the same string.

## D-01 Simultaneous endings and the turn-4 rule (grill Q3)
- Session and entry: transcripts/0c5ac96b-e44f-44f5-8264-a8dd57d3dd9d.jsonl, entry 8 of transcripts/DIALOGUE.md (session 2; my reply is entry 9)
- The agent proposed (quote, 8 words or more): "**Both back down in the same turn:** I propose a **standoff**, since neither side won."
- My words (quote, 12 words or more): "however, if both states back down, i would classify that as mutual de-escalation and settle it at 85, the same price as a concession. neither side necessarily wins, but from an oil market perspective, the immediate risk of a supply disruption has decreased. i would also modify the rule for unresolved crises at the end of turn 4. two determined states don't necessarily end up in conflict simply because neither is willing to concede. governments can remain in prolonged standoffs while recognizing that initiating a conflict would be extremely costly. i would only trigger conflict at the end of turn 4 if both states are determined and both have mobilized at some point during the crisis."
- Decision: MODIFY
- Reason: With mutual de-escalation, the immediate threat to a steady supply of oil has certainly decreased. I believed that mobilization is the crux wehn trying to determine between what could actually be a conflict and what is simply a standoff
- Effect: `resolve_crisis` in `src/crisis_oil/crisis.py` and the resolution rules of `docs/prd.md`: two back-downs in one turn are mutual de-escalation settled at 85, not a standoff at 105, and an unresolved crisis after turn 4 is a conflict only if both states are determined and both mobilized.

## D-02 Naive guess by direction, not a fixed price (grill Q7)
- Session and entry: transcripts/0c5ac96b-e44f-44f5-8264-a8dd57d3dd9d.jsonl, entry 16 of transcripts/DIALOGUE.md (session 2; my reply is entry 17)
- The agent proposed (quote, 8 words or more): "**Determined:** the rival bought, or quoted a midpoint above 100."
- My words (quote, 12 words or more): "i accept the 85 to 130 quote range, but i would modify the naive prediction rule. using 100 as a fixed threshold could introduce an upward bias because two of the three settlement prices are above 100. instead, i would look at changes in the rival's midpoint. if the rival raises its midpoint or buys, predict determined."
- Decision: MODIFY
- Reason: Using 100 as a fixed threshold could have created an upward bias in naive prediction, particularly since 2/3 settlement prices are > 100.
- Effect: `naive_guess` in `src/crisis_oil/trading.py` and the naive-guess scoring decision in `docs/prd.md`: the guess follows the direction of the rival's latest quote or trade, passes skipped, with bluffing as the default.

## D-03 Real crises before simulated ones (grill Q10)
- Session and entry: transcripts/0c5ac96b-e44f-44f5-8264-a8dd57d3dd9d.jsonl, entry 22 of transcripts/DIALOGUE.md (session 2; my reply is entry 23)
- The agent proposed (quote, 8 words or more): "You match each to a real crisis, with one line and a source."
- My words (quote, 12 words or more): "i would modify the order by identifying five real crises and documenting their general signaling patterns before selecting the simulated scenarios. matching historical events afterward could make the connection feel forced."
- Decision: MODIFY
- Reason: Simulated scenarios should be based on actual geopolitical events; I did not want them trying to find some historical basis after it had happened.
- Effect: `notes/real-crises.md` (five real crises with sources, written before any scenario). The five scenarios were later scripted from them (`notes/scenario-moves.json`, `scenarios/*.json`; `notes/setup-corrections.md` section 4).

## D-04 Always-buy benchmark and the focal position (ticket #1 review)
- Session and entry: transcripts/41ea3474-ca44-421b-bbe5-b3c8ed4ba525.jsonl, entry 6 of transcripts/DIALOGUE.md (session 4; my reply is entry 7)
- The agent proposed (quote, 8 words or more): "The always-buy benchmark judges "executable" from the focal trader's real position."
- My words (quote, 12 words or more): "always-buy benchmark: i disagree with using the focal trader's actual position to determine whether the benchmark can buy. the benchmark is supposed to represent an independent strategy, so it should use valid logged rival asks and its own position limit of ±2. document that these quotes may not reflect what an actual always-buyer would have received."
- Decision: REJECT
- Reason: Benchmark should be totally independent. If the focal trader's past decisions affected his next trading opportunities on a new strategy, that would corrupt the experiment.
- Effect: `always_buy_pnl` in `src/crisis_oil/trading.py`: an independent always-buyer on the logged valid rival asks with its own limit of +2, and a docstring caveat: "the logged rival quotes were made against the focal trader, not against an always-buyer."

## D-05 Closed-side picks recorded as valid (ticket #4 review)
- Session and entry: transcripts/1f4cda39-8c7a-4ed9-99f3-5a972c33b8d7.jsonl, entry 7 of transcripts/DIALOGUE.md (session 7; my reply is entry 9)
- The agent proposed (quote, 8 words or more): "Do you want me to fix the closed-side bug test-first, then add the tom-condition auto-pass test and a replay check?"
- My words (quote, 12 words or more): "fix the closed-side bug because we agreed during the grill that selecting a closed side should count as a rejected order, not a valid execution."
- Decision: ACCEPT
- Reason: That would violate trading restrictions; therefore it is not a valid execution.
- Effect: `src/crisis_oil/match.py` now passes the responder's closed sides to `classify_reply`, so a closed-side pick is logged `rejected_order` (`test_picking_a_closed_side_is_a_rejected_order_and_counts_as_a_pass` in `tests/test_match.py`).

## D-06 Responders must trade after the pilot (pilot review)
- Session and entry: transcripts/5cda2282-2938-4818-9713-11552587c7b4.jsonl, entry 14 of transcripts/DIALOGUE.md (session 9; my reply is entry 15)
- The agent proposed (quote, 8 words or more): "Write `detail` to the trace so the next refusals show their stop details."
- My words (quote, 12 words or more): "The pilot shows responders always pass, so P&L is 0 in every match. Change the rule test-first: the responder must buy or sell; if one side is closed at the limit, it must take the open side; auto-pass after a failed quote stays."
- Decision: MODIFY
- Reason: In the pilot, every match resulted in 0 P&L. Therefore I required trades so I could see meaningful results.
- Effect: `src/crisis_oil/replies.py` (a chosen pass is a rejected order), `src/crisis_oil/prompts.py`, `docs/prd.md`, `CONTEXT.md`, and `notes/setup-corrections.md` section 5. Every trace line also carries `detail` (`src/crisis_oil/match.py`).

## D-07 Always-buy benchmark against long bias (grill Q5)
- Session and entry: transcripts/0c5ac96b-e44f-44f5-8264-a8dd57d3dd9d.jsonl, entry 12 of transcripts/DIALOGUE.md (session 2; my reply is entry 13)
- The agent proposed (quote, 8 words or more): "A code-set price that moved with each signal would do their inference for them."
- My words (quote, 12 words or more): "my only concern is that the larger upside associated with conflict could reward traders for consistently taking long positions rather than accurately interpreting geopolitical signals. i would check for this during the pilot and compare trading performance against a simple always-buy benchmark under the same trading constraints."
- Decision: MODIFY
- Reason: Large upside with conflict could result in traders always buying instead of attemtping to interpret the geopolitcal events.
- Effect: the `always_buy_pnl` field of each trace's final line (`src/crisis_oil/trading.py`, `src/crisis_oil/match.py`) and the always-buy rows of `results/summary.csv`.
