"""Draw Figure 1, the architecture of one batch, to results/figures/architecture.png."""
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

INK, BLUE, PALE, GREY, RED = "#111216", "#4F5FD0", "#ECEFFD", "#555866", "#8A2C0D"
fig, ax = plt.subplots(figsize=(14, 5.4), dpi=200)
ax.set_xlim(0, 140)
ax.set_ylim(0, 54)
ax.axis("off")


def box(x, y, w, h, title, lines=(), fill="white", edge=BLUE, lw=1.6, tcolor=INK, size=8):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=1.2",
                                fc=fill, ec=edge, lw=lw))
    ax.text(x + w / 2, y + h - 3, title, ha="center", va="center", fontsize=9.5,
            fontweight="bold", color=tcolor)
    for i, line in enumerate(lines):
        ax.text(x + w / 2, y + h - 7.6 - 3.4 * i, line, ha="center", va="center",
                fontsize=size, color=INK)


def arrow(x1, y1, x2, y2, label=None, style="-", color=INK):
    ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>", mutation_scale=11,
                                 color=color, lw=1.3, ls=style))
    if label:
        ax.text((x1 + x2) / 2, max(y1, y2) + 1.4, label, ha="center", va="bottom",
                fontsize=7.5, color=GREY)


ax.text(70, 51.5, "Crisis Signals and Oil Trading: one batch, from scenarios to results",
        ha="center", fontsize=11, fontweight="bold", color=INK)

box(1, 14, 20, 27, "scenarios", ["5 real crises,", "scripted once", "(scenarios/)", "4 replicates each,", "one seed per scenario"], fill=PALE)
box(26, 14, 20, 27, "state scripts", ["frozen state moves,", "4 turns each,", "the same in all", "3 conditions"], fill=PALE)

# traders
ax.add_patch(FancyBboxPatch((51, 8), 38, 36, boxstyle="round,pad=0,rounding_size=1.2",
                            fc="white", ec=BLUE, lw=2.4))
ax.text(70, 41, "traders (claude-haiku-5-5)", ha="center", fontsize=9.5,
        fontweight="bold", color=BLUE)
box(53, 22, 16.5, 14, "focal_trader", ["prompt changes", "with the condition"], fill=PALE, lw=1.2)
box(71, 22, 16.5, 14, "rival_trader", ["baseline prompt", "in all conditions"], fill=PALE, lw=1.2)
ax.text(70, 18.6, "3 conditions for the focal trader", ha="center", fontsize=8,
        fontweight="bold", color=INK)
for x, w, name in ((53, 9, "baseline"), (63, 7, "tom"), (71, 16.5, "tom-playbook")):
    ax.add_patch(FancyBboxPatch((x, 11.5), w, 4.6, boxstyle="round,pad=0,rounding_size=0.8",
                                fc="white", ec=GREY, lw=1))
    ax.text(x + w / 2, 13.8, name, ha="center", va="center", fontsize=7.5, color=INK)
ax.text(70, 9.4, "each sees only public moves and its own report", ha="center",
        fontsize=7.5, fontweight="bold", color=RED)

box(95, 14, 22, 27, "engine (code)", ["crisis and market:", "resolves the crisis,", "checks quotes", "and trades, sets the", "price, settles P&L", "No model call scores."], fill=PALE, tcolor=BLUE)
box(121, 28, 18, 13, "traces", ["matches/<condition>/", "1 JSONL line per action"])
box(121, 8, 18, 14, "analyze", ["bootstrap, grouped", "by scenario"])
ax.text(130, 3.6, "results/summary.csv", ha="center", fontsize=8.5, fontweight="bold", color=INK)
ax.text(130, 0.8, "results/figures/", ha="center", fontsize=8.5, fontweight="bold", color=INK)

arrow(21, 27.5, 26, 27.5)
arrow(46, 27.5, 51, 27.5, "moves")
arrow(89, 29, 95, 29, "actions")
arrow(95, 22, 89, 22, "quotes", style="--", color=GREY)
arrow(117, 34.5, 121, 34.5)
arrow(130, 28, 130, 22)
arrow(130, 8, 130, 5.4)
fig.savefig("results/figures/architecture.png", bbox_inches="tight", facecolor="white")
