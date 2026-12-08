"""Unit tests for the 50/30/20 budget advisor and its dialogue integration."""

import pytest

from src.advisor import analyze_budget, classify_categories, format_advice
from src.data_loader import load_budget_categories
from src.dialogue_manager import DialogueManager


@pytest.fixture(scope="module")
def config():
    return load_budget_categories()


def codes(analysis):
    return {f.code for f in analysis.findings}


def test_classify_needs_wants_savings(config):
    needs, wants, savings = classify_categories(
        {"Housing": 10000, "Food": 5000, "Shopping": 3000, "Other Expense": 500, "Savings": 4000},
        config,
    )
    assert (needs, wants, savings) == (15000, 3500, 4000)


def test_balanced_budget_is_on_track(config):
    analysis = analyze_budget(
        {"Salary": 100000},
        {"Housing": 25000, "Food": 15000, "Utilities": 5000, "Shopping": 20000, "Savings": 25000},
        config,
    )
    assert codes(analysis) == {"on_track"}
    assert analysis.savings_rate == pytest.approx(0.25)
    assert "surplus" in analysis.recommendations[0]


def test_low_savings_with_surplus_recommends_exact_transfer(config):
    analysis = analyze_budget({"Salary": 87000}, {"Housing": 22000, "Savings": 15000}, config)
    assert "savings_low" in codes(analysis)
    # 20% of 87,000 = 17,400 -> gap of 2,400
    assert "Move Rs 2,400" in analysis.recommendations[0]


def test_deficit_suggests_cuts_from_largest_wants_first(config):
    analysis = analyze_budget(
        {"Salary": 30000},
        {"Housing": 14000, "Food": 8000, "Shopping": 6000, "Entertainment": 4000},
        config,
    )
    assert "deficit" in codes(analysis)
    assert analysis.surplus == -2000
    assert analysis.recommendations[0] == "To close the deficit, reduce Shopping by Rs 2,000."


def test_deficit_larger_than_wants_points_to_essentials(config):
    analysis = analyze_budget({"Salary": 20000}, {"Housing": 22000, "Shopping": 1000}, config)
    rec = analysis.recommendations[0]
    assert "Shopping by Rs 1,000" in rec and "another Rs 2,000 in essential costs" in rec


def test_housing_and_wants_thresholds(config):
    analysis = analyze_budget(
        {"Salary": 50000}, {"Housing": 20000, "Shopping": 18000, "Savings": 10000}, config
    )
    assert {"housing_high", "wants_high"} <= codes(analysis)
    assert any("Housing is Rs 5,000 above" in r for r in analysis.recommendations)
    assert any("Shopping by Rs 3,000" in r for r in analysis.recommendations)


def test_no_income(config):
    analysis = analyze_budget({}, {"Housing": 1000}, config)
    assert codes(analysis) == {"no_income"}


def test_format_advice_includes_disclaimer_and_deficit(config):
    text = format_advice(analyze_budget({"Salary": 10000}, {"Housing": 12000}, config))
    assert "Deficit Rs 2,000" in text
    assert "not personal financial advice" in text


def test_dialogue_advice_flow():
    dm = DialogueManager()
    assert "income" in dm.handle("any advice?").text  # no income yet
    dm.handle("Load profile USR-001")
    reply = dm.handle("how can I save more money?")
    assert reply.action == "advice"
    assert "Move Rs 2,400" in reply.text
