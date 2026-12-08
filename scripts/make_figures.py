"""Generate the report figures into docs/figures/.

Usage::

    pip install -r requirements-dev.txt
    python -m scripts.evaluate_nlu --split test --label final   # (and baseline, see README)
    python -m scripts.make_figures

Figures:
  fig1_architecture.png    high-level architecture and module boundaries
  fig2_turn_pipeline.png   per-turn user-to-response pipeline / data flow
  fig3_dialogue_states.png pending-question state machine
  fig4_nlu_results.png     NLU baseline vs final on dev and held-out test sets
"""

from __future__ import annotations

import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

from src.data_loader import PROJECT_ROOT  # noqa: E402

OUT_DIR = PROJECT_ROOT / "docs" / "figures"
RESULTS_DIR = PROJECT_ROOT / "results"

INK = "#1f1f1f"
MUTED = "#5f5f5f"
EDGE = "#8a8a8a"
FILL = "#f4f4f4"
ACCENT = "#257de0"  # categorical slot 1 (blue)
ACCENT_FILL = "#e3effc"
SECOND = "#f47230"  # categorical slot 2 (orange)
DATA_FILL = "#fff3e0"

plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10})


def box(ax, x, y, w, h, title, body="", fill=FILL, edge=EDGE, title_size=10.5, body_size=8.5):
    ax.add_patch(
        FancyBboxPatch(
            (x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.12",
            linewidth=1.2, edgecolor=edge, facecolor=fill,
        )
    )
    if body:
        ax.text(x + w / 2, y + h - 0.22, title, ha="center", va="top", fontsize=title_size,
                fontweight="bold", color=INK)
        ax.text(x + w / 2, y + h - 0.55, body, ha="center", va="top", fontsize=body_size,
                color=MUTED, linespacing=1.35)
    else:
        ax.text(x + w / 2, y + h / 2, title, ha="center", va="center", fontsize=title_size,
                fontweight="bold", color=INK)


def arrow(ax, start, end, label="", color=MUTED, rad=0.0, label_offset=(0, 0.12), style="-|>",
          label_size=8, linestyle="-"):
    ax.add_patch(
        FancyArrowPatch(
            start, end, arrowstyle=style, mutation_scale=12, linewidth=1.2, color=color,
            connectionstyle=f"arc3,rad={rad}", linestyle=linestyle, shrinkA=2, shrinkB=2,
        )
    )
    if label:
        mx = (start[0] + end[0]) / 2 + label_offset[0]
        my = (start[1] + end[1]) / 2 + label_offset[1]
        ax.text(mx, my, label, ha="center", va="bottom", fontsize=label_size, color=INK,
                bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none"))


def canvas(width, height, xlim, ylim):
    fig, ax = plt.subplots(figsize=(width, height))
    ax.set_xlim(0, xlim)
    ax.set_ylim(0, ylim)
    ax.axis("off")
    return fig, ax


def save(fig, name):
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT_DIR / name, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"wrote docs/figures/{name}")


# ------------------------------------------------------------------ figure 1
def fig_architecture():
    fig, ax = canvas(12, 7.4, 12, 7.4)
    ax.text(6, 7.3, "Figure 1. High-level architecture of the Personal Budget Assistant",
            ha="center", va="top", fontsize=12, fontweight="bold", color=INK)

    # top row: user, interface, persistence, files
    box(ax, 0.2, 5.5, 2.1, 1.25, "User", "types messages\nin a terminal")
    box(ax, 3.3, 5.5, 3.6, 1.25, "Interface - src/cli.py",
        "chat loop, 'export' command,\n--session autosave, --debug")
    box(ax, 7.9, 5.5, 2.5, 1.25, "Persistence", "src/persistence.py\natomic JSON, schema check")
    box(ax, 10.85, 5.5, 1.0, 1.25, "Files", "sessions/\nexports/", fill=DATA_FILL, edge=SECOND,
        title_size=9, body_size=7.5)
    # middle row: NLU, dialogue manager, state
    box(ax, 0.2, 2.75, 2.1, 1.95, "NLU", "src/nlu.py\nrule-based intent +\namount, category,\nprofile-ID extraction",
        body_size=8)
    box(ax, 3.3, 2.75, 3.6, 1.95, "Dialogue Manager", "src/dialogue_manager.py\n"
        "input guards -> pending-question\nresolver -> intent policy ->\nstate update -> reply + follow-up",
        fill=ACCENT_FILL, edge=ACCENT, body_size=8)
    box(ax, 7.9, 2.75, 2.5, 1.95, "Dialogue State", "src/state.py\nbudget, context (last\ncategory), pending question,\nrevisions, history",
        body_size=8)
    # bottom row: synthetic data, data loader, advisor
    box(ax, 0.2, 0.3, 2.1, 1.55, "Synthetic data", "transactions CSV\ncategories JSON",
        fill=DATA_FILL, edge=SECOND, body_size=8)
    box(ax, 3.3, 0.3, 3.6, 1.55, "Data Loader", "src/data_loader.py\nload, clean & validate synthetic\ntransactions; alias mapping",
        body_size=8)
    box(ax, 7.9, 0.3, 2.5, 1.55, "Budget Advisor", "src/advisor.py\n50/30/20 + housing rules,\nrecommendations", body_size=8)

    arrow(ax, (2.3, 6.3), (3.3, 6.3), "text")
    arrow(ax, (3.3, 5.9), (2.3, 5.9), "reply", label_offset=(0, -0.42))
    arrow(ax, (6.9, 6.3), (7.9, 6.3), "save")
    arrow(ax, (7.9, 5.9), (6.9, 5.9), "resume", label_offset=(0, -0.42))
    arrow(ax, (10.4, 6.1), (10.85, 6.1))
    arrow(ax, (4.4, 5.5), (4.4, 4.7), "handle(text)", label_offset=(-0.75, -0.12))
    arrow(ax, (5.8, 4.7), (5.8, 5.5), "BotReply", label_offset=(0.65, -0.12))
    arrow(ax, (3.3, 4.0), (2.3, 4.0), "parse", label_offset=(0, 0.05))
    arrow(ax, (2.3, 3.4), (3.3, 3.4), "intent +\nentities", label_offset=(0, -0.62))
    arrow(ax, (6.9, 4.0), (7.9, 4.0), "read", label_offset=(0, 0.05))
    arrow(ax, (7.9, 3.4), (6.9, 3.4), "update", label_offset=(0, -0.42))
    arrow(ax, (6.3, 2.75), (7.9, 1.5), "analyze_budget()", label_offset=(0.75, 0.05))
    arrow(ax, (4.4, 2.75), (4.4, 1.85), "load_transactions()", label_offset=(-0.95, -0.12))
    arrow(ax, (2.3, 1.05), (3.3, 1.05), "read")
    arrow(ax, (1.25, 1.85), (1.25, 2.75), "aliases", label_offset=(0.5, -0.12))
    save(fig, "fig1_architecture.png")


# ------------------------------------------------------------------ figure 2
def fig_pipeline():
    fig, ax = canvas(13.4, 6.2, 13.4, 6.2)
    ax.text(6.7, 6.1, "Figure 2. Per-turn user-to-response pipeline and data flow",
            ha="center", va="top", fontsize=12, fontweight="bold", color=INK)
    steps = [
        ("1. Input guards", "empty, > 500 chars,\n'reset' command"),
        ("2. NLU", "intent, amount,\ncategory, profile ID"),
        ("3. Resolve pending", "answer to the open\nquestion? else drop it"),
        ("4. Intent policy", "add / revise / summary /\nmissing / advice / profile"),
        ("5. Validate, update", "0 < amount <= 1 crore;\nduplicate -> confirm"),
        ("6. Respond", "reply + next question\n(income, missing)"),
    ]
    w, h, gap, y = 2.0, 1.35, 0.22, 2.75
    x = 0.15
    centers = []
    for i, (title, body) in enumerate(steps):
        fill, edge = (ACCENT_FILL, ACCENT) if i in (2, 3) else (FILL, EDGE)
        box(ax, x, y, w, h, title, body, fill=fill, edge=edge, title_size=9.5, body_size=8)
        centers.append(x + w / 2)
        if i:
            arrow(ax, (x - gap, y + h / 2), (x, y + h / 2))
        x += w + gap
    # advisor above step 4, state below steps 3-6
    box(ax, centers[3] - 1.2, 4.55, 2.4, 0.95, "Budget Advisor", "50/30/20 analysis",
        body_size=8, title_size=9.5)
    arrow(ax, (centers[3] - 0.3, y + h), (centers[3] - 0.3, 4.55), "advice", label_offset=(-0.45, -0.12))
    arrow(ax, (centers[3] + 0.3, 4.55), (centers[3] + 0.3, y + h))
    box(ax, centers[2] - 1.0, 0.85, centers[5] - centers[2] + 2.0, 1.15, "DialogueState (src/state.py)",
        "pending question, last_category, income, expenses, skipped, revisions, history",
        fill=DATA_FILL, edge=SECOND, body_size=8, title_size=9.5)
    arrow(ax, (centers[2], 2.0), (centers[2], y), "read pending", label_offset=(0.65, -0.12))
    arrow(ax, (centers[4], y), (centers[4], 2.0), "write + log revision", label_offset=(0.95, -0.12))
    arrow(ax, (centers[5], y), (centers[5], 2.0), "set next\nquestion", label_offset=(0.62, -0.3))
    ax.text(0.15, 0.55,
            "Example: 'Actually make it 18000' while the bot is asking about Food. NLU -> revise_amount, "
            "amount 18000, no category. Resolver: a correction, so not an answer to the Food question.\n"
            "Policy: take the category from last_category (Housing) -> update Housing 15000 -> 18000 -> "
            "reply with the new net balance, then ask about Food again.",
            fontsize=8, color=MUTED, va="top")
    save(fig, "fig2_turn_pipeline.png")


# ------------------------------------------------------------------ figure 3
def fig_states():
    fig, ax = canvas(12, 7.9, 12, 7.2)
    ax.set_ylim(-0.7, 7.2)
    ax.text(6, 7.1, "Figure 3. Dialogue state machine: the pending question (state.pending)",
            ha="center", va="top", fontsize=12, fontweight="bold", color=INK)
    box(ax, 4.6, 3.0, 2.8, 1.3, "NO PENDING", "free input; intent\npolicy decides", fill=ACCENT_FILL,
        edge=ACCENT)
    box(ax, 0.3, 5.0, 3.0, 1.25, "AWAITING_AMOUNT", "category known,\namount missing")
    box(ax, 8.7, 5.0, 3.0, 1.25, "AWAITING_CATEGORY", "amount known, category\nmissing or unrecognised")
    box(ax, 0.3, 0.6, 3.0, 1.25, "AWAITING_MISSING", "bot asks about the next\nmissing essential category")
    box(ax, 8.7, 0.6, 3.0, 1.25, "CONFIRM_REPLACE", "category already has an\namount: replace/add/keep?")
    box(ax, 4.5, 5.55, 3.0, 1.15, "AWAITING_REVISION_TARGET", "'change it' with no context",
        title_size=9, body_size=8)

    arrow(ax, (4.6, 4.0), (3.3, 5.2), "'I spent money on food'", label_offset=(-0.75, -0.55))
    arrow(ax, (3.3, 5.5), (4.6, 4.25), "amount given", label_offset=(0.1, 0.05), color=ACCENT)
    arrow(ax, (7.4, 4.0), (8.7, 5.2), "'500 on gym' / '2500'", label_offset=(0.75, -0.55))
    arrow(ax, (8.7, 5.5), (7.4, 4.25), "category given", label_offset=(-0.1, 0.05), color=ACCENT)
    arrow(ax, (4.6, 3.3), (3.3, 1.6), "after an update, if\nessentials are missing", label_offset=(-0.95, 0.0))
    arrow(ax, (3.3, 1.2), (4.6, 3.05), "amount / 'skip'", label_offset=(0.7, -0.3), color=ACCENT)
    arrow(ax, (7.4, 3.3), (8.7, 1.6), "new amount for an\nexisting category", label_offset=(0.95, 0.0))
    arrow(ax, (8.7, 1.2), (7.4, 3.05), "replace / add / keep", label_offset=(-0.75, -0.3), color=ACCENT)
    arrow(ax, (5.6, 4.3), (5.6, 5.55))
    arrow(ax, (6.4, 5.55), (6.4, 4.3), color=ACCENT)
    ax.text(5.5, 4.92, "'make it ...'\nno context", fontsize=7.5, ha="right", va="center", color=INK)
    ax.text(6.5, 4.92, "category", fontsize=7.5, ha="left", va="center", color=INK)
    ax.text(6.0, -0.55,
            "Grey arrows: the bot asks a question. Blue arrows: the user answers it.\n"
            "From any waiting state, a topic change (summary, missing, advice, profile, greeting) or a different "
            "category drops the question;\nan invalid amount re-asks it; after 3 unusable answers the bot gives up "
            "on it gracefully.",
            ha="center", va="bottom", fontsize=8.5, color=MUTED)
    save(fig, "fig3_dialogue_states.png")


# ------------------------------------------------------------------ figure 4
def fig_nlu_results():
    metrics = [("intent_accuracy", "Intent\naccuracy"), ("intent_macro_f1", "Intent\nmacro-F1"),
               ("category_accuracy", "Category\naccuracy"), ("frame_accuracy", "Full-frame\naccuracy")]
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), sharey=True)
    for ax, split in zip(axes, ["dev", "test"]):
        base = json.loads((RESULTS_DIR / f"nlu_{split}_baseline.json").read_text(encoding="utf-8"))
        final = json.loads((RESULTS_DIR / f"nlu_{split}_final.json").read_text(encoding="utf-8"))
        xs = range(len(metrics))
        width = 0.36
        for offset, data, color, label in [(-width / 2 - 0.01, base, ACCENT, "Baseline (commit 423dc8b)"),
                                           (width / 2 + 0.01, final, SECOND, "Final")]:
            vals = [data[key] * 100 for key, _ in metrics]
            bars = ax.bar([x + offset for x in xs], vals, width, color=color, label=label)
            for bar, v in zip(bars, vals):
                ax.text(bar.get_x() + bar.get_width() / 2, v + 1.2, f"{v:.1f}", ha="center",
                        va="bottom", fontsize=8, color=INK)
        ax.set_xticks(list(xs))
        ax.set_xticklabels([label for _, label in metrics], fontsize=9, color=INK)
        name = "Development set (used for tuning)" if split == "dev" else "Held-out test set (never tuned on)"
        ax.set_title(f"{name}, n={final['n_examples']}", fontsize=10, color=INK)
        ax.set_ylim(0, 110)
        ax.grid(axis="y", color="#e6e6e6", linewidth=0.8)
        ax.set_axisbelow(True)
        for spine in ("top", "right"):
            ax.spines[spine].set_visible(False)
        for spine in ("left", "bottom"):
            ax.spines[spine].set_color(EDGE)
        ax.tick_params(colors=MUTED)
    axes[0].set_ylabel("Score (%)", color=INK)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper center", ncol=2, frameon=False, fontsize=9,
               bbox_to_anchor=(0.5, 0.935))
    fig.suptitle("Figure 4. NLU evaluation: baseline vs final", fontsize=12, fontweight="bold", color=INK)
    fig.tight_layout(rect=(0, 0, 1, 0.9))
    save(fig, "fig4_nlu_results.png")


def main() -> None:
    fig_architecture()
    fig_pipeline()
    fig_states()
    fig_nlu_results()


if __name__ == "__main__":
    main()
