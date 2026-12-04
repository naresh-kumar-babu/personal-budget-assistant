"""Unit tests for NLU preprocessing and entity extraction."""

from src.nlu import extract_amount, extract_category, extract_user_id, preprocess_text


def test_preprocess_text():
    assert preprocess_text("   My   rent   is  15000  ") == "My rent is 15000"


def test_extract_amount_formats():
    assert extract_amount("I spent ₹16,500.50 on rent") == 16500.50
    assert extract_amount("My salary is Rs. 75k") == 75000.0
    assert extract_amount("Load profile USR-002") is None
    assert extract_amount("I spent -500 on food") == -500.0


def test_extract_user_id():
    assert extract_user_id("Load profile usr-002") == "USR-002"
    assert extract_user_id("No profile here") is None


def test_extract_category_aliases():
    assert extract_category("Paid 4500 for groceries") == ("Food", "expense")
    assert extract_category("Monthly salary is 60000") == ("Salary", "income")
    assert extract_category("No category mentioned") == (None, None)
