"""Tests for Indian-style rupee formatting."""

import pytest

from src.formatting import format_inr, group_indian


@pytest.mark.parametrize(
    ("value", "expected"),
    [(0, "0"), (999, "999"), (1000, "1,000"), (150000, "1,50,000"), (12345678, "1,23,45,678"), (-2500, "-2,500")],
)
def test_group_indian(value, expected):
    assert group_indian(value) == expected


def test_format_inr():
    assert format_inr(150000) == "Rs 1,50,000.00"
    assert format_inr(12345678.5) == "Rs 1,23,45,678.50"
    assert format_inr(99.999) == "Rs 100.00"  # rounding carries into the integer part
    assert format_inr(-2500, decimals=0) == "Rs -2,500"
