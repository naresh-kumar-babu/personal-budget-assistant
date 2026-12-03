"""Synthetic personal finance data loading, normalization, and validation."""

from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_PATH = PROJECT_ROOT / "data" / "synthetic_transactions.csv"
DEFAULT_CATEGORIES_PATH = PROJECT_ROOT / "data" / "budget_categories.json"

_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%m/%d/%Y")
_CURRENCY_PATTERN = re.compile(r"(?:rs\.?|inr|usd|[$₹€, ])+", re.IGNORECASE)


@dataclass(frozen=True)
class Transaction:
    """Normalized personal finance transaction record."""

    transaction_id: str
    user_id: str
    date: str
    tx_type: str
    category: str
    amount: float
    description: str


def load_budget_categories(
    path: Path | str = DEFAULT_CATEGORIES_PATH,
) -> dict[str, Any]:
    """Load standard budget categories and alias mappings from JSON."""
    file_path = Path(path)
    with file_path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def parse_amount(raw_amount: str | float | int) -> float:
    """Parse a numeric or currency-prefixed amount string into a positive float."""
    if isinstance(raw_amount, (int, float)):
        value = float(raw_amount)
    elif isinstance(raw_amount, str):
        cleaned = _CURRENCY_PATTERN.sub("", raw_amount.strip())
        if not cleaned:
            raise ValueError(f"Empty or non-numeric amount: {raw_amount!r}")
        value = float(cleaned)
    else:
        raise ValueError(f"Unsupported amount type: {type(raw_amount).__name__}")

    if value <= 0:
        raise ValueError(f"Transaction amount must be positive, got {value}")
    return round(value, 2)


def normalize_date(raw_date: str) -> str:
    """Normalize supported date string formats into ISO YYYY-MM-DD."""
    cleaned = raw_date.strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    raise ValueError(f"Unrecognized date format: {raw_date!r}")


def normalize_category(
    raw_category: str,
    tx_type: str,
    categories_config: dict[str, Any],
) -> str:
    """Map category aliases/case variations to canonical category names."""
    cleaned = raw_category.strip()
    aliases: dict[str, str] = categories_config.get("category_aliases", {})
    alias_match = aliases.get(cleaned.lower())
    if alias_match:
        return alias_match

    valid_categories = (
        categories_config.get("income_categories", [])
        if tx_type == "income"
        else categories_config.get("essential_expense_categories", [])
        + categories_config.get("discretionary_expense_categories", [])
    )
    for canonical in valid_categories:
        if canonical.lower() == cleaned.lower():
            return canonical

    return "Other Income" if tx_type == "income" else "Other Expense"


def load_transactions(
    csv_path: Path | str = DEFAULT_DATA_PATH,
    categories_path: Path | str = DEFAULT_CATEGORIES_PATH,
    user_id: str | None = None,
) -> list[Transaction]:
    """Load and normalize synthetic transactions, optionally filtered by user_id."""
    categories_config = load_budget_categories(categories_path)
    transactions: list[Transaction] = []

    with Path(csv_path).open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            row_user_id = row["user_id"].strip()
            if user_id and row_user_id != user_id:
                continue

            tx_type = row["type"].strip().lower()
            if tx_type not in {"income", "expense"}:
                raise ValueError(f"Invalid transaction type: {row['type']!r}")

            transactions.append(
                Transaction(
                    transaction_id=row["transaction_id"].strip(),
                    user_id=row_user_id,
                    date=normalize_date(row["date"]),
                    tx_type=tx_type,
                    category=normalize_category(
                        row["category"], tx_type, categories_config
                    ),
                    amount=parse_amount(row["amount"]),
                    description=row.get("description", "").strip(),
                )
            )

    return transactions


def get_missing_essential_categories(
    transactions: list[Transaction],
    categories_config: dict[str, Any] | None = None,
) -> list[str]:
    """Return essential expense categories not yet present in the given transactions."""
    config = categories_config or load_budget_categories()
    essential = config.get("essential_expense_categories", [])
    present = {tx.category for tx in transactions if tx.tx_type == "expense"}
    return [cat for cat in essential if cat not in present]


def summarize_budget(transactions: list[Transaction]) -> dict[str, Any]:
    """Compute total income, total expenses, net balance, and category breakdown."""
    total_income = sum(tx.amount for tx in transactions if tx.tx_type == "income")
    total_expenses = sum(tx.amount for tx in transactions if tx.tx_type == "expense")

    expense_by_category: dict[str, float] = {}
    for tx in transactions:
        if tx.tx_type == "expense":
            expense_by_category[tx.category] = round(
                expense_by_category.get(tx.category, 0.0) + tx.amount, 2
            )

    return {
        "total_income": round(total_income, 2),
        "total_expenses": round(total_expenses, 2),
        "net_balance": round(total_income - total_expenses, 2),
        "expense_by_category": expense_by_category,
    }
