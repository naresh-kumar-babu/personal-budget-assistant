"""Dialogue state: everything the assistant remembers between two messages.

The state holds the budget itself (income, expenses, skipped categories) and the
conversational context (last category discussed, the one open question, revision
log, turn history). It contains no dialogue logic, and it converts to and from
plain JSON types so ``src/persistence.py`` can save and resume a conversation.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

# Kinds of open question. At most one is pending at any time.
AWAITING_AMOUNT = "awaiting_amount"  # category known, amount missing
AWAITING_CATEGORY = "awaiting_category"  # amount known, category missing
AWAITING_MISSING = "awaiting_missing"  # the bot asked about a missing essential
AWAITING_REVISION_TARGET = "awaiting_revision_target"  # new amount known, but for what?
CONFIRM_REPLACE = "confirm_replace"  # category already has an amount

PENDING_KINDS = frozenset(
    {
        AWAITING_AMOUNT,
        AWAITING_CATEGORY,
        AWAITING_MISSING,
        AWAITING_REVISION_TARGET,
        CONFIRM_REPLACE,
    }
)


@dataclass
class PendingAction:
    """The question the bot is waiting on, plus what it already knows."""

    kind: str
    category: str | None = None
    tx_type: str | None = None
    amount: float | None = None
    is_revision: bool = False  # AWAITING_AMOUNT only: the answer overwrites the old amount
    attempts: int = 0  # unusable answers so far

    def __post_init__(self) -> None:
        if self.kind not in PENDING_KINDS:
            raise ValueError(f"unknown pending question kind: {self.kind!r}")


@dataclass
class Turn:
    """One exchange: what the user said, the reply, and how it was handled."""

    user: str
    bot: str
    intent: str
    action: str


@dataclass
class DialogueState:
    """Complete state of one conversation."""

    user_id: str | None = None
    income: dict[str, float] = field(default_factory=dict)
    expenses: dict[str, float] = field(default_factory=dict)
    skipped: set[str] = field(default_factory=set)
    last_category: str | None = None
    pending: PendingAction | None = None
    income_prompted: bool = False
    revisions: list[dict[str, Any]] = field(default_factory=list)
    history: list[Turn] = field(default_factory=list)

    # ------------------------------------------------------------- budget access
    def bucket(self, tx_type: str) -> dict[str, float]:
        """Return the dictionary that stores amounts of this transaction type."""
        return self.income if tx_type == "income" else self.expenses

    def is_empty(self) -> bool:
        return not self.income and not self.expenses

    def set_amount(self, category: str, tx_type: str, amount: float) -> None:
        """Store an amount, logging a revision when it overwrites a different one."""
        bucket = self.bucket(tx_type)
        old = bucket.get(category)
        if old is not None and old != amount:
            self.revisions.append(
                {"category": category, "tx_type": tx_type, "old": old, "new": amount}
            )
        bucket[category] = amount
        self.skipped.discard(category)
        self.last_category = category

    def missing_essentials(self, config: dict[str, Any]) -> list[str]:
        """Essential categories that have neither an amount nor a 'skip', in config order."""
        return [
            category
            for category in config.get("essential_expense_categories", [])
            if category not in self.expenses and category not in self.skipped
        ]

    def summary(self) -> dict[str, float]:
        total_income = round(sum(self.income.values()), 2)
        total_expenses = round(sum(self.expenses.values()), 2)
        return {
            "total_income": total_income,
            "total_expenses": total_expenses,
            "net_balance": round(total_income - total_expenses, 2),
        }

    # ------------------------------------------------------------- serialisation
    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["skipped"] = sorted(self.skipped)  # JSON has no set type
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DialogueState:
        """Rebuild a state. Raises TypeError/ValueError if the structure is wrong."""
        if not isinstance(data, dict):
            raise TypeError("state must be a JSON object")
        for key, expected in (
            ("income", dict),
            ("expenses", dict),
            ("skipped", list),
            ("revisions", list),
            ("history", list),
        ):
            if key in data and not isinstance(data[key], expected):
                raise TypeError(f"{key!r} must be a {expected.__name__}")
        pending = data.get("pending")
        return cls(
            user_id=data.get("user_id"),
            income=dict(data.get("income", {})),
            expenses=dict(data.get("expenses", {})),
            skipped=set(data.get("skipped", [])),
            last_category=data.get("last_category"),
            pending=PendingAction(**pending) if pending is not None else None,
            income_prompted=bool(data.get("income_prompted", False)),
            revisions=[dict(revision) for revision in data.get("revisions", [])],
            history=[Turn(**turn) for turn in data.get("history", [])],
        )
