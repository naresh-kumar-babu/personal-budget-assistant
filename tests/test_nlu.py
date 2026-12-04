"""Unit tests for NLU preprocessing, intent classification, and entity extraction."""

from src.nlu import extract_amount, extract_category, parse_utterance, preprocess_text


def test_preprocess_text():
    assert preprocess_text("   My   rent   is  15000  ") == "My rent is 15000"


def test_extract_amount_formats():
    assert extract_amount("I spent ₹16,500.50 on rent") == 16500.50
    assert extract_amount("My salary is Rs. 75k") == 75000.0
    assert extract_amount("Load profile USR-002") is None
    assert extract_amount("I spent -500 on food") == -500.0


def test_extract_category_aliases():
    assert extract_category("Paid 4500 for groceries") == ("Food", "expense")
    assert extract_category("Monthly salary is 60000") == ("Salary", "income")
    assert extract_category("No category mentioned") == (None, None)


def test_parse_utterance_intents():
    p_income = parse_utterance("My monthly salary is 80000")
    assert p_income.intent == "add_income"
    assert p_income.amount == 80000.0
    assert p_income.category == "Salary"

    p_expense = parse_utterance("I spent 3200 on electricity")
    assert p_expense.intent == "add_expense"
    assert p_expense.amount == 3200.0
    assert p_expense.category == "Utilities"

    p_revise = parse_utterance("Change my rent to 18000")
    assert p_revise.intent == "revise_amount"
    assert p_revise.amount == 18000.0
    assert p_revise.category == "Housing"

    p_summary = parse_utterance("Show my budget summary")
    assert p_summary.intent == "query_summary"

    p_missing = parse_utterance("What categories are missing?")
    assert p_missing.intent == "check_missing"

    p_profile = parse_utterance("Load profile USR-002")
    assert p_profile.intent == "load_profile"
    assert p_profile.user_id == "USR-002"

    p_amount_only = parse_utterance("2500")
    assert p_amount_only.intent == "provide_amount"
    assert p_amount_only.amount == 2500.0

    p_skip = parse_utterance("skip")
    assert p_skip.intent == "skip_category"
