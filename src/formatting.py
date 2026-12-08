"""Shared formatting helpers for user-facing amounts."""

from __future__ import annotations


def group_indian(integer_part: int) -> str:
    """Group digits the Indian way: 1234567 -> '12,34,567'."""
    digits = str(abs(integer_part))
    if len(digits) <= 3:
        grouped = digits
    else:
        head, tail = digits[:-3], digits[-3:]
        pairs = []
        while len(head) > 2:
            pairs.insert(0, head[-2:])
            head = head[:-2]
        grouped = ",".join(([head] if head else []) + pairs) + "," + tail
    return ("-" if integer_part < 0 else "") + grouped


def format_inr(amount: float, decimals: int = 2) -> str:
    """Format an amount as rupees with Indian digit grouping, e.g. 'Rs 1,50,000.00'."""
    sign = "-" if round(amount, decimals) < 0 else ""
    integer_text, _, fraction = f"{abs(amount):.{decimals}f}".partition(".")
    text = group_indian(int(integer_text)) + (f".{fraction}" if fraction else "")
    return f"Rs {sign}{text}"
