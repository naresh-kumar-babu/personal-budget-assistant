
"""Evaluate the NLU module on a labelled utterance set.

Usage::

    python -m scripts.evaluate_nlu --split test           # held-out test set
    python -m scripts.evaluate_nlu --split dev --label dev # development set

Metrics (all computed per utterance):

* intent accuracy and macro-averaged F1 over intent labels,
* per-intent precision / recall / F1,
* amount accuracy   - predicted amount equals the gold amount (None == None counts),
* category accuracy - predicted canonical category equals the gold category,
* frame accuracy    - intent, amount and category are all correct.

Results are written to ``results/nlu_<split>_<label>.json`` and a Markdown table
is printed. The script is deterministic: the NLU is rule-based, so repeated runs
give identical numbers.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from src.data_loader import PROJECT_ROOT, load_budget_categories
from src.nlu import parse_utterance

EVAL_DIR = PROJECT_ROOT / "data" / "eval"
RESULTS_DIR = PROJECT_ROOT / "results"


def load_examples(path: Path) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def _amount_equal(pred: float | None, gold: float | None) -> bool:
    if pred is None or gold is None:
        return pred is None and gold is None
    return abs(pred - gold) < 0.005


def evaluate(examples: list[dict[str, Any]]) -> dict[str, Any]:
    config = load_budget_categories()
    rows = []
    for ex in examples:
        parsed = parse_utterance(ex["text"], config)
        rows.append(
            {
                "text": ex["text"],
                "gold_intent": ex["intent"],
                "pred_intent": parsed.intent,
                "gold_amount": ex["amount"],
                "pred_amount": parsed.amount,
                "gold_category": ex["category"],
                "pred_category": parsed.category,
                "intent_ok": parsed.intent == ex["intent"],
                "amount_ok": _amount_equal(parsed.amount, ex["amount"]),
                "category_ok": parsed.category == ex["category"],
            }
        )
    for row in rows:
        row["frame_ok"] = row["intent_ok"] and row["amount_ok"] and row["category_ok"]

    n = len(rows)
    labels = sorted({r["gold_intent"] for r in rows} | {r["pred_intent"] for r in rows})
    per_intent: dict[str, dict[str, float]] = {}
    tp: Counter[str] = Counter()
    fp: Counter[str] = Counter()
    fn: Counter[str] = Counter()
    for r in rows:
        if r["intent_ok"]:
            tp[r["gold_intent"]] += 1
        else:
            fp[r["pred_intent"]] += 1
            fn[r["gold_intent"]] += 1
    gold_labels = sorted({r["gold_intent"] for r in rows})
    for label in labels:
        p_den = tp[label] + fp[label]
        r_den = tp[label] + fn[label]
        precision = tp[label] / p_den if p_den else 0.0
        recall = tp[label] / r_den if r_den else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        per_intent[label] = {
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4),
            "support": tp[label] + fn[label],
        }
    macro_f1 = sum(per_intent[label]["f1"] for label in gold_labels) / len(gold_labels)

    confusion: dict[str, dict[str, int]] = {}
    for r in rows:
        confusion.setdefault(r["gold_intent"], Counter())[r["pred_intent"]] += 1  # type: ignore[index]

    return {
        "n_examples": n,
        "intent_accuracy": round(sum(r["intent_ok"] for r in rows) / n, 4),
        "intent_macro_f1": round(macro_f1, 4),
        "amount_accuracy": round(sum(r["amount_ok"] for r in rows) / n, 4),
        "category_accuracy": round(sum(r["category_ok"] for r in rows) / n, 4),
        "frame_accuracy": round(sum(r["frame_ok"] for r in rows) / n, 4),
        "per_intent": per_intent,
        "confusion": {gold: dict(preds) for gold, preds in confusion.items()},
        "errors": [r for r in rows if not r["frame_ok"]],
    }


def to_markdown(result: dict[str, Any], title: str) -> str:
    lines = [
        f"### {title}",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Utterances | {result['n_examples']} |",
        f"| Intent accuracy | {result['intent_accuracy']:.1%} |",
        f"| Intent macro-F1 | {result['intent_macro_f1']:.3f} |",
        f"| Amount accuracy | {result['amount_accuracy']:.1%} |",
        f"| Category accuracy | {result['category_accuracy']:.1%} |",
        f"| Full-frame accuracy | {result['frame_accuracy']:.1%} |",
        "",
        "| Intent | Precision | Recall | F1 | Support |",
        "|---|---|---|---|---|",
    ]
    for label, m in result["per_intent"].items():
        lines.append(
            f"| {label} | {m['precision']:.2f} | {m['recall']:.2f} | {m['f1']:.2f} | {m['support']} |"
        )
    if result["errors"]:
        lines += ["", "Errors (gold -> predicted):", ""]
        for e in result["errors"]:
            parts = []
            if not e["intent_ok"]:
                parts.append(f"intent {e['gold_intent']} -> {e['pred_intent']}")
            if not e["amount_ok"]:
                parts.append(f"amount {e['gold_amount']} -> {e['pred_amount']}")
            if not e["category_ok"]:
                parts.append(f"category {e['gold_category']} -> {e['pred_category']}")
            lines.append(f"- \"{e['text']}\": " + "; ".join(parts))
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--split", choices=["dev", "test"], default="test")
    parser.add_argument("--label", default="final", help="tag used in the output file name")
    args = parser.parse_args()

    examples = load_examples(EVAL_DIR / f"nlu_{args.split}.jsonl")
    result = evaluate(examples)
    RESULTS_DIR.mkdir(exist_ok=True)
    out = RESULTS_DIR / f"nlu_{args.split}_{args.label}.json"
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    markdown = to_markdown(result, f"NLU evaluation - {args.split} set ({args.label})")
    out.with_suffix(".md").write_text(markdown + "\n", encoding="utf-8")
    print(markdown)
    print(f"\nSaved {out.relative_to(PROJECT_ROOT)} and {out.with_suffix('.md').relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
