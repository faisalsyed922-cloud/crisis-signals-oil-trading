# Model plan

| Stage | Model | Effort | Reason |
|---|---|---|---|
| Setup | claude-sonnet-5-5 | medium | Short files that I review before they are written. |
| Grill and PRD | claude-sonnet-5-5 | medium | I supply the domain facts and decide each question. |
| Ticket build (/tdd) | claude-sonnet-5-5 | medium | Small tasks, each checked by a test. |
| Code review | claude-sonnet-5-5 | medium | I answer each finding myself. |
| Analysis and submission | claude-sonnet-5-5 | medium | Scripts compute the numbers, and I check them against the traces. |
| Player agents (traders and state agents) | claude-haiku-5-5 | medium, thinking disabled | Same settings in all three conditions, through one `call_agent`. With default thinking the API refused most calls (category `reasoning_extraction`); in the rate probe thinking disabled refused least, and with the `evidence` field it refused 0 of 40 calls. See setup-corrections entry 3. |

Note: /code-review runs its two reviewer subagents (Standards and Spec) on claude-opus-5-5, not on the session model. The transcripts of session 41ea3474 show it: the reviewer subagent files hold claude-opus-5-5 entries, and each review session's ledger row mentions them in the notes column.

The player agents in the matches are not Claude Code sessions. They use claude-haiku-5-5 through the API, with effort medium and thinking disabled in all three conditions.
