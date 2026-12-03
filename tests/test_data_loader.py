"""Unit tests for synthetic data loading, normalization, and budget summaries."""

import pytest

from src.data_loader import (
    get_missing_essential_categories,
    load_budget_categories,
    load_transactions,
    normalize_category,
    normalize_date,
    parse_amount,
    summarize_budget,
)


def test_load_all_synthetic_transactions():
    txs = load_transactions()
    assert len(txs) == 22
    assert all(tx.amount > 0 for tx in txs)


def test_filter_transactions_by_user_and_clean_messy_fields():
    txs = load_transactions(user_id="USR-002")
    assert len(txs) == 6
    by_id = {tx.transaction_id: tx for tx in txs}

    # Messy date '03/11/2026', category 'rent', and amount '₹16,500.00'
    assert by_id["TXN-0012"].date == "2026-11-03"
    assert by_id["TXN-0012"].category == "Housing"
    assert by_id["TXN-0012"].amount == 16500.00

    # Alias 'groceries' and 'Rs. 5400'
    assert by_id["TXN-0013"].category == "Food"
    assert by_id["TXN-0013"].amount == 5400.00


def test_missing_essential_categories_detection():
    config = load_budget_categories()

    usr1_txs = load_transactions(user_id="USR-001")
    assert get_missing_essential_categories(usr1_txs, config) == []

    usr2_txs = load_transactions(user_id="USR-002")
    assert get_missing_essential_categories(usr2_txs, config) == [
        "Utilities",
        "Healthcare",
        "Savings",
    ]

    usr3_txs = load_transactions(user_id="USR-003")
    assert get_missing_essential_categories(usr3_txs, config) == ["Healthcare"]


def test_summarize_budget_for_user():
    usr1_txs = load_transactions(user_id="USR-001")
    summary = summarize_budget(usr1_txs)

    assert summary["total_income"] == 87000.00
    assert summary["total_expenses"] == 55500.00
    assert summary["net_balance"] == 31500.00
    assert summary["expense_by_category"]["Food"] == 8600.00


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1500", 1500.0),
        ("₹16,500.50", 16500.5),
        ("Rs. 5400", 5400.0),
        ("$250.75", 250.75),
    ],
)
def test_parse_amount_valid(raw, expected):
    assert parse_amount(raw) == expected


@pytest.mark.parametrize("raw", ["0", "-100", "abc", ""])
def test_parse_amount_invalid(raw):
    with pytest.raises(ValueError):
        parse_amount(raw)


def test_normalize_date_invalid():
    with pytest.raises(ValueError):
        normalize_date("not-a-date")


def test_normalize_category_fallback():
    config = load_budget_categories()
    assert normalize_category("unknown_item", "expense", config) == "Other Expense"
    assert normalize_category("bonus_gift", "income", config) == "Other Income"
