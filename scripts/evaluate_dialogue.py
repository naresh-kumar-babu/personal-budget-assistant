"""End-to-end dialogue evaluation, transcripts and test-results table.

Usage::

    python -m scripts.evaluate_dialogue              # 5 timed repetitions (default)
    python -m scripts.evaluate_dialogue --repeats 10

Each scenario in ``data/eval/dialogue_scenarios.json`` is replayed through a
fresh ``DialogueManager``. For every scenario we check:

* **turn action accuracy** - the system action at each turn equals the expected action,
* **task success** - the final dialogue state (profile, income, expenses, skipped
  categories) equals the expected state and, where given, the last reply contains
  the expected text. A scenario passes only if every turn action and the final
  state are correct.

Latency is measured with ``time.perf_counter`` around ``DialogueManager.handle``
for every turn. The full scenario set is replayed ``--repeats`` times after one
untimed warm-up run, and the mean, median, p95 and max per-turn latency are reported.

Outputs:
  results/dialogue_eval.json   machine-readable metrics and environment
  docs/transcripts.md          full conversation transcripts with labels
  docs/test_results.md         scenario test table (expected vs actual, PASS/FAIL)
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.data_loader import PROJECT_ROOT
from src.dialogue_manager import DialogueManager

SCENARIOS_PATH = PROJECT_ROOT / "data" / "eval" / "dialogue_scenarios.json"
RESULTS_DIR = PROJECT_ROOT / "results"
DOCS_DIR = PROJECT_ROOT / "docs"
PLACEHOLDERS = {"LONG_INPUT_600": "x " * 300}


def load_scenarios(path: Path = SCENARIOS_PATH) -> list[dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8"))


def _user_text(turn: dict[str, Any]) -> str:
    return PLACEHOLDERS.get(turn["user"], turn["user"])


def run_scenario(scenario: dict[str, Any]) -> dict[str, Any]:
    dm = DialogueManager()
    turns = []
    latencies = []
    for turn in scenario["turns"]:
        text = _user_text(turn)
        start = time.perf_counter()
        reply = dm.handle(text)
        latencies.append((time.perf_counter() - start) * 1000.0)
        turns.append(
            {
                "user": turn["user"],
                "bot": reply.text,
                "intent": reply.intent,
                "action": reply.action,
                "expected_action": turn["expect_action"],
                "action_ok": reply.action == turn["expect_action"],
            }
        )

    state = dm.state
    expected = scenario["expected_final"]
    checks: dict[str, bool] = {}
    if "user_id" in expected:
        checks["user_id"] = state.user_id == expected["user_id"]
    checks["income"] = _amounts_equal(state.income, expected.get("income", {}))
    checks["expenses"] = _amounts_equal(state.expenses, expected.get("expenses", {}))
    if "skipped" in expected:
        checks["skipped"] = state.skipped == set(expected["skipped"])
    if "expect_final_reply_contains" in scenario:
        checks["final_reply"] = scenario["expect_final_reply_contains"] in turns[-1]["bot"]

    state_ok = all(checks.values())
    actions_ok = all(t["action_ok"] for t in turns)
    return {
        "id": scenario["id"],
        "category": scenario["category"],
        "title": scenario["title"],
        "expected_behaviour": scenario["expected_behaviour"],
        "turns": turns,
        "checks": checks,
        "final_state": {
            "user_id": state.user_id,
            "income": state.income,
            "expenses": state.expenses,
            "skipped": sorted(state.skipped),
            "revisions": state.revisions,
        },
        "expected_final": expected,
        "state_ok": state_ok,
        "actions_ok": actions_ok,
        "passed": state_ok and actions_ok,
        "latencies_ms": latencies,
    }


def _amounts_equal(actual: dict[str, float], expected: dict[str, float]) -> bool:
    return set(actual) == set(expected) and all(
        abs(actual[k] - expected[k]) < 0.005 for k in expected
    )


def environment() -> dict[str, Any]:
    return {
        "python": sys.version.split()[0],
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor() or "unknown",
        "cpu_count": os.cpu_count(),
        "timestamp_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    k = (len(ordered) - 1) * pct
    lo, hi = int(k), min(int(k) + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def evaluate(repeats: int) -> dict[str, Any]:
    scenarios = load_scenarios()
    for scenario in scenarios:  # untimed warm-up (imports, file caches)
        run_scenario(scenario)

    runs = [[run_scenario(s) for s in scenarios] for _ in range(repeats)]
    first = runs[0]
    # Behaviour is deterministic; verify that every repetition agrees.
    consistent = all(
        [r["passed"] for r in run] == [r["passed"] for r in first] for run in runs
    )

    all_latencies = [lat for run in runs for r in run for lat in r["latencies_ms"]]
    per_run_means = [
        statistics.mean([lat for r in run for lat in r["latencies_ms"]]) for run in runs
    ]
    total_turns = sum(len(r["turns"]) for r in first)
    use_cases = [r for r in first if r["category"] == "Use case"]

    metrics = {
        "scenarios": len(first),
        "scenarios_passed": sum(r["passed"] for r in first),
        "task_success_rate": round(sum(r["state_ok"] for r in first) / len(first), 4),
        "scenario_pass_rate": round(sum(r["passed"] for r in first) / len(first), 4),
        "use_case_pass_rate": round(sum(r["passed"] for r in use_cases) / len(use_cases), 4),
        "turns": total_turns,
        "turn_action_accuracy": round(
            sum(t["action_ok"] for r in first for t in r["turns"]) / total_turns, 4
        ),
        "avg_turns_per_scenario": round(total_turns / len(first), 2),
        "latency_ms": {
            "repeats": repeats,
            "timed_turns": len(all_latencies),
            "mean": round(statistics.mean(all_latencies), 4),
            "median": round(statistics.median(all_latencies), 4),
            "p95": round(percentile(all_latencies, 0.95), 4),
            "max": round(max(all_latencies), 4),
            "run_mean_stdev": round(statistics.stdev(per_run_means), 4) if repeats > 1 else 0.0,
        },
        "deterministic_across_repeats": consistent,
    }
    return {"metrics": metrics, "environment": environment(), "scenarios": first}


# ----------------------------------------------------------------- rendering
def _md_escape(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", "<br>")


def _display_user(text: str) -> str:
    if text == "LONG_INPUT_600":
        return "<600-character input: 'x x x ...'>"
    return text if text.strip() else f"<{'empty' if not text else 'whitespace-only'} input>"


def render_transcripts(result: dict[str, Any]) -> str:
    lines = [
        "# Conversation Transcripts",
        "",
        "Generated by `python -m scripts.evaluate_dialogue` from "
        "`data/eval/dialogue_scenarios.json`. Every line below is real system output. "
        "`[intent / action]` shows the NLU intent and the dialogue manager's chosen action.",
        "",
    ]
    for r in result["scenarios"]:
        status = "PASS" if r["passed"] else "FAIL"
        lines += [f"## {r['id']} - {r['title']} ({status})", "", f"*Expected:* {r['expected_behaviour']}", ""]
        lines.append("```text")
        for i, t in enumerate(r["turns"], 1):
            lines.append(f"[{i}] User: {_display_user(t['user'])}")
            bot_lines = t["bot"].split("\n")
            lines.append(f"    Bot:  {bot_lines[0]}")
            lines += [f"          {b}" for b in bot_lines[1:]]
            lines.append(f"          [{t['intent']} / {t['action']}]")
        lines.append("```")
        fs = r["final_state"]
        lines += [
            "",
            "Final state: "
            f"profile={fs['user_id']}, income={json.dumps(fs['income'])}, "
            f"expenses={json.dumps(fs['expenses'])}, skipped={fs['skipped']}",
            "",
        ]
    return "\n".join(lines)


def render_test_results(result: dict[str, Any]) -> str:
    m = result["metrics"]
    env = result["environment"]
    lines = [
        "# Scenario Test Results",
        "",
        "Generated by `python -m scripts.evaluate_dialogue`. Each test replays a full "
        "conversation; it passes only if **every turn's action** and the **final dialogue "
        "state** match the expected values.",
        "",
        f"**Summary:** {m['scenarios_passed']}/{m['scenarios']} scenarios passed, "
        f"turn action accuracy {m['turn_action_accuracy']:.1%} over {m['turns']} turns, "
        f"mean turn latency {m['latency_ms']['mean']:.3f} ms "
        f"(p95 {m['latency_ms']['p95']:.3f} ms, {m['latency_ms']['repeats']} repeats).",
        "",
        f"Environment: Python {env['python']} on {env['platform']}, run at {env['timestamp_utc']}.",
        "",
        "| ID | Type | Test | Input (turns) | Expected | Actual | Result |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in result["scenarios"]:
        inputs = " → ".join(f"\"{_display_user(t['user'])}\"" for t in r["turns"])
        mismatches = [
            f"turn {i}: expected {t['expected_action']}, got {t['action']}"
            for i, t in enumerate(r["turns"], 1)
            if not t["action_ok"]
        ] + [f"{k} mismatch" for k, ok in r["checks"].items() if not ok]
        fs = r["final_state"]
        actual = (
            f"Actions: {', '.join(t['action'] for t in r['turns'])}. "
            f"Final: income={json.dumps(fs['income'])}, expenses={json.dumps(fs['expenses'])}"
            + (f", skipped={fs['skipped']}" if fs["skipped"] else "")
            + (f", profile={fs['user_id']}" if fs["user_id"] else "")
        )
        if mismatches:
            actual += ". MISMATCH: " + "; ".join(mismatches)
        lines.append(
            "| {id} | {cat} | {title} | {inp} | {exp} | {act} | {res} |".format(
                id=r["id"],
                cat=r["category"],
                title=_md_escape(r["title"]),
                inp=_md_escape(inputs),
                exp=_md_escape(r["expected_behaviour"]),
                act=_md_escape(actual),
                res="PASS" if r["passed"] else "**FAIL**",
            )
        )
    return "\n".join(lines) + "\n"


def to_markdown_summary(result: dict[str, Any]) -> str:
    m = result["metrics"]
    lat = m["latency_ms"]
    return "\n".join(
        [
            "| Metric | Value |",
            "|---|---|",
            f"| Scenarios passed | {m['scenarios_passed']}/{m['scenarios']} |",
            f"| Use cases passed | {m['use_case_pass_rate']:.0%} |",
            f"| Task success rate (final state correct) | {m['task_success_rate']:.1%} |",
            f"| Turn action accuracy | {m['turn_action_accuracy']:.1%} ({m['turns']} turns) |",
            f"| Avg turns per scenario | {m['avg_turns_per_scenario']} |",
            f"| Latency per turn: mean / median / p95 / max (ms) | "
            f"{lat['mean']:.3f} / {lat['median']:.3f} / {lat['p95']:.3f} / {lat['max']:.3f} |",
            f"| Std. dev. of per-repeat mean latency (ms) | {lat['run_mean_stdev']:.4f} |",
            f"| Repeats / timed turns | {lat['repeats']} / {lat['timed_turns']} |",
            f"| Deterministic across repeats | {m['deterministic_across_repeats']} |",
        ]
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="End-to-end dialogue evaluation")
    parser.add_argument("--repeats", type=int, default=5, help="timed repetitions (>=1)")
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be at least 1")

    result = evaluate(args.repeats)
    RESULTS_DIR.mkdir(exist_ok=True)
    DOCS_DIR.mkdir(exist_ok=True)
    (RESULTS_DIR / "dialogue_eval.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (DOCS_DIR / "transcripts.md").write_text(render_transcripts(result), encoding="utf-8")
    (DOCS_DIR / "test_results.md").write_text(render_test_results(result), encoding="utf-8")

    print(to_markdown_summary(result))
    for r in result["scenarios"]:
        if not r["passed"]:
            print(f"\nFAILED {r['id']}: checks={r['checks']}")
            for i, t in enumerate(r["turns"], 1):
                if not t["action_ok"]:
                    print(f"  turn {i} '{t['user']}': expected {t['expected_action']}, got {t['action']}")
    print("\nWrote results/dialogue_eval.json, docs/transcripts.md, docs/test_results.md")


if __name__ == "__main__":
    main()
