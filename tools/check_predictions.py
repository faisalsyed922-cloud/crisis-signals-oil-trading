"""Check all five predictions in notes/predictions.md against the committed traces.

Run from the repo root: uv run python tools/check_predictions.py
Makes no model call and needs no API key.
"""
import csv
from statistics import fmean

from crisis_oil.analyze import CONDITIONS, load_matches, load_scenarios, update_observations

rows = {r["row"]: r for r in csv.DictReader(open("results/summary.csv"))}


def show(row):
    r = rows[row]
    print(f"   {row}: {float(r['estimate']):+.3f} [{float(r['ci_low']):+.3f}, {float(r['ci_high']):+.3f}]")


print("1. tom earns at least 2 more than baseline")
show("tom minus baseline")
print("2. tom-playbook earns at least 3 more than tom")
show("tom-playbook minus tom")
print("3. tom predicts the rival's report at least 0.10 better than the naive guess")
show("hit rate tom minus naive")

matches, scenarios = load_matches("matches"), load_scenarios("scenarios")
name = "sustained-rhetoric"
print("4. baseline's mean absolute change in P(conflict) after statements, sustained rhetoric, over 5 points")
for condition in CONDITIONS:
    changes = [100 * change for m in matches if m.condition == condition and m.scenario == name
               for _, kind, change in update_observations(m, scenarios[name]) if kind == "statement"]
    print(f"   {condition}: {fmean(map(abs, changes)):.1f} points (mean with sign {fmean(changes):+.1f}, n={len(changes)})")

print("5. the playbook's largest P&L gain over tom is in sustained rhetoric")
points = list(csv.DictReader(open("results/figures/replicate_outcomes.csv")))
for scenario in sorted(scenarios):
    means = [fmean(float(p["outcome"]) for p in points
                   if p["scenario"] == scenario and p["condition"] == c) for c in ("tom-playbook", "tom")]
    print(f"   {scenario}: {means[0] - means[1]:+.2f}")
