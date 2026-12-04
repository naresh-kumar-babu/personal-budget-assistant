"""Input preprocessing and entity extraction for personal budgeting."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from src.data_loader import load_budget_categories

_USER_ID_PATTERN = re.compile(r"\b(USR-\d{3})\b", re.IGNORECASE)
_AMOUNT_PATTERN = re.compile(
    r"(?:rs\.?|inr|usd|[$₹€])?\s*(-?\d[\d,]*(?:\.\d+)?)\s*(k)?\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ParsedUtterance:
    """Structured representation of a preprocessed user message."""

    raw_text: str
    cleaned_text: str
    intent: str
    amount: float | None = None
    category: str | None = None
    tx_type: str | None = None
    user_id: str | None = None
    entities: dict[str, Any] = field(default_factory=dict)


def preprocess_text(text: str) -> str:
    """Normalize whitespace while preserving currency symbols and numbers."""
    return re.sub(r"\s+", " ", text.strip())


def extract_user_id(text: str) -> str | None:
    """Extract a synthetic user profile ID like USR-001 if present."""
    match = _USER_ID_PATTERN.search(text)
    return match.group(1).upper() if match else None


def extract_amount(text: str) -> float | None:
    """Extract the first numeric amount from text, supporting currency prefixes and 'k'."""
    text_without_user_id = _USER_ID_PATTERN.sub("", text)
    for match in _AMOUNT_PATTERN.finditer(text_without_user_id):
        num_str = match.group(1).replace(",", "")
        multiplier = 1000.0 if match.group(2) else 1.0
        try:
            return round(float(num_str) * multiplier, 2)
        except ValueError:
            continue
    return None


def extract_category(
    text: str, categories_config: dict[str, Any] | None = None
) -> tuple[str | None, str | None]:
    """Identify a canonical category and its inferred transaction type ('income'/'expense')."""
    config = categories_config or load_budget_categories()
    lowered = text.lower()

    income_cats = set(config.get("income_categories", []))
    aliases: dict[str, str] = config.get("category_aliases", {})

    # Check longest alias phrases first to avoid partial shadowing
    for alias in sorted(aliases.keys(), key=len, reverse=True):
        if re.search(rf"\b{re.escape(alias)}\b", lowered):
            canonical = aliases[alias]
            tx_type = "income" if canonical in income_cats else "expense"
            return canonical, tx_type

    all_cats = (
        config.get("income_categories", [])
        + config.get("essential_expense_categories", [])
        + config.get("discretionary_expense_categories", [])
    )
    for canonical in all_cats:
        if re.search(rf"\b{re.escape(canonical.lower())}\b", lowered):
            tx_type = "income" if canonical in income_cats else "expense"
            return canonical, tx_type

    return None, None
