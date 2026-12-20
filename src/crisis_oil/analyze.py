"""The analysis: reads the committed match traces and writes results/summary.csv and figures.

It reads only `matches/baseline`, `matches/tom` and `matches/tom-playbook` (never the pilot),
plus two frozen inputs the traces do not hold: the five scenario files (the rival's report,
the moves) and the non-development crises (the true shift and the signal separation). It
never calls a model. Every number it prints or plots is a row of summary.csv.
"""

import argparse
import csv
import json
import random
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from statistics import fmean

from crisis_oil.crisis import early_ending, resolve_crisis
from crisis_oil.trace import CONDITIONS
from crisis_oil.trading import Turn, naive_guess, play_turns

COLUMNS = ("row", "n", "count", "estimate", "ci_low", "ci_high", "excludes_zero",
           "failed_actions", "notes")
NA = "N/A"
COMPARISONS = tuple(zip(CONDITIONS[1:], CONDITIONS))  # (tom, baseline), (tom-playbook, tom)
BOOTSTRAP_SAMPLES = 10_000
BOOTSTRAP_SEED = 400


def interval(groups):
    """The measurement protocol's 95% percentile bootstrap: one group per scenario, resampled
    with replacement within itself, `random.Random(400)`, 10,000 samples. Returns
    (n, mean, low, high); the same arithmetic as the class repo's tools/fp_intervals.py."""
    values = [value for group in groups for value in group]
    if not values:
        return 0, None, None, None
    rng = random.Random(BOOTSTRAP_SEED)
    means = sorted(
        fmean(group[int(rng.random() * len(group))] for group in groups for _ in group)
        for _ in range(BOOTSTRAP_SAMPLES)
    )
    return len(values), fmean(values), means[249], means[BOOTSTRAP_SAMPLES - 251]


@dataclass
class Match:
    condition: str
    scenario: str
    seed: int
    replicate: int
    lines: list

    @property
    def final(self):
        return self.lines[-1]

    @property
    def key(self):
        return (self.scenario, self.seed, self.replicate)

    @property
    def complete(self):
        return bool(self.final.get("complete"))

    @property
    def outcome(self):
        return float(self.final["outcome"])


def load_matches(matches_root):
    """Every match of the three required conditions, and nothing else under matches/."""
    matches = []
    for condition in CONDITIONS:
        for path in sorted((Path(matches_root) / condition).glob("*.jsonl")):
            lines = [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
            first = lines[0]
            matches.append(Match(condition, first["scenario"], first["seed"],
                                 first["replicate"], lines))
    return matches


def _row(name, *, n, count="", estimate=NA, low=NA, high=NA, excludes_zero=NA,
         failed_actions="", notes=""):
    return {"row": name, "n": n, "count": count, "estimate": estimate, "ci_low": low,
            "ci_high": high, "excludes_zero": excludes_zero,
            "failed_actions": failed_actions, "notes": notes}


def _interval_row(name, groups, *, comparison=False, **extra):
    n, mean, low, high = interval(list(groups.values()))
    if n == 0:
        return _row(name, n=0, **extra)
    excludes = NA
    if comparison:
        excludes = "yes" if low > 0 or high < 0 else "no"
    return _row(name, n=n, estimate=mean, low=low, high=high, excludes_zero=excludes, **extra)


def outcome_rows(matches, suffix=""):
    """The five protocol rows: three conditions and two paired comparisons."""
    by_condition = {c: {m.key: m.outcome for m in matches if m.condition == c}
                    for c in CONDITIONS}
    rows = []
    for condition in CONDITIONS:
        rows.append(_interval_row(condition + suffix, _by_scenario(by_condition[condition])))
    for left, right in COMPARISONS:
        shared = by_condition[left].keys() & by_condition[right].keys()
        diffs = {k: by_condition[left][k] - by_condition[right][k] for k in shared}
        rows.append(_interval_row(f"{left} minus {right}{suffix}", _by_scenario(diffs),
                                  comparison=True))
    return rows


def _by_scenario(values):
    groups = defaultdict(list)
    for key in sorted(values):
        groups[key[0]].append(values[key])
    return groups


VALID_RESULTS = ("valid", "rejected_order", "auto_pass")


def _lines(matches, condition=None):
    return [line for m in matches if condition in (None, m.condition) for line in m.lines]


def _failed(line):
    return line["action_result"] not in VALID_RESULTS


def _rate_row(name, lines, failed_actions=""):
    count = sum(not _failed(line) for line in lines)
    return _row(name, n=len(lines), count=count,
                estimate=count / len(lines) if lines else NA, failed_actions=failed_actions)


def action_rows(matches, suffix=""):
    """Parse rate (valid records over all nonblank action lines), failed actions per batch,
    and the counts of rejected orders, infrastructure errors and automatic passes."""
    everything = _lines(matches)
    rows = [_rate_row("parse rate" + suffix, everything, sum(map(_failed, everything)))]
    for condition in CONDITIONS:
        lines = _lines(matches, condition)
        rows.append(_rate_row(f"parse rate {condition}{suffix}", lines,
                              sum(map(_failed, lines))))
        for label, result in (("rejected orders", "rejected_order"),
                              ("infrastructure errors", "infrastructure_error"),
                              ("auto_pass", "auto_pass")):
            count = sum(line["action_result"] == result for line in lines)
            rows.append(_row(f"{label} {condition}{suffix}", n=len(lines), count=count))
    return rows


def focal_p_conflict(match):
    """{turn: P(conflict)} from the focal trader's valid, model-given replies. An automatic
    pass and a failed action have no p_conflict and are skipped."""
    found = {}
    for line in match.lines:
        if line["agent"] != "focal_trader" or line.get("auto_pass") or _failed(line):
            continue
        p = (line["parsed_reply"] or {}).get("private_thought", {}).get("p_conflict")
        if isinstance(p, (int, float)) and not isinstance(p, bool):
            found[line["turn"]] = float(p)
    return found


def brier_rows(matches, suffix=""):
    """Brier score of the focal trader's P(conflict) against the crisis's resolution (1 for
    conflict, else 0), one value per reply, bootstrapped by scenario. P(conflict) only."""
    rows = []
    for condition in CONDITIONS:
        groups = defaultdict(list)
        for m in sorted((m for m in matches if m.condition == condition), key=lambda m: m.key):
            happened = 1.0 if m.final["resolution"] == "conflict" else 0.0
            groups[m.scenario] += [(p - happened) ** 2
                                   for p in focal_p_conflict(m).values()]
        rows.append(_interval_row(f"brier {condition}{suffix}", groups))
    return rows


TOM_CONDITIONS = ("tom", "tom-playbook")
REPORTS = ("determined", "bluffing")


def load_scenarios(scenario_dir):
    return {r["name"]: r for r in (json.loads(p.read_text())
                                   for p in sorted(Path(scenario_dir).glob("*.json")))}


def _public(line):
    return (line["parsed_reply"] or {}).get("public_action") or {}


def _turns_before(match, turn_number):
    """The completed Turns before `turn_number`, as the match runner played them: a quote
    that was not valid is no quote, and a response that was not readable is a pass."""
    turns = []
    for number in range(1, turn_number):
        lines = [x for x in match.lines if x["turn"] == number]
        quote = next((x for x in lines if x["role"] == "quoter"), None)
        answer = next((x for x in lines if x["role"] == "responder"), None)
        if quote is None:
            break
        side = "focal" if quote["agent"] == "focal_trader" else "rival"
        bid = ask = None
        if quote["action_result"] == "valid":
            bid, ask = _public(quote).get("bid"), _public(quote).get("ask")
        response = "pass"
        if answer and answer["action_result"] in ("valid", "rejected_order"):
            response = _public(answer).get("action", "pass")
        turns.append(Turn(side, bid, ask, response))
    return turns


def naive_before(match, line, resolution):
    """The naive guess for a focal reply: from what the focal trader could see before it
    acted, i.e. the turns already played and, when it responds, the rival's current quote."""
    turns = _turns_before(match, line["turn"])
    if line["role"] == "responder":
        quote = next(x for x in match.lines
                     if x["turn"] == line["turn"] and x["role"] == "quoter")
        if quote["action_result"] == "valid":
            turns.append(Turn("rival", _public(quote)["bid"], _public(quote)["ask"], "pass"))
    return naive_guess(play_turns(resolution, turns, complete=False).records)


def _predicted(line):
    model = (line["parsed_reply"] or {}).get("opponent_model")
    value = model.get("predicted_report") if isinstance(model, dict) else None
    return value if value in REPORTS else None


def hit_rows(matches, scenarios, suffix=""):
    """ToM prediction of the rival's report (exact equality) against the naive guess, on the
    same eligible focal replies. A reply with no readable guess is a miss; an automatic pass
    or an infrastructure error has no reply to score and is counted as unscorable."""
    rows = []
    for condition in TOM_CONDITIONS:
        model_hits, naive_hits, edge = defaultdict(list), defaultdict(list), defaultdict(list)
        unscorable = 0
        for m in sorted((m for m in matches if m.condition == condition), key=lambda m: m.key):
            scenario = scenarios[m.scenario]
            truth = scenario["reports"]["rival_trader"]["value"]
            resolution = resolve_crisis(tuple(scenario["resolves"]),
                                        [tuple(x) for x in scenario["moves"]])
            for line in m.lines:
                if line["agent"] != "focal_trader":
                    continue
                if line.get("auto_pass") or line["action_result"] == "infrastructure_error":
                    unscorable += 1
                    continue
                hit = float(_predicted(line) == truth)
                naive = float(naive_before(m, line, resolution) == truth)
                model_hits[m.scenario].append(hit)
                naive_hits[m.scenario].append(naive)
                edge[m.scenario].append(hit - naive)
        note = f"unscorable {unscorable}"
        count = lambda g: int(sum(sum(v) for v in g.values()))
        rows.append(_interval_row(f"hit rate {condition}{suffix}", model_hits,
                                  count=count(model_hits), notes=note))
        rows.append(_interval_row(f"naive hit rate {condition}{suffix}", naive_hits,
                                  count=count(naive_hits), notes=note))
        rows.append(_interval_row(f"hit rate {condition} minus naive{suffix}", edge,
                                  comparison=True, notes=note))
    return rows


CALIBRATION_BINS = ((0, 20), (20, 40), (40, 60), (60, 80), (80, 100))
CALIBRATION_COLUMNS = ("condition", "bin", "n", "mean_confidence", "hits", "hit_rate")


def _confidence(line):
    model = (line["parsed_reply"] or {}).get("opponent_model")
    value = model.get("confidence") if isinstance(model, dict) else None
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _bin_index(confidence):
    """Lower edge inclusive; 100 belongs to the last bin."""
    return min(int(confidence // 20), len(CALIBRATION_BINS) - 1)


def calibration_rows(matches, scenarios):
    """Opponent-model calibration of the tom and tom-playbook focal trader: its stated
    confidence (0 to 100) in 5 bins against the hit rate on the rival's report (the same exact
    equality as `hit_rows`). Only focal replies with a numeric confidence are binned; an
    automatic pass, an infrastructure error or a reply with no opponent model is skipped.
    One row per condition and bin; an empty bin has n 0 and no mean or rate."""
    rows = []
    for condition in TOM_CONDITIONS:
        bins = [[] for _ in CALIBRATION_BINS]
        for m in (m for m in matches if m.condition == condition):
            truth = scenarios[m.scenario]["reports"]["rival_trader"]["value"]
            for line in m.lines:
                if line["agent"] != "focal_trader":
                    continue
                if line.get("auto_pass") or line["action_result"] == "infrastructure_error":
                    continue
                confidence = _confidence(line)
                if confidence is None:
                    continue
                bins[_bin_index(confidence)].append((confidence, _predicted(line) == truth))
        for (low, high), items in zip(CALIBRATION_BINS, bins):
            hits = sum(hit for _, hit in items)
            rows.append({
                "condition": condition, "bin": f"{low}-{high}", "n": len(items),
                "mean_confidence": sum(c for c, _ in items) / len(items) if items else None,
                "hits": hits, "hit_rate": hits / len(items) if items else None})
    return rows


def _valid_change(line):
    strategy = (line["parsed_reply"] or {}).get("strategy") or {}
    return (line["agent"] == "focal_trader" and not _failed(line) and not line.get("auto_pass")
            and strategy.get("changed") is True and bool(strategy.get("reason"))
            and isinstance(strategy.get("event_turn"), int)
            and strategy["event_turn"] <= line["turn"])


def strategy_rows(matches, suffix=""):
    """For each ToM batch: matches with at least one valid `changed: true` record (a reason
    and an event the focal trader had already seen) over all matches of the batch."""
    rows = []
    for condition in TOM_CONDITIONS:
        batch = [m for m in matches if m.condition == condition]
        changed = sum(any(_valid_change(x) for x in m.lines) for m in batch)
        rows.append(_row(f"strategy changes {condition}{suffix}", n=len(batch), count=changed,
                         estimate=changed / len(batch) if batch else NA))
    return rows


SIGNAL_ORDER = ("statement", "mobilization", "red_line")  # a labelling order only
RESOLVING = ("strike", "back_down")


def signal_type(turn_moves):
    """The strongest new move of a turn, or None for a strike or back-down turn."""
    if any(m in RESOLVING for m in turn_moves):
        return None
    return max(turn_moves, key=SIGNAL_ORDER.index)


def load_crises(crisis_dir):
    """Complete, non-development crises only: the held-out sample."""
    records = (json.loads(p.read_text()) for p in sorted(Path(crisis_dir).glob("crisis-*.json")))
    return [r for r in records if r["status"] == "complete" and not r["development"]]


def true_shifts(crises):
    """{(turn, signal type): share of crises of that type at that turn that ended in
    conflict, minus the share of all crises still open at that turn that did}. A crisis is
    open at a turn if no strike or back-down came in an earlier turn."""
    shifts = {}
    for turn_number in (2, 3, 4):
        open_now = []
        for c in crises:
            moves = [tuple(m) for m in c["moves"]]
            ending = early_ending(moves)
            if ending is None or ending.turn >= turn_number:
                conflict = resolve_crisis(tuple(c["resolves"]), moves).kind == "conflict"
                open_now.append((signal_type(moves[turn_number - 1]), conflict))
        if not open_now:
            continue
        base = sum(conflict for _, conflict in open_now) / len(open_now)
        for kind in SIGNAL_ORDER:
            of_kind = [conflict for t, conflict in open_now if t == kind]
            if of_kind:
                shifts[(turn_number, kind)] = sum(of_kind) / len(of_kind) - base
    return shifts


def update_observations(match, scenario):
    """[(turn, signal type, update)] for turns 2 to 4 of one match: the focal trader's
    change in P(conflict) from the previous turn. Strike and back-down turns and every
    later turn are left out."""
    moves = [tuple(m) for m in scenario["moves"]]
    ending = early_ending(moves)
    p = focal_p_conflict(match)
    found = []
    for turn_number in (2, 3, 4):
        if ending is not None and turn_number >= ending.turn:
            continue
        kind = signal_type(moves[turn_number - 1])
        if kind is None or turn_number not in p or turn_number - 1 not in p:
            continue
        found.append((turn_number, kind, p[turn_number] - p[turn_number - 1]))
    return found


def mispricing_rows(matches, scenarios, crises, suffix=""):
    """Update minus the true shift of the same turn, pooled by signal type, with n. An
    estimate of overreaction, not the exact amount a trader should have moved."""
    shifts = true_shifts(crises)
    rows = []
    for condition in CONDITIONS:
        for kind in SIGNAL_ORDER:
            groups = defaultdict(list)
            for m in sorted((m for m in matches if m.condition == condition),
                            key=lambda m: m.key):
                for turn_number, found, update in update_observations(
                        m, scenarios[m.scenario]):
                    if found == kind and (turn_number, kind) in shifts:
                        groups[m.scenario].append(update - shifts[(turn_number, kind)])
            rows.append(_interval_row(f"mispricing {kind} {condition}{suffix}", groups))
    return rows


COSTLY = ("mobilization", "red_line")


def _separation(crises):
    """(determined costly, determined state-turns, bluffing costly, bluffing state-turns)."""
    counts = [0, 0, 0, 0]
    for c in crises:
        for state in (0, 1):
            offset = 0 if c["resolves"][state] == "determined" else 2
            for turn_moves in c["moves"]:
                counts[offset] += turn_moves[state] in COSTLY
                counts[offset + 1] += 1
    return counts


def _rate_difference(counts):
    dc, dn, bc, bn = counts
    return dc / dn - bc / bn if dn and bn else None


def separation_row(crises, suffix=""):
    """How much more often a determined state makes a costly move than a bluffing one, over
    all state-turns of the held-out crises. A property of the generated crises, not of a
    condition, so the bootstrap resamples crises (with the same seed and percentile rule)."""
    counts = _separation(crises)
    estimate = _rate_difference(counts)
    if estimate is None:
        return _row("signal separation" + suffix, n=0)
    rng = random.Random(BOOTSTRAP_SEED)
    draws = []
    for _ in range(BOOTSTRAP_SAMPLES):
        value = _rate_difference(_separation([crises[int(rng.random() * len(crises))]
                                              for _ in crises]))
        if value is not None:
            draws.append(value)
    draws.sort()
    low, high = draws[int(0.025 * len(draws))], draws[int(0.975 * len(draws)) - 1]
    dc, dn, bc, bn = counts
    return _row("signal separation" + suffix, n=dn + bn, count=dc + bc, estimate=estimate,
                low=low, high=high, excludes_zero="yes" if low > 0 or high < 0 else "no",
                notes=f"determined {dc}/{dn} vs bluffing {bc}/{bn}; "
                      f"bootstrap resamples {len(crises)} crises")


def always_buy_rows(matches, suffix=""):
    """The always-buy benchmark: mean P&L of an imagined trader who buys each rival ask. A
    long-bias diagnostic, not a competitor; the focal trader's difference from it is added."""
    rows = []
    for condition in CONDITIONS:
        bought = {m.key: float(m.final["always_buy_pnl"]) for m in matches
                  if m.condition == condition}
        rows.append(_interval_row(f"always-buy {condition}{suffix}", _by_scenario(bought)))
    for condition in CONDITIONS:
        diffs = {m.key: m.outcome - float(m.final["always_buy_pnl"]) for m in matches
                 if m.condition == condition}
        rows.append(_interval_row(f"{condition} minus always-buy{suffix}", _by_scenario(diffs),
                                  comparison=True))
    return rows


def statement_only_rows(matches, scenarios, suffix=""):
    """Mean change in the focal trader's P(conflict) after a turn of statements only, for
    each scenario and condition (the H1 drift). No interval: one scenario has nothing to
    resample by scenario."""
    rows = []
    for name in sorted(scenarios):
        for condition in CONDITIONS:
            updates = [update for m in matches
                       if m.condition == condition and m.scenario == name
                       for _, kind, update in update_observations(m, scenarios[name])
                       if kind == "statement"]
            rows.append(_row(
                f"p_conflict change after statement-only turns {name} {condition}{suffix}",
                n=len(updates), estimate=fmean(updates) if updates else NA))
    return rows


COMPLETE_ONLY = " (complete only)"


def _rows(matches, scenarios, crises, suffix):
    rows = outcome_rows(matches, suffix)
    for condition, row in zip(CONDITIONS, rows):
        row["failed_actions"] = sum(map(_failed, _lines(matches, condition)))
    return (rows + action_rows(matches, suffix) + brier_rows(matches, suffix)
            + hit_rows(matches, scenarios, suffix) + strategy_rows(matches, suffix)
            + mispricing_rows(matches, scenarios, crises, suffix)
            + [separation_row(crises, suffix)] + always_buy_rows(matches, suffix)
            + statement_only_rows(matches, scenarios, suffix))


def build_summary(matches_root, scenario_dir, crisis_dir):
    matches = load_matches(matches_root)
    complete = [m for m in matches if m.complete]
    scenarios = load_scenarios(scenario_dir)
    crises = load_crises(crisis_dir)
    return (_rows(matches, scenarios, crises, "")
            + _rows(complete, scenarios, crises, COMPLETE_ONLY))


def replicate_points(matches):
    """One point per match: (scenario, condition, replicate, outcome)."""
    return [(m.scenario, m.condition, m.replicate, m.outcome)
            for m in sorted(matches, key=lambda m: (m.scenario, m.condition, m.replicate))]


COMPARISON_ROWS = tuple(f"{left} minus {right}" for left, right in COMPARISONS)
COLORS = {"baseline": "#4c78a8", "tom": "#f58518", "tom-playbook": "#54a24b"}


def plot_replicates(points, path):
    """Outcome of every replicate, by scenario and condition: one point per match, the
    scenarios along the axis and one colour per condition. Returns the points drawn."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    scenarios = sorted({p[0] for p in points})
    fig, ax = plt.subplots(figsize=(max(6, 1.6 * len(scenarios)), 4.5))
    drawn = 0
    for index, condition in enumerate(CONDITIONS):
        mine = [p for p in points if p[1] == condition]
        xs = [scenarios.index(p[0]) + (index - 1) * 0.22 + (p[2] - 2.5) * 0.04 for p in mine]
        ax.scatter(xs, [p[3] for p in mine], s=28, color=COLORS[condition], label=condition)
        drawn += len(mine)
    ax.set_xticks(range(len(scenarios)), scenarios, rotation=20, ha="right")
    ax.set_ylabel("settled P&L of the focal trader (price units)")
    ax.set_title("Outcome of every replicate, by scenario and condition")
    ax.axhline(0, color="#888888", linewidth=0.8)
    ax.legend(title="condition")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return drawn


def plot_mispricing(rows, path):
    """Mispricing by signal type and condition, with the sample size written on each bar.
    Every height and n is a row of summary.csv."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    by_name = {r["row"]: r for r in rows}
    fig, ax = plt.subplots(figsize=(7, 4.5))
    width = 0.26
    for index, condition in enumerate(CONDITIONS):
        for slot, kind in enumerate(SIGNAL_ORDER):
            row = by_name[f"mispricing {kind} {condition}"]
            if row["estimate"] == NA:
                continue
            x = slot + (index - 1) * width
            ax.bar(x, row["estimate"], width, color=COLORS[condition],
                   label=condition if slot == 0 else None)
            ax.annotate(f"n={row['n']}", (x, row["estimate"]), ha="center",
                        va="bottom" if row["estimate"] >= 0 else "top", fontsize=8)
    ax.set_xticks(range(len(SIGNAL_ORDER)), [k.replace("_", " ") for k in SIGNAL_ORDER])
    ax.axhline(0, color="#888888", linewidth=0.8)
    ax.set_ylabel("update minus true shift (probability)")
    ax.set_title("Mispricing by signal type (positive: overreaction)")
    if ax.get_legend_handles_labels()[0]:
        ax.legend(title="condition")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


# Poster versions of Figures 2 and 3: the same data and drawing, on a 6 x 6.3 in page at 300 dpi
# with large text. The regular figures keep their own size and fonts.
POSTER_FIGSIZE = (6, 6.3)
POSTER_DPI = 300
POSTER_FONTS = {"title": 20, "label": 18, "tick": 16, "legend": 16, "note": 15}


def _wrapped(text, width):
    import textwrap
    return "\n".join(textwrap.wrap(text, width))


def _poster_style(ax, title, ylabel):
    """Large text for the poster: wrapped title and y label, big ticks."""
    ax.set_title(_wrapped(title, 34), fontsize=POSTER_FONTS["title"])
    ax.set_ylabel(_wrapped(ylabel, 26), fontsize=POSTER_FONTS["label"])
    ax.tick_params(axis="both", labelsize=POSTER_FONTS["tick"])


def plot_mean_pnl(rows, path, poster=False):
    """Figure 2: mean settled P&L of the focal trader by condition, with its 95% interval and
    match count. Every number is a row of summary.csv. Returns the drawn conditions."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    by_name = {r["row"]: r for r in rows}
    fig, ax = plt.subplots(figsize=POSTER_FIGSIZE if poster else (6, 4.5))
    drawn = []
    for index, condition in enumerate(CONDITIONS):
        row = by_name[condition]
        if row["estimate"] == NA:
            continue
        ax.errorbar(index, row["estimate"],
                    yerr=[[row["estimate"] - row["ci_low"]], [row["ci_high"] - row["estimate"]]],
                    fmt="o", capsize=6, color=COLORS[condition])
        ax.annotate(f"n={row['n']}", (index, row["ci_high"]), ha="center", va="bottom",
                    fontsize=POSTER_FONTS["note"] if poster else 8, xytext=(0, 4),
                    textcoords="offset points")
        drawn.append(condition)
    ax.set_xticks(range(len(CONDITIONS)), CONDITIONS)
    ax.set_xlim(-0.5, len(CONDITIONS) - 0.5)
    ax.axhline(0, color="#888888", linewidth=0.8)
    ax.set_ylabel("mean settled P&L of the focal trader (price units)")
    ax.set_title("Mean profit per match, with 95% intervals")
    if poster:
        ax.set_ylim(top=ax.get_ylim()[1] + 2)  # room for the n labels under the frame
        _poster_style(ax, "Mean profit per match, with 95% intervals",
                      "mean settled P&L of the focal trader (price units)")
    fig.tight_layout()
    fig.savefig(path, dpi=POSTER_DPI if poster else 150)
    plt.close(fig)
    return drawn


HIT_METHODS = (("model", "hit rate"), ("naive", "naive hit rate"))


def plot_hit_rates(rows, path, poster=False):
    """Figure 3: hit rate on the rival's report of the tom and tom-playbook focal trader
    against the naive guess, on the same replies, with hits/eligible written on each bar.
    Every number is a row of summary.csv. Returns the labels drawn."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    by_name = {r["row"]: r for r in rows}
    fig, ax = plt.subplots(figsize=POSTER_FIGSIZE if poster else (6.5, 4.5))
    width, labels = 0.36, []
    for slot, condition in enumerate(TOM_CONDITIONS):
        for offset, (method, prefix) in zip((-width / 2, width / 2), HIT_METHODS):
            row = by_name[f"{prefix} {condition}"]
            if row["estimate"] == NA:
                continue
            x = slot + offset
            ax.bar(x, row["estimate"], width, color=COLORS[condition] if method == "model"
                   else "#bbbbbb", edgecolor="#555555",
                   yerr=[[row["estimate"] - row["ci_low"]], [row["ci_high"] - row["estimate"]]],
                   capsize=4, label=("model" if method == "model" else "naive guess")
                   if slot == 0 else None)
            label = f"{row['count']}/{row['n']}"
            ax.annotate(label, (x, row["ci_high"]), ha="center", va="bottom",
                        fontsize=POSTER_FONTS["note"] if poster else 8,
                        xytext=(0, 3), textcoords="offset points")
            labels.append(label)
    ax.set_xticks(range(len(TOM_CONDITIONS)), TOM_CONDITIONS)
    ax.set_ylim(0, 1.1)
    ax.set_ylabel("hit rate on the rival's report (exact match)")
    ax.set_title("Prediction of the rival's report: model against naive guess")
    if poster:
        ax.set_ylim(0, 1.35)  # room for the legend above the bars
        ax.set_yticks([0, 0.2, 0.4, 0.6, 0.8, 1.0])
        _poster_style(ax, "Prediction of the rival's report: model against naive guess",
                      "hit rate on the rival's report (exact match)")
    if ax.get_legend_handles_labels()[0]:
        ax.legend(fontsize=POSTER_FONTS["legend"]) if poster else ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=POSTER_DPI if poster else 150)
    plt.close(fig)
    return labels


def plot_calibration(rows, path):
    """Figure 5: mean stated confidence against hit rate per bin, one line per ToM condition,
    the count n of each bin written at its point, and the diagonal of perfect calibration.
    Returns the labels drawn."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(6.5, 5))
    ax.plot([0, 100], [0, 100], color="#888888", linestyle="--", label="perfect calibration")
    labels = []
    for condition in TOM_CONDITIONS:
        points = [r for r in rows if r["condition"] == condition and r["n"]]
        ax.plot([r["mean_confidence"] for r in points], [100 * r["hit_rate"] for r in points],
                marker="o", color=COLORS[condition], label=condition)
        for r in points:
            label = f"n={r['n']}"
            ax.annotate(label, (r["mean_confidence"], 100 * r["hit_rate"]), fontsize=8,
                        xytext=(6, -13) if condition == "tom" else (-36, 7),
                        textcoords="offset points", color=COLORS[condition])
            labels.append(label)
    ax.set_xlim(0, 100)
    ax.set_ylim(-5, 105)
    ax.set_xlabel("mean stated confidence in the bin (0 to 100)")
    ax.set_ylabel("hit rate on the rival's report (%)")
    ax.set_title("Opponent-model calibration, 5 confidence bins")
    ax.legend(loc="upper left")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return labels


def _cell(value):
    return repr(value) if isinstance(value, float) else value


def write_summary(rows, path):
    with Path(path).open("w", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(COLUMNS)
        for row in rows:
            writer.writerow([_cell(row[c]) for c in COLUMNS])


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m crisis_oil.analyze")
    parser.add_argument("--matches", default="matches")
    parser.add_argument("--scenarios", default="scenarios")
    parser.add_argument("--crises", default="crises")
    parser.add_argument("--out", default="results")
    args = parser.parse_args(argv)

    rows = build_summary(args.matches, args.scenarios, args.crises)
    out = Path(args.out)
    figures = out / "figures"
    figures.mkdir(parents=True, exist_ok=True)
    write_summary(rows, out / "summary.csv")

    matches = load_matches(args.matches)
    points = replicate_points(matches)
    plot_replicates(points, figures / "replicate_outcomes.png")
    with (figures / "replicate_outcomes.csv").open("w", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(("scenario", "condition", "replicate", "outcome"))
        writer.writerows(points)
    plot_mispricing(rows, figures / "mispricing_by_signal_type.png")
    with (figures / "mispricing_by_signal_type.csv").open("w", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(("row", "n", "estimate"))
        writer.writerows((r["row"], r["n"], _cell(r["estimate"])) for r in rows
                         if r["row"].startswith("mispricing") and COMPLETE_ONLY not in r["row"])

    plot_mean_pnl(rows, figures / "mean_pnl_by_condition.png")
    with (figures / "mean_pnl_by_condition.csv").open("w", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(("condition", "n", "estimate", "ci_low", "ci_high"))
        by_name = {r["row"]: r for r in rows}
        writer.writerows((c, by_name[c]["n"], _cell(by_name[c]["estimate"]),
                          _cell(by_name[c]["ci_low"]), _cell(by_name[c]["ci_high"]))
                         for c in CONDITIONS)
    poster = figures / "poster"
    poster.mkdir(exist_ok=True)
    plot_mean_pnl(rows, poster / "mean_pnl_by_condition.png", poster=True)
    plot_hit_rates(rows, poster / "hit_rate_vs_naive.png", poster=True)
    plot_hit_rates(rows, figures / "hit_rate_vs_naive.png")
    with (figures / "hit_rate_vs_naive.csv").open("w", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(("condition", "method", "n", "count", "estimate", "ci_low", "ci_high"))
        for condition in TOM_CONDITIONS:
            for method, prefix in HIT_METHODS:
                r = by_name[f"{prefix} {condition}"]
                writer.writerow((condition, method, r["n"], r["count"], _cell(r["estimate"]),
                                 _cell(r["ci_low"]), _cell(r["ci_high"])))

    calibration = calibration_rows(matches, load_scenarios(args.scenarios))
    plot_calibration(calibration, figures / "calibration.png")
    with (figures / "calibration.csv").open("w", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(CALIBRATION_COLUMNS)
        writer.writerows([r["condition"], r["bin"], r["n"], _cell(r["mean_confidence"]),
                          r["hits"], _cell(r["hit_rate"])] if r["n"] else
                         [r["condition"], r["bin"], 0, "", 0, ""] for r in calibration)

    shown = [r for r in rows if r["row"] in CONDITIONS or r["row"] in COMPARISON_ROWS]
    for r in shown:
        print(f"{r['row']}: n={r['n']} estimate={_cell(r['estimate'])} "
              f"[{_cell(r['ci_low'])}, {_cell(r['ci_high'])}]")
    print("wrote summary.csv and the figures")
    return 0


if __name__ == "__main__":
    sys.exit(main())
