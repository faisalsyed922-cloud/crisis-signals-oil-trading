"""How far do the results reach beyond these five scenarios?

The main intervals resample repeat runs inside each scenario, so they treat the five scenarios
as fixed. This script also resamples the scenarios themselves, which asks what might happen
with a different set of crises. With only five, the answer is rough.

Run from the repo root: uv run python tools/across_scenarios.py
Makes no model call and needs no API key.
"""
import random
from statistics import fmean

from crisis_oil.analyze import CONDITIONS, load_matches

SAMPLES = 20_000

matches = load_matches("matches")
pnl = {(m.condition, m.scenario, m.replicate): m.outcome for m in matches}
always_buy = {(m.condition, m.scenario, m.replicate): float(m.final["always_buy_pnl"]) for m in matches}
runs = {}
for m in matches:
    runs.setdefault(m.scenario, set()).add(m.replicate)


def bootstrap(groups, across):
    rng = random.Random(1)
    means = sorted(
        fmean(rng.choice(g) for g in (rng.choices(groups, k=len(groups)) if across else groups) for _ in g)
        for _ in range(SAMPLES))
    return means[int(SAMPLES * 0.025)], means[int(SAMPLES * 0.975) - 1]


def report(name, difference):
    groups = [[difference(s, r) for r in sorted(runs[s])] for s in sorted(runs)]
    (a, b), (c, d) = bootstrap(groups, False), bootstrap(groups, True)
    print(f"{name}: {fmean(v for g in groups for v in g):+.2f}  "
          f"these scenarios [{a:+.2f}, {b:+.2f}]  new scenarios [{c:+.2f}, {d:+.2f}]")
    print("   by scenario: " + ", ".join(f"{s} {fmean(g):+.1f}" for s, g in zip(sorted(runs), groups)))


report("tom minus baseline", lambda s, r: pnl["tom", s, r] - pnl["baseline", s, r])
report("tom-playbook minus tom", lambda s, r: pnl["tom-playbook", s, r] - pnl["tom", s, r])
for c in CONDITIONS:
    report(f"{c} minus always-buy", lambda s, r, c=c: pnl[c, s, r] - always_buy[c, s, r])
