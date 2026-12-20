# Crisis Signals and Oil Trading

**Do AI traders price geopolitical signals by how informative they are, or by how alarming they sound?**

Two AI agents trade oil futures while two fictional states escalate or back down over a strait. I tested three versions of one trader over 60 matches. **My changes did not clearly improve it, and on these five crises, simply buying every time earned more on average than any version.**

By Faisal Syed, December 2026. This began as my final project for IPHS 400 at Kenyon College. I designed the experiment and directed AI coding agents that helped write the code ([details](#how-ai-was-used)).

![How a batch runs, from scenarios to results](results/figures/architecture.png)

## The idea

Costly-signaling theory says cheap threats carry little information and costly actions, such as mobilizing troops, carry a lot. Markets are often accused of getting this backwards. I wanted to see whether AI traders make the same mistake, and whether international relations knowledge helps.

## How it works

- **Crises:** five scripted scenarios, each modeled on a [real crisis](notes/real-crises.md), such as the Strait of Hormuz in 2018. Real names are never shown to the agents.
- **Market:** over four turns, the traders take turns quoting a bid and ask. The other trader must buy or sell one lot, up to a limit of two lots either way.
- **Private information:** each trader gets an intelligence report on one state that is right 70% of the time.
- **Settlement:** oil starts at 100 and settles at 130 for conflict, 105 for a standoff and 85 if a side backs down.
- **Scoring:** code decides every outcome, trade and score. No AI model judges anything.

| Version | What the test trader gets |
|---|---|
| `baseline` | The rules and its own report |
| `tom` | Also asked to predict its rival's report ("theory of mind") |
| `tom-playbook` | Also given my [nine-rule trading playbook](docs/domain-playbook.md) |

The rival is the same baseline agent throughout. Each version played the same five scenarios four times.

## Results

Average profit per match in price units, with 95% bootstrap intervals:

| | Trader | Always buying | Difference |
|---|---|---|---|
| `baseline` | -9.55 [-18.85, 0.20] | 8.20 | **-17.75 [-28.15, -6.80]** |
| `tom` | -1.20 [-11.95, 8.35] | 10.35 | **-11.55 [-21.75, -2.65]** |
| `tom-playbook` | 2.40 [-4.85, 10.00] | 9.90 | -7.50 [-15.85, 0.40] |

Bold marks intervals that exclude zero. The gains between versions do not exclude it: +8.35 [-2.40, 19.15] for `tom` over `baseline`, and +3.60 [-9.55, 16.35] for `tom-playbook` over `tom`.

**These intervals cover luck between repeat runs of the same five crises, not the choice of crises.** When I resample the crises too, every comparison includes zero, even the bold ones. Buying won by a wide margin in the two crises that ended in conflict, and lost to all three versions in the two where a side backed down (`tools/across_scenarios.py`).

![Average profit by version, with 95% intervals](results/figures/mean_pnl_by_condition.png)

## What I predicted

I fixed [five predictions](notes/predictions.md) before running the matches.

| Prediction | Result |
|---|---|
| 1. `tom` beats `baseline` by at least 2 | **Inconclusive:** +8.35, but the interval includes zero |
| 2. The playbook adds at least 3 more | **Inconclusive:** +3.60, but the interval includes zero |
| 3. `tom` reads its rival at least 10 points better than a simple rule | **Wrong:** it was right 41 of 77 times, against 47 of 77 for the rule |
| 4. `baseline` moves its conflict estimate over 5 points on mere statements | **Held:** 8.0 points on average, though the moves went both ways (4 up, 6 down) |
| 5. The playbook helps most when there is only rhetoric | **Wrong:** it did 2.25 worse there, and helped most before a strike (+21.75) |

## What failed, and what I would change

1. **The payoffs rewarded buying.** From a price of 100, conflict adds 30 and backing down takes off only 15. I worried about this early and added the always-buy benchmark to check. It showed that profit alone was a poor measure of skill here. I would balance the payoffs.
2. **The signals may not have carried information.** I first had AI agents play the states. Of 40 trial crises, 18 failed, and no state struck or backed down in the other 22, so I scripted the moves myself. That cut the link between a state's moves and its hidden intent, which is the link the theory depends on. This is the biggest limit on what the project can say.
3. **The model refused some calls.** 34 of 480 actions (7%) failed this way: 18 in `baseline` matches, 7 in `tom` and 9 in `tom-playbook`. That may explain part of the baseline's losses.
4. **Forced trades hid intent.** In a pilot, traders always passed, so I required a buy or sell. A trader at its limit sometimes had to make a trade it had just argued against.
5. **Five scenarios is a small sample.** Two ended in conflict, which drives much of the result. More crises would tell me far more than more repeat runs.

This is a test of how AI agents read signals in a simplified market. It is not a trading strategy or a forecast of oil prices.

## Run it

You need [uv](https://docs.astral.sh/uv/). None of this needs an API key.

```bash
uv sync
uv run pytest                               # run the tests
uv run python -m crisis_oil.analyze         # rebuild the results from the saved matches
uv run python tools/check_predictions.py    # check the five predictions
uv run python tools/across_scenarios.py     # test how far the results reach beyond these crises
uv run python -m crisis_oil.replay mobilization-then-strike-baseline-r2   # replay one match
```

## Where things are

| Path | Contents |
|---|---|
| `src/crisis_oil/` | Crisis rules (`crisis.py`), market (`trading.py`), matches (`match.py`), prompts and analysis |
| `tests/` | Tests, which use fake or recorded replies |
| `scenarios/`, `matches/` | The five scenarios, and a full record of all 60 matches |
| `crises/` | The 40 trial crises, used to estimate how informative each signal was |
| `results/` | [Summary table](results/summary.csv) and figures |
| `docs/` | [Project brief](docs/brief.pdf), playbook and design document |
| `notes/` | Predictions, real-crisis sources and my [decision log](notes/decision-log.md) |

This is a cleaned copy of the course repository. Session transcripts, instructor feedback and course materials are left out, so some notes mention files that are not here.

## How AI was used

- **My work:** the research question, market rules, playbook, scenarios, predictions and interpretation. The decision log shows where I overruled the AI.
- **Claude Sonnet 5.5, in Claude Code:** helped with the design document, and wrote code, tests and analysis under my direction.
- **Claude Opus 5.5:** code review, poster layout, and help preparing this README and public copy.
- **Claude Haiku 5.5:** played the two traders.
