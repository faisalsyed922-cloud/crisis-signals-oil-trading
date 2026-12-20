# PRD: Crisis Signals and Oil Trading

Source: `docs/handoffs/01-grill-to-prd.md`, `notes/grill-record.md`, `docs/proposal.md` as corrected by R1 to R7, the course manual, and `CONTEXT.md` (terms). Where the feedback and the proposal differ, the feedback wins. Code decides every rule and score. Claude Haiku 5.5 agents only choose actions.

## Problem Statement

I want to know whether AI traders price geopolitical signals by how informative they are or by how alarming they sound, and whether international relations expertise narrows the gap. I have no harness that plays a crisis between two fictional states, lets two Haiku traders trade oil against it, settles every trade by fixed rules, and returns reproducible numbers with honest uncertainty. A difference between conditions must come from one change in the focal trader's prompt. The budget is hard ($10 cap, stop at $9 spent) and the deadline is tight (tag `fp-final` by 2026-12-15, 6:30 pm Eastern), so the harness must be correct before it spends money.

## Solution

A Python harness in which code alone runs the crisis, the price, the quotes, the settlement and the scoring. It:

1. Generates crises, classifies them into five signaling patterns, and freezes five scripted scenarios, each with a seed. The scenarios' public moves are written by the student from the real crises; the generated crises are kept to estimate how informative each signal is.
2. Plays a match: a focal and a rival Haiku trader over 4 turns, every call through one function, every prompt leak-checked, every failure logged and never retried.
3. Runs three conditions (`baseline`, `tom`, `tom-playbook`) on the same scenarios, seeds and state moves, 4 replicates each, 60 matches, under a budget stop.
4. Writes one JSONL trace per match, then `results/summary.csv` with the five required rows and scenario-grouped bootstrap intervals.
5. Ships tests that use fake or recorded replies and need no API key.

## User Stories

**Crisis and scenarios**
1. As the student, I want each crisis generated as a 4-turn script of state moves, with each state's resolve drawn as determined or bluffing at probability 0.5 independently, so that matches have a public history and a hidden truth and the prior told to traders is true.
2. As the student, I want state agents that see only their own resolve and the past public moves, and move simultaneously, with preferences written in words (no payoff numbers, mobilizing costly, backing down after one's own red line extra costly), so that the model weighs concession against escalation on its own.
3. As the student, I want code to resolve each crisis (a strike is conflict even with a simultaneous back-down; one back-down is a concession; two in the same turn are mutual de-escalation; after turn 4, conflict only if both are determined and both mobilized at some point, otherwise standoff), so that resolutions are reproducible.
4. As the student, I want each crisis tagged by a classifier with the signaling patterns it fits, with crises 1 to 10 marked development and excluded from scenarios and the true shift, so that selection is mechanical and results are held out (R1).
5. As the student, I want the five scenarios' public moves scripted by me from the real crises in `notes/real-crises.md`, in a source file that code checks with the engine and the classifier so that each script fits its pattern and no other, then freezes into `scenarios/` with its real-crisis line, so that every pattern is covered and I cannot cherry-pick. Setup correction 4: the Haiku state agents produced no strike and no back-down in 40 generated crises, so patterns 2, 3 and 5 cannot come from generation. The generated crises are never scenarios.
6. As the student, I want state moves never edited and crises frozen before tag `fp-predict`, with generation calls in the usage ledger, so that all three conditions see identical moves and cost is traceable.
7. As the student, I want each scenario to store a one-line real crisis with its source, kept out of every prompt, and to be described as deliberately diverse, so that the design is anchored to history and honest about selection.
8. As the student, I want each scenario's seed assigned by the stated rule (seeds 1 to 5 in pattern order, else 6 to 10 and so on, first block where each trader has at least one wrong report) with the correctness draw depending on the seed only, so that private information differs and is noisy without depending on resolve or resolution.
9. As the student, I want each trader to get a report on a different state at 70% accuracy, identical across replicates and conditions, with both told the 70% and the 0.5 prior, so that the design is paired and inference is possible.

**Trading and failures**
10. As a trader, I want to see the state moves of turns 1 to t before turn t and no later ones, with every match running 4 turns even if the crisis ended early, so that what is public at each turn is exact (R6).
11. As a quoting trader, I want to post whole-number bid and ask between 85 and 130 with bid below ask and spread at most 4, so that quotes are legal and bounded.
12. As a responding trader, I want to buy 1 at the ask or sell 1 at the bid, and never pass, with a position limit of 2 either way and the closed side shown to both traders, taking the open side when one side is closed, so that every valid quote trades (a pilot in which responders always passed gave every match a P&L of 0) and a closed-side pick or a chosen pass is a rejected order against the responder.
13. As the student, I want the focal trader to quote turns 1 and 3 in replicates 1 and 3 and the rival to quote in replicates 2 and 4, so that quoting order is balanced.
14. As the student, I want a start price of 100, only quotes and trades moving it, and settlement at 130 (conflict), 105 (standoff) and 85 (concession or mutual de-escalation), so that code sets every price.
15. As the student, I want a cut, refused or unreadable reply logged as a parse failure with no second call, a failed quote meaning no trade, and a failed response or rejected order meaning a pass, with parse failures, rejected orders and infrastructure errors recorded separately, so that retries cannot bias results and the failure rule is complete (R2). When a quote fails, the responder has nothing to answer: code records it as an automatic pass (`auto_pass: true`, `action_result` `auto_pass`, no model call, zero tokens, all four reply parts, `p_conflict` null, no failure marker), because the quoter's failure is already recorded and the responder had no control over it. Automatic passes count as valid records in the parse rate (numerator and denominator, as every nonblank action line is counted) and are also reported separately as `auto_pass`. A rejected order still counts as parsed when its reply is readable and well formed. A quote that is a parse failure or a rejected order leaves the responder nothing to act on, so each gives an automatic pass. An infrastructure error on a quote stops the match, so it writes no responder line.
16. As the student, I want infrastructure errors counted as invalid attempted actions in the parse-rate denominator, and an incomplete match to settle, be marked, and stay in the required rows with a without-it variant also reported, so that sensitivity is visible.

**Agents, prompts and logging**
17. As the student, I want one `call_agent` function using claude-haiku-5-5, no temperature, one effort setting and token logging, so that conditions are equal and cost is traceable.
18. As the student, I want every JSON reply to carry `private_thought` (with P(conflict) in a fixed field in every condition), then `opponent_model`, then `strategy`, then `public_action`, so that reasons and predictions come before the action.
19. As the student, I want `strategy` as its own part with `plan`, `changed`, `reason` and `event_turn` in every condition including the baseline and the rival, with `opponent_model` null for both, so that H1 and strategy changes can be read from any trace.
20. As the student, I want the `tom` and `tom-playbook` focal trader to record in `opponent_model` a predicted rival report and a confidence from 0 to 100 on each action, so that code scores the prediction (R4).
21. As the student, I want only the focal prompt to change across conditions (`baseline`; `tom` adds the theory-of-mind instructions; `tom-playbook` adds the frozen playbook) and the rival prompt to be fixed and written in full here, so that a difference comes from one change (R5).
22. As the student, I want a leak check before every call, blocking and logging any prompt that holds the other trader's report, a hidden resolve, a later state move, the resolution or the settlement price, and no real country, leader or event named in any prompt, so that one leak cannot void the inference.
23. As the student, I want a `tests/test_isolation.py` that builds the trader and state-agent prompts at every turn and proves no agent sees another's private state or private thoughts, so that the isolation test passes.
24. As the student, I want one JSONL line per attempted action (8 lines per completed match) with the manual's field names and the numeric outcome on the last line, so that the trace can be audited and graded.
25. As the student, I want the runner to stop before a match that could take the balance below $7.25, resume without redoing complete matches, and never log or store an API key, so that spend stays under the cap and no key reaches history.

**Measurement**
26. As the student, I want the one outcome to be the focal trader's settled P&L per match in price units, so that the protocol's single outcome holds (R3).
27. As the student, I want the `tom` and `tom-playbook` prediction scored as a hit on exact equality with the rival's report, compared with a naive guess computed from the rival's latest quote or trade, so that the scored prediction is about the opponent and graded by code (R4).
28. As the student, I want added rows: Brier score on P(conflict) only, signal separation (how much more often determined states make costly moves), mispricing by signal type, and the always-buy benchmark, so that mechanisms are visible without a second outcome.
29. As the student, I want mispricing computed for turns 2 to 4, labelled by strongest new move, excluding strike and back-down turns and later turns, as the update minus the true shift of the same turn (from non-development crises), pooled by type with sample sizes, so that overreaction is estimated honestly.
30. As the student, I want 95% paired bootstrap intervals grouped by scenario and every headline number taken from `results/summary.csv`, so that results are reproducible and uncertainty is honest.
31. As a grader, I want to clone the repo, run the tests with no API key, and find the line `Focal agent: focal_trader` and the limitations in the README, so that grading is quick.
32. As the student, I want the terms match, turn, action and scenario in code and files, and a crisis never stored as a scenario unless it is one of the five frozen choices, so that the rubric vocabulary holds and development data cannot mix in.

## Implementation Decisions

**Architecture.** One Python package (3.12+). The Anthropic SDK is imported only inside the live-call path, so tests run without it. Each module has a small interface.

**Modules.**
- **Crisis engine**: pure functions. Inputs: both resolves and the per-turn state moves. Outputs: resolution and the turn it occurred. State moves are statement, mobilization, red line, back down, strike.
- **Crisis generator**: one call per state per turn (8 per crisis) through `call_agent`, using the state-agent prompt. Stores the full script. Crisis numbers are sequential and 1 to 10 are flagged development.
- **Pattern classifier**: pure function from a crisis to the patterns it fits: (1) sustained rhetoric, only statements in turns 1 to 3; (2) mobilization, one or more mobilizations, no red line, no back-down, then a strike; (3) red line then retreat, a state sets a red line and backs down in turn 3 or 4, with no strike; (4) prolonged escalation, mobilization or red line in at least 3 turns, no back-down and no strike; (5) early de-escalation, a back-down in turn 2, no strike. Only pattern 5 may show a strike or back-down before turn 3. The classifier reads moves only up to the turn that ends the crisis (the first strike or back-down), so moves generated after it never change a pattern; a crisis that ends in a strike fits pattern 2, not 3 or 4.
- **Scenario freezer** (replaces the selector of crisis numbers): reads `notes/scenario-moves.json`, 4 turns of moves per pattern, written by the student. It refuses a script the engine rejects or that does not fit exactly its own pattern, then freezes the five. The seed rule gives each scenario its seed (seeds 1 to 5 in pattern order, else 6 to 10 and so on, first block where each trader has a wrong report), and the seed alone draws both resolves and both reports. A scenario file holds pattern, seed, real-crisis line with source, both resolves, both reports and who holds which. Frozen before `fp-predict`.
- **Trading engine**: pure functions for quote validation, response application, position limit and closed side, price tracking, and settlement. Positions of the two traders are always opposite.
- **Match runner**: plays one match with an injected agent function (the test seam). Builds prompts, runs the leak check, calls, parses, applies the failure rule, writes the JSONL.
- **Prompt builder**: builds the focal prompt by condition, the rival prompt and the state-agent prompt. Frozen at `fp-predict`.
- **Leak checker**: scans each prompt against the match's private facts before the call.
- **`call_agent`**: the only code that talks to the API. Model claude-haiku-5-5, no temperature, effort `medium` and thinking disabled for every call of every agent and condition (single constants, changeable only before `fp-predict`; setup correction 3). Never retries. Maps a cut, refused or unreadable reply to a parse failure and a crash, service fault or budget stop to an infrastructure error. Reads the key from the environment only. A replay mode serves tests.
- **Budget guard**: starting balance $16.25, running spend from logged tokens at the price read from the Console during the pilot, stops before any match that could take the balance below $7.25.
- **Runner**: 5 scenarios × 4 replicates × 3 conditions, resumable, appends a usage-ledger row per batch.
- **Replay command**: one README command prints a named match in trace order, with each field marked public or private (B4.4).
- **Scorer and analysis**: reads traces only. One README analysis command recreates the summary and the plotted data from the committed traces without model calls; dependencies are declared in the project file. It also writes at least 2 figures to `results/figures/` (B4.3), one showing the outcome of each replicate by scenario and condition. Writes the five required rows plus added rows, and the same rows without incomplete matches. Scoring skips `auto_pass` lines (no model gave a `p_conflict`), and the summary reports their count apart, as well as inside the parse rate.

**Fixed values.** Start price 100. Settlement 130 / 105 / 85. Quote range 85 to 130, spread at most 4, whole numbers. Position limit 2. Report accuracy 70%. Prior 0.5. Turns per match 4. Matches 60. Trader calls 8 per match.

**Reply schema (JSON, key order fixed, all trader agents).**
- `private_thought`: free text plus a fixed numeric field `p_conflict` (0 to 1).
- `opponent_model`: `null` for the baseline focal trader and the rival. For the `tom` and `tom-playbook` focal trader: `predicted_report` ("determined" or "bluffing") and `confidence` (0 to 100).
- `strategy`: a top-level part in every condition and for the rival, with `plan` (text), `changed` (true or false), `reason` (text, empty when not changed) and `event_turn` (the earlier turn of the event that triggered the change, or null).
- `public_action`: a quote (`bid`, `ask`) when quoting; `buy` or `sell` when responding. A reply of `pass` is a readable but illegal move: a rejected order, which counts as a pass. A pass reaches a trace only that way, by the failure rule, or as the automatic pass after a failed quote.

State-agent replies use the same order and the same `private_thought`, `strategy` and `public_action` parts (`opponent_model` null), with `public_action` one of the five state moves.

**Trace format.** One JSONL file per match, stored in a folder named for its condition (`baseline`, `tom` or `tom-playbook`), one line per attempted action: 8 lines for a completed match (4 turns × 2 traders), fewer for an incomplete match. Every line carries these manual fields: `match_id`, `scenario`, `seed`, `replicate`, `turn`, `agent`, `model`, `effort`, `input_tokens`, `output_tokens`, `stop_reason`, `timestamp`, `request_id`. An automatic pass line also carries `auto_pass: true`; no other line has the field. Every line also carries `detail`: what the call's response held besides text (content types and `stop_details`, so a refusal's category is kept); it is empty for an automatic pass and a budget stop. Added fields on each line: `condition`, `role` (quoter or responder), the prompt text, the raw reply, the parsed reply, the action result (`valid`, `parse_failure`, `rejected_order` or `infrastructure_error`), and price and positions after the action. The last line of the file also carries the numeric `outcome` (the focal trader's settled P&L, the manual's field name) and `focal_pnl`, `settlement_price`, `resolution`, `complete` and `always_buy_pnl`. (Assumption: the manual's "numeric outcome on the last line" is read as extra fields on the final action line, so the line count stays 8.) Generation calls for crises are logged with the same field names in their own JSONL.

**Rival trader prompt (fixed, identical in all three conditions; R5).** Text below is the full prompt. Items in braces are filled by code. It never contains the focal trader's report, the playbook, any hidden resolve, a later state move, the resolution or a settlement price. The two TASK blocks are chosen by whether the rival quotes or responds that turn.

```
You are rival_trader, one of two traders in an oil futures market. Two fictional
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

YOUR TASK THIS TURN
[QUOTER] Post a quote: a bid and an ask that follow the rules above.
[RESPONDER] The other trader quoted bid {bid} and ask {ask}. {closed_side_notice}
Choose buy or sell.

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
whose value is the word "buy" or "sell". Reply with the JSON object and nothing else.
```

**State-agent prompt.** Own resolve; the five moves and their costs; the preference text (both most want the other to back down; determined prefers conflict to backing down; bluffing prefers the reverse; backing down after one's own red line costs extra; mobilizing costs resources; weigh the chance of a concession against the cost of escalating); public history so far; the reply format above. No payoff numbers. No domestic politics, alliances or economy. No real names.

**Focal prompt by condition.** `baseline`: the rival prompt's sections with the focal trader's own report, `"opponent_model": null`, and no guidance on other agents. `tom`: `baseline` plus an instruction to model each state's resolve and the rival's likely report, update each turn, and fill `opponent_model`. `tom-playbook`: `tom` plus the frozen playbook text, loaded by code unchanged.

**Scoring decisions.**
- Naive guess: from the rival's latest quote or trade, passes skipped. Midpoint up or a buy means determined. Otherwise, and with nothing to compare, bluffing. A quote with a closed side compares only the open side.
- Mispricing: signal type is the strongest new move (statement, then mobilization, then red line, a labelling order only). It is an estimate of overreaction.
- Always-buy benchmark: buys 1 at each valid, executable ask the rival posted. It diagnoses long bias, and prices are not changed because it does well.
- Five required rows of `results/summary.csv`: (1) focal P&L per match by condition with paired intervals and condition differences; (2) Brier score of P(conflict); (3) ToM hit rate against the naive guess; (4) mispricing by signal type; (5) signal separation. Added rows: always-buy benchmark, parse rates and the without-incomplete-match variants.

**Git and process.** Tag `fp-prd` before the first commit under `src/`. Tag `fp-predict` after prompts, playbook and scenarios are frozen and the numeric predictions are written. Tag `fp-final` for submission. Never edit files under `transcripts/`. Never play a match inside a Claude Code session.

## Testing Decisions

**What a good test is.** It exercises external behavior through the public interface and survives a refactor. Given a scenario, a condition and scripted replies, it checks the trace, the P&L and the summary rows. It does not assert helper names or prompt wording beyond the leak and isolation facts. Tests use fake or recorded replies, need no API key and run on a fresh clone.

**Seams.** (1) The match runner with an injected agent function, so the engines are tested independently of model calls. Whole matches are played on scripted replies and the JSONL is read back. (2) The analysis entry point, which reads a folder of traces and returns the summary rows. Pure engines (crisis resolution, quote validation, settlement, pattern classifier, naive guess) get table-driven tests where a table is clearest.

**Required tests.**
- `tests/test_isolation.py`: at every turn, builds the prompts of both traders and of both state agents and asserts that none holds another agent's report, resolve or private thought, a later state move, the resolution or a settlement price. It also asserts that the leak checker blocks a deliberately leaked prompt.
- Crisis resolution cases, including strike with simultaneous back-down, double back-down, and the turn-4 default.
- Quote validation, position limit and closed side, rejected order as pass (a closed side, or a chosen pass), the open side forced when one is closed, positions always opposite, settlement and P&L sign, quoting order by replicate.
- Failure rule: each failure kind gives the stated action and record, exactly one call per action, and the parse-rate denominator; an incomplete match settles, is marked, and appears in both result variants.
- Trace format: a completed match has 8 JSONL lines, every line has all the manual field names, and the last line carries the numeric outcome; reply key order is `private_thought`, `opponent_model`, `strategy`, `public_action`; `strategy` is present with `plan`, `changed`, `reason` and `event_turn` for baseline and rival, and `opponent_model` is null for both.
- Each match has 4 turns even when the crisis ends in turn 1. The rival prompt is byte-identical across conditions, and the focal prompts differ only as the conditions specify.
- Seed rule, scenario selection (development excluded, lowest-numbered, unique), pattern classifier, no real names in prompts.
- Naive guess, mispricing (turn range, exclusions, pooling, true shift from non-development crises only), always-buy benchmark, bootstrap grouped by scenario and reproducible.
- Budget guard stops before the $7.25 line and resume skips complete matches. No key-shaped string appears in any trace or log.

**Prior art.** None yet in this repo (no code under `src/` or `tests/`). The tdd skill applies, and the only mocked boundary is the API call.

- Carried forward: the match runner (#4) does not wire in the budget guard. The batch runner (#6) checks the guard before every match and marks a budget stop as an infrastructure error on an incomplete match. The crisis generator (#5) stores a state agent's `private_thought`, `strategy` and raw reply only in its generation JSONL, never in a scenario file or any other public scenario data.

## Out of Scope

- Domestic politics, alliances and the economy in the state model.
- Any model family other than Haiku 5.5, including the bonus repeat with a stronger model.
- Any price model beyond quotes and trades, order books, more than 1 lot, more than two traders.
- Retrying failed calls.
- A UI or deployment.
- Writing the proposal, the playbook, the numeric predictions, the "my words" lines of the decision log, the brief or the poster prose. These are the student's work.
- Playing or simulating a match inside a Claude Code session.
- Changing prompts, the playbook, the prompt builder or the scenarios after `fp-predict`.
- Claims about real markets beyond these scenarios.

## Further Notes

- Deadline: tag `fp-final` on GitHub by 2026-12-15, 6:30 pm Eastern.
- Budget: 60 matches are 480 trader calls. Crisis generation is 8 calls per crisis. The estimate in the budget plan is $1.13 to $3.39 in total, with measured cost to be added after the pilot. The pilot (3 matches plus 10 baseline) sets the cost per match. Multiply the dearest by 60 and keep a 20% reserve, shortening prompts only before `fp-predict`. Never add credit.
- Limitations to disclose: fictional states, simple price model, one model family; deliberately selected scenarios whose public moves partly fix resolution; 5 report draws per trader, constrained to include a wrong one; intervals apply to these scenarios only; mispricing mixes in private reports and trades; mobilization is informative partly by design; small samples per signal type; the 70% and the prices are assumptions; spread wider than real; the always-buy benchmark reuses quotes made against another opponent.
- Student-owned open items: five real crises with sources (candidates, unverified: 2011-12 Hormuz closure threats, Iraq's invasion of Kuwait, the tanker war, January 2020 US-Iran); the playbook with at least 8 entries committed before its sentences appear in a session; numeric predictions before `fp-predict`.
- Terms follow `CONTEXT.md`. The focal trader and rival trader are not called Trader A or B.
- No issue tracker is configured, so the spec lives in this file only.
