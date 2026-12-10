"""Input preprocessing, intent classification, and entity extraction for budgeting."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from src.data_loader import load_budget_categories

_USER_ID_PATTERN = re.compile(r"\b(USR-\d{3})\b", re.IGNORECASE)
_AMOUNT_PATTERN = re.compile(
    r"(?:rs\.?|inr|usd|[$₹€])?\s*(-?\d[\d,]*(?:\.\d+)?)\s*(k|lakhs?|lacs?)?\b",
    re.IGNORECASE,
)
_MULTIPLIERS = {"k": 1_000.0, "lakh": 100_000.0, "lakhs": 100_000.0, "lac": 100_000.0, "lacs": 100_000.0}

_REVISION_KEYWORDS = (
    "change",
    "update",
    "revise",
    "modify",
    "correct",
    "actually",
    "instead",
    "set",
    "went up",
    "went down",
    "increased",
    "decreased",
    "reduced",
)
# Conversational correction markers; they signal a revision only with an amount.
_CORRECTION_MARKERS = re.compile(
    r"^\s*(no|nope|sorry|oops|wait)\b|\bi meant\b", re.IGNORECASE
)
_ADVICE_KEYWORDS = (
    "advice",
    "advise",
    "recommend",
    "recommendation",
    "recommendations",
    "suggest",
    "suggestion",
    "suggestions",
    "tip",
    "tips",
    "cut back",
    "cut down",
    "save more",
)
_SUMMARY_KEYWORDS = (
    "summary",
    "balance",
    "total",
    "overview",
    "report",
    "how much",
    "saving",
    "breakdown",
    "status",
    "left over",
    "leftover",
)
_MISSING_KEYWORDS = (
    "missing",
    "incomplete",
    "forgot",
    "forget",
    "forgotten",
    "left out",
    "not entered",
    "not added",
    "haven't entered",
    "haven't added",
)
_INCOME_KEYWORDS = (
    "income",
    "earn",
    "earned",
    "salary",
    "paycheck",
    "freelance",
    "bonus",
    "dividend",
    "stipend",
    "received",
)
_EXPENSE_KEYWORDS = (
    "spend",
    "spent",
    "expense",
    "pay",
    "paid",
    "cost",
    "bill",
    "rent",
    "groceries",
    "budget",
)
_SKIP_KEYWORDS = (
    "skip",
    "none",
    "no",
    "not applicable",
    "n/a",
    "pass",
    "don't have",
    "do not have",
    "doesn't apply",
    "does not apply",
)
_GREETING_KEYWORDS = ("hi", "hello", "hey", "help", "start")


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
        multiplier = _MULTIPLIERS.get((match.group(2) or "").lower(), 1.0)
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


def _contains_any(text: str, keywords: tuple[str, ...]) -> bool:
    lowered = text.lower()
    return any(re.search(rf"\b{re.escape(kw)}\b", lowered) for kw in keywords)


def parse_utterance(
    text: str, categories_config: dict[str, Any] | None = None
) -> ParsedUtterance:
    """Classify user intent and extract budgeting entities from an utterance."""
    cleaned = preprocess_text(text)
    if not cleaned:
        return ParsedUtterance(raw_text=text, cleaned_text="", intent="unknown")

    config = categories_config or load_budget_categories()
    user_id = extract_user_id(cleaned)
    amount = extract_amount(cleaned)
    category, inferred_type = extract_category(cleaned, config)

    # Rules are ordered from most to least specific; the first match wins.
    if user_id and ("load" in cleaned.lower() or "switch" in cleaned.lower() or "profile" in cleaned.lower()):
        intent = "load_profile"
    elif _contains_any(cleaned, _SKIP_KEYWORDS) and amount is None and category is None:
        intent = "skip_category"
    elif _contains_any(cleaned, _ADVICE_KEYWORDS) and amount is None:
        intent = "get_advice"
    elif _contains_any(cleaned, _MISSING_KEYWORDS):
        intent = "check_missing"
    elif _contains_any(cleaned, _SUMMARY_KEYWORDS) and amount is None:
        intent = "query_summary"
    elif _contains_any(cleaned, _REVISION_KEYWORDS) and (amount is not None or category is not None):
        intent = "revise_amount"
    elif _CORRECTION_MARKERS.search(cleaned) and amount is not None:
        intent = "revise_amount"
    elif inferred_type == "income" or (_contains_any(cleaned, _INCOME_KEYWORDS) and amount is not None):
        intent = "add_income"
        inferred_type = "income"
    elif inferred_type == "expense" or (_contains_any(cleaned, _EXPENSE_KEYWORDS) and amount is not None):
        intent = "add_expense"
        inferred_type = "expense"
    elif amount is not None:
        intent = "provide_amount"
    elif _contains_any(cleaned, _GREETING_KEYWORDS):
        intent = "greeting"
    else:
        intent = "unknown"

    return ParsedUtterance(
        raw_text=text,
        cleaned_text=cleaned,
        intent=intent,
        amount=amount,
        category=category,
        tx_type=inferred_type,
        user_id=user_id,
        entities={
            "amount": amount,
            "category": category,
            "tx_type": inferred_type,
            "user_id": user_id,
        },
    )
