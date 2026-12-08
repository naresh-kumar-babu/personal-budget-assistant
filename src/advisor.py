"""Budget analysis and actionable recommendations.

The advisor turns the collected budget into something the user can act on. It
uses two widely used, transparent personal-finance rules of thumb:

* the **50/30/20 guideline** - about 50% of take-home income on needs, 30% on
  wants and 20% on savings (popularised by E. Warren and A. W. Tyagi,
  *All Your Worth*, 2005);
* the **30% housing guideline** - housing costs should stay at or below about
  30% of income.

Categories are mapped with ``budget_categories.json``: essential categories
(except Savings) are *needs*, discretionary categories and anything unmapped are
*wants*, and the Savings category is *savings*. Any unallocated surplus is
reported separately because it can be moved into savings.

These are educational guidelines on synthetic data, not personalised financial
advice; the assistant says so in its reply.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from src.formatting import format_inr

NEEDS_TARGET = 0.50
WANTS_TARGET = 0.30
SAVINGS_TARGET = 0.20
HOUSING_MAX = 0.30

DISCLAIMER = "(Guidance is based on general 50/30/20 rules of thumb, not personal financial advice.)"


@dataclass(frozen=True)
class Finding:
    """One observation about the budget. ``severity`` is critical, warning or ok."""

    severity: str
    code: str
    message: str


@dataclass
class BudgetAnalysis:
    total_income: float
    total_expenses: float
    needs: float
    wants: float
    savings: float
    surplus: float
    findings: list[Finding] = field(default_factory=list)
    recommendations: list[str] = field(default_factory=list)

    def share(self, amount: float) -> float:
        return amount / self.total_income if self.total_income else 0.0

    @property
    def savings_rate(self) -> float:
        """Share of income saved, counting the Savings category only."""
        return self.share(self.savings)

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_income": self.total_income,
            "total_expenses": self.total_expenses,
            "needs": self.needs,
            "wants": self.wants,
            "savings": self.savings,
            "surplus": self.surplus,
            "needs_share": round(self.share(self.needs), 4),
            "wants_share": round(self.share(self.wants), 4),
            "savings_share": round(self.savings_rate, 4),
            "findings": [f.__dict__ for f in self.findings],
            "recommendations": list(self.recommendations),
        }


def _money(amount: float) -> str:
    return format_inr(amount, decimals=0)


def _round_up(amount: float, step: int = 100) -> float:
    """Round a suggested change up to a friendly multiple of ``step``."""
    return float(-(-amount // step) * step)


def classify_categories(
    expenses: dict[str, float], config: dict[str, Any]
) -> tuple[float, float, float]:
    """Split expenses into (needs, wants, savings) totals."""
    essentials = set(config.get("essential_expense_categories", []))
    needs = wants = savings = 0.0
    for category, amount in expenses.items():
        if category == "Savings":
            savings += amount
        elif category in essentials:
            needs += amount
        else:
            wants += amount
    return round(needs, 2), round(wants, 2), round(savings, 2)


def analyze_budget(
    income: dict[str, float], expenses: dict[str, float], config: dict[str, Any]
) -> BudgetAnalysis:
    """Analyze a budget and produce findings plus concrete, amount-based recommendations."""
    total_income = round(sum(income.values()), 2)
    total_expenses = round(sum(expenses.values()), 2)
    needs, wants, savings = classify_categories(expenses, config)
    analysis = BudgetAnalysis(
        total_income=total_income,
        total_expenses=total_expenses,
        needs=needs,
        wants=wants,
        savings=savings,
        surplus=round(total_income - total_expenses, 2),
    )
    if total_income <= 0:
        analysis.findings.append(
            Finding("critical", "no_income", "No income has been recorded yet.")
        )
        analysis.recommendations.append(
            "Tell me your monthly income first, e.g. 'My salary is 60000'."
        )
        return analysis

    discretionary = sorted(
        (
            (cat, amt)
            for cat, amt in expenses.items()
            if cat != "Savings" and cat not in config.get("essential_expense_categories", [])
        ),
        key=lambda kv: kv[1],
        reverse=True,
    )

    # 1. Deficit: spending more than earning is the most urgent problem.
    if analysis.surplus < 0:
        deficit = -analysis.surplus
        analysis.findings.append(
            Finding(
                "critical",
                "deficit",
                f"Your expenses exceed your income by {_money(deficit)} per month.",
            )
        )
        analysis.recommendations.append(_cut_plan(deficit, discretionary, "close the deficit"))

    # 2. Needs and housing.
    needs_share = analysis.share(needs)
    if needs_share > NEEDS_TARGET:
        analysis.findings.append(
            Finding(
                "warning",
                "needs_high",
                f"Needs take {needs_share:.0%} of income (guideline: {NEEDS_TARGET:.0%}).",
            )
        )
    housing = expenses.get("Housing", 0.0)
    housing_share = analysis.share(housing)
    if housing_share > HOUSING_MAX:
        target = HOUSING_MAX * total_income
        analysis.findings.append(
            Finding(
                "warning",
                "housing_high",
                f"Housing is {housing_share:.0%} of income (guideline: at most {HOUSING_MAX:.0%}).",
            )
        )
        analysis.recommendations.append(
            f"Housing is {_money(housing - target)} above the 30% guideline "
            f"({_money(target)}); consider a cheaper option or sharing costs when you can."
        )

    # 3. Wants.
    wants_share = analysis.share(wants)
    if wants_share > WANTS_TARGET:
        excess = wants - WANTS_TARGET * total_income
        analysis.findings.append(
            Finding(
                "warning",
                "wants_high",
                f"Wants take {wants_share:.0%} of income (guideline: {WANTS_TARGET:.0%}).",
            )
        )
        if analysis.surplus >= 0:  # the deficit plan already covers cuts otherwise
            analysis.recommendations.append(
                _cut_plan(excess, discretionary, "bring wants down to 30%")
            )

    # 4. Savings.
    target_savings = SAVINGS_TARGET * total_income
    if analysis.savings_rate < SAVINGS_TARGET:
        gap = target_savings - savings
        analysis.findings.append(
            Finding(
                "warning",
                "savings_low",
                f"You save {analysis.savings_rate:.0%} of income (target: {SAVINGS_TARGET:.0%}).",
            )
        )
        if analysis.surplus >= gap:
            analysis.recommendations.append(
                f"Move {_money(_round_up(gap))} of your unallocated surplus into Savings "
                f"each month to reach the 20% target ({_money(target_savings)})."
            )
        elif analysis.surplus > 0:
            analysis.recommendations.append(
                f"Put your {_money(analysis.surplus)} surplus into Savings, then find "
                f"{_money(_round_up(gap - analysis.surplus))} more to reach 20%."
            )
        elif analysis.surplus == 0:
            analysis.recommendations.append(
                _cut_plan(gap, discretionary, "reach the 20% savings target")
            )
        else:
            analysis.recommendations.append(
                f"Once the deficit is closed, build savings up towards "
                f"{_money(target_savings)} per month (20% of income)."
            )
    elif analysis.surplus > 0:
        analysis.recommendations.append(
            f"You meet the savings target; your remaining {_money(analysis.surplus)} "
            "surplus could build an emergency fund or go towards a goal."
        )

    if not any(f.severity in {"critical", "warning"} for f in analysis.findings):
        analysis.findings.append(
            Finding("ok", "on_track", "Your budget is within the 50/30/20 guideline.")
        )
    return analysis


def _cut_plan(amount: float, discretionary: list[tuple[str, float]], goal: str) -> str:
    """Suggest cuts from the largest discretionary categories to free ``amount``."""
    amount = _round_up(amount)
    if not discretionary:
        return (
            f"You need to free up about {_money(amount)} per month to {goal}; "
            "since there is no discretionary spending, review your essential costs."
        )
    parts: list[str] = []
    remaining = amount
    for category, value in discretionary:
        if remaining <= 0:
            break
        cut = min(value, remaining)
        parts.append(f"{category} by {_money(cut)}")
        remaining -= cut
    text = f"To {goal}, reduce " + ", ".join(parts)
    if remaining > 0:
        text += f", and find another {_money(remaining)} in essential costs"
    return text + "."


def format_advice(analysis: BudgetAnalysis) -> str:
    """Render an analysis as a short, readable reply."""
    lines = ["Budget check (50/30/20 guideline):"]
    if analysis.total_income > 0:
        balance = (
            f"Unallocated {_money(analysis.surplus)}"
            if analysis.surplus >= 0
            else f"Deficit {_money(-analysis.surplus)}"
        )
        lines.append(
            f"  Needs {_money(analysis.needs)} ({analysis.share(analysis.needs):.0%}) | "
            f"Wants {_money(analysis.wants)} ({analysis.share(analysis.wants):.0%}) | "
            f"Savings {_money(analysis.savings)} ({analysis.savings_rate:.0%}) | {balance}"
        )
    icons = {"critical": "[!]", "warning": "[*]", "ok": "[ok]"}
    for finding in analysis.findings:
        lines.append(f"  {icons[finding.severity]} {finding.message}")
    if analysis.recommendations:
        lines.append("Recommendations:")
        for i, rec in enumerate(analysis.recommendations, 1):
            lines.append(f"  {i}. {rec}")
    lines.append(DISCLAIMER)
    return "\n".join(lines)
