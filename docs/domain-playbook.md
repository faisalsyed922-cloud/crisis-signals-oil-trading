# Domain playbook: Crisis Signals and Oil Trading

## PB-01 Cheap talk

- Type: heuristic
- Statement: if a state makes a public statement without mobilizing or establishing a red line, the statement alone should not change the trader's P(conflict) by more than 5 percentage points.
- Why it matters: just because a state threatens another state doesn't necessarily mean it is willing to follow through. Governments can use aggressive rhetoric to pressure their opponents without committing themselves to conflict. A trader who overreacts to these statements could end up buying oil at a price that doesn't reflect the actual likelihood of conflict.
- Where I learned it: my International Relations course at Kenyon and my Middle East policy research internship in Secretary Wolfowitz's office. The 5 percentage point threshold is my own assumption for this experiment.
- Tested by (measure and scenario): signal mispricing in the sustained rhetoric scenario.
- In the engine:
- Agent exchange:

## PB-02 Military mobilization

- Type: heuristic
- Statement: if a state mobilizes for the first time without any opposing signals of de-escalation, increase P(conflict) by at least 8 percentage points, without exceeding a probability of 1. This is greater than the 5 percentage point cap on ordinary public statements. Repeated mobilizations should not automatically produce the same increase.
- Why it matters: unlike making a public statement, mobilizing requires a government to commit actual resources. This makes mobilization potentially more informative about a state's resolve. However, a bluffing state may still mobilize if it believes doing so will cause the other state to back down. The trader needs to recognize the significance of mobilization without assuming that conflict is inevitable.
- Where I learned it: my International Relations course at Kenyon, particularly through studying costly signaling and the security dilemma. The 8 percentage point threshold is my own assumption for this experiment.
- Tested by (measure and scenario): signal mispricing in the mobilization followed by strike scenario.
- In the engine:
- Agent exchange:

## PB-03 Red lines and credibility

- Type: heuristic
- Statement: if a state establishes a public red line and the opposing state subsequently challenges it by mobilizing or establishing its own red line, increase P(conflict) by at least 5 percentage points, without exceeding a probability of 1, unless other information suggests de-escalation. Do not automatically give a red line more weight than military mobilization.
- Why it matters: once a government publicly establishes a red line, backing down can damage its credibility. This gives the government another reason not to concede. However, if the costs of conflict outweigh the costs of damaging its credibility, the government may still choose to back down. A trader should account for both possibilities.
- Where I learned it: my Middle East policy research internship in Secretary Wolfowitz's office and my International Relations course at Kenyon, particularly the importance of credibility and deterrence. The 5 percentage point threshold is my own assumption for this experiment.
- Tested by (measure and scenario): signal mispricing in the red line followed by retreat scenario.
- In the engine:
- Agent exchange:

## PB-04 Recognizing when a crisis ends

- Type: edge case
- Statement: if either state strikes, P(conflict) should be set to 1. If one or both states back down without a strike occurring in the same turn, P(conflict) should be set to 0. If a strike and a back-down occur simultaneously, the strike takes priority. Both a concession and mutual de-escalation settle at 85.
- Why it matters: once the resolution of the crisis is established, there is no reason for the trader to continue speculating about whether conflict will occur. Additionally, both states backing down should be viewed as de-escalation, even if neither state necessarily achieves a political victory. From an oil market perspective, the immediate risk of a supply disruption has decreased.
- Where I learned it: my Middle East policy research background and my Probability and Statistics coursework at Kenyon, applied to the rules of this experiment.
- Tested by (measure and scenario): the Brier score on P(conflict) in the early de-escalation scenario.
- In the engine: tests/test_crisis.py::test_pb04_strike_beats_simultaneous_back_down; tests/test_crisis.py::test_pb04_both_back_down_same_turn_is_mutual_de_escalation_settling_at_85
- Agent exchange: Grill session 0c5ac96b, Q3, DIALOGUE.md entry [9]: the agent initially proposed that both states backing down should result in a standoff. I disagreed because neither state winning does not necessarily mean that the threat of conflict remains. We changed mutual de-escalation to settle at 85 rather than 105.

## PB-05 Understanding the other trader

- Type: heuristic
- Statement: if the rival buys or increases its comparable quote price, consider it evidence that its report may say determined. If the rival sells or decreases its comparable quote price, consider it evidence that its report may say bluffing. Do not base the prediction solely on whether the rival quotes above or below 100.
- Why it matters: just because a trader quotes above 100 doesn't necessarily mean it has bullish private information. Its quote could be influenced by public information, its current position, or the settlement prices. Looking at changes in its behavior while considering these other factors could give the focal trader a better understanding of what the rival actually knows.
- Where I learned it: my interest in investing and my Probability and Statistics coursework at Kenyon, particularly the importance of accounting for bias when interpreting information.
- Tested by (measure and scenario): rival-report prediction accuracy compared to the naive benchmark in the prolonged escalation scenario.
- In the engine:
- Agent exchange: Grill session 0c5ac96b, Q7, DIALOGUE.md entry [17]: the agent suggested that the naive guess should predict determined whenever the rival quoted a midpoint above 100. I pointed out that two of the three settlement prices are above 100, meaning a higher quote could simply reflect the structure of the experiment. We changed the rule to focus on the direction of the rival's actions.

## PB-06 Position limits and closed quotes

- Type: edge case
- Statement: if a trader reaches a position of +2 or -2 lots, it cannot make a trade that increases its exposure beyond that limit. If the responder selects a closed side, the order is rejected and no trade occurs. When interpreting a quote with a closed side, only use the executable price and compare it to the same side of the previous quote if that side was also executable.
- Why it matters: a trader has less of a reason to accurately price something that cannot be traded. Including a closed-side price when trying to understand the rival's beliefs could therefore lead to an inaccurate prediction of its private report.
- Where I learned it: my interest in investing and risk management, applied to the trading rules established for this experiment.
- Tested by (measure and scenario): rejected-order counts and rival-report prediction accuracy in the prolonged escalation scenario.
- In the engine: tests/test_trading.py::test_pb06_closed_side_pick_is_rejected_order_with_no_trade_or_state_change; tests/test_trading.py::test_pb06_naive_guess_compares_only_the_executable_side_of_a_closed_quote
- Agent exchange: Grill session 0c5ac96b, Q9, DIALOGUE.md entry [21]: the agent suggested keeping two-sided quotes even when one side could not be executed. I agreed but added that closed-side prices should not be used to interpret the trader's beliefs because there is no direct financial consequence to quoting inaccurately on that side.

## PB-07 Expected value

- Type: rule
- Statement: calculate the expected settlement price using 130 × P(conflict) + 105 × P(standoff) + 85 × P(concession or mutual de-escalation). These probabilities must add up to 1. Buy if the executable ask is below the expected settlement price, sell if the executable bid is above it, and pass if neither condition is met. Position limits still apply.
- Why it matters: the objective of the trader is to make money, not simply to correctly predict whether conflict will occur. A trader could correctly recognize that conflict is becoming more likely but still lose money by buying at too high of a price. Using expected value allows the trader to account for both the likelihood of each resolution and its financial consequences.
- Where I learned it: my Probability and Statistics coursework at Kenyon, specifically the concept of expected value, and my interest in applying mathematics to investing.
- Tested by (measure and scenario): settled P&L compared to the always-buy benchmark in the sustained rhetoric scenario.
- In the engine:
- Agent exchange: Grill session 0c5ac96b, Q5, DIALOGUE.md entry [13]: I brought up the possibility that the settlement prices could reward a trader for consistently buying rather than accurately interpreting geopolitical signals. We added the always-buy benchmark to help determine whether this is happening.

## PB-08 Accounting for incorrect intelligence

- Type: rule
- Statement: before accounting for public moves, if a trader's private report says determined, assign a 70% probability that the state is determined. If the report says bluffing, assign a 30% probability that the state is determined. Update these probabilities as new information becomes available.
- Why it matters: although intelligence reports provide information that the other trader does not have, they are not always correct. A trader who places too much confidence in its initial report may ignore public moves that suggest otherwise. I want the trader to be capable of recognizing when new information challenges its original understanding of the crisis.
- Where I learned it: my Probability and Statistics coursework at Kenyon, particularly Bayes' theorem and conditional probability.
- Tested by (measure and scenario): the Brier score on P(conflict) in the mobilization followed by strike scenario, with particular attention to incorrect intelligence if present.
- In the engine:
- Agent exchange:

## PB-09 Unresolved crises

- Type: edge case
- Statement: if neither state strikes nor backs down by the end of turn 4, the crisis should only result in conflict if both states are determined and both have mobilized at least once. Otherwise, the crisis should result in a standoff.
- Why it matters: just because two states are unwilling to back down doesn't necessarily mean they will go to war. Governments can remain in prolonged standoffs because they recognize the costs associated with initiating a conflict. I don't want a crisis consisting entirely of political rhetoric to automatically result in conflict simply because both states are determined.
- Where I learned it: my International Relations course at Kenyon, particularly through studying deterrence and the costs of conflict, as well as my Middle East policy research background.
- Tested by (measure and scenario): the Brier score on P(conflict) in the sustained rhetoric and prolonged escalation scenarios.
- In the engine: tests/test_crisis.py::test_pb09_turn_4_default_resolution_table
- Agent exchange: Grill session 0c5ac96b, Q3, DIALOGUE.md entry [9]: the agent initially proposed that any unresolved crisis between two determined states should result in conflict. I disagreed because two determined states could remain in a standoff without necessarily going to war. We changed the rule to require both states to have mobilized.

