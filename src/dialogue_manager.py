"""Dialogue manager: decides what to do with each message and what to say next.

One call to ``DialogueManager.handle`` processes one turn:

1. input guards        - empty or over-long text, 'reset'
2. NLU                 - ``parse_utterance`` gives intent, amount, category, profile ID
3. pending resolver    - is this the answer to the open question? If not, drop the question
4. intent policy       - add, revise, summary, missing, advice, profile, greeting
5. validate and update - 0 < amount <= 1 crore; a duplicate category needs confirmation
6. respond             - reply plus the next question (income, then missing essentials)

The hard part is step 3. "Actually make it 18000" while the bot is asking about
Food must correct the *previous* category, not answer the Food question. Resolver
methods therefore return ``None`` for "this is not an answer", and the message then
goes through the normal policy as if no question had been open.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from src.advisor import analyze_budget, format_advice
from src.data_loader import load_budget_categories, load_transactions
from src.formatting import format_inr
from src.nlu import ParsedUtterance, parse_utterance
from src.state import (
    AWAITING_AMOUNT,
    AWAITING_CATEGORY,
    AWAITING_MISSING,
    AWAITING_REVISION_TARGET,
    CONFIRM_REPLACE,
    DialogueState,
    PendingAction,
    Turn,
)

MAX_INPUT_CHARS = 500
MAX_AMOUNT = 10_000_000.0  # Rs 1 crore per month
MAX_ATTEMPTS = 3  # unusable answers before the bot gives up on a question

HELP = (
    "You can tell me things like:\n"
    "  - 'My salary is 60000'\n"
    "  - 'I spend 4500 on groceries'\n"
    "  - 'Change my rent to 18000' or 'Actually make it 5000'\n"
    "  - 'What am I missing?' / 'Show my summary' / 'Any advice?'\n"
    "  - 'Load profile USR-002' to start from a synthetic profile\n"
    "  - 'reset' to start over"
)
INTRO = (
    "Hi! I'm your personal budget assistant. I'll help you build a monthly budget from your "
    "income and expenses, point out essential categories you haven't covered, and update "
    "everything when amounts change.\n" + HELP
)
INCOME_QUESTION = "What is your monthly income? (e.g. 'My salary is 60000')"
COMPLETE = (
    "Your budget now covers every essential category. "
    "Say 'advice' for recommendations or 'summary' for an overview."
)

_TOPIC_CHANGES = {"query_summary", "check_missing", "get_advice", "load_profile", "greeting"}
_RESET = re.compile(
    r"(please )?(reset|restart|start over|start again|clear)( (everything|all|my budget|the budget))?[.!]?",
    re.IGNORECASE,
)
_MAKE_IT = re.compile(r"\bmake (it|that)\b", re.IGNORECASE)
_SKIP_NAMED = re.compile(r"\bskip\b|\b(don't|do not) have\b|^no\b", re.IGNORECASE)
# "on gym", "for the car": the user names something the NLU could not map to a category.
_NAMED_TARGET = re.compile(
    r"\b(?:on|for)\s+(?:(?:the|my|a|an)\s+)?"
    r"(?!(?:it|that|this|average|each|every|now|month|me|us)\b)[a-z]{2,}",
    re.IGNORECASE,
)
# "increase rent by 2000", "went down by 500": a change relative to the current amount.
_RELATIVE = re.compile(
    r"\b(?:(?P<up>increased?|raised?|up)|(?P<down>reduced?|decreased?|lowered?|cut|down))\b"
    r".*\bby\s+(?:rs\.?|inr|₹)?\s*\d",
    re.IGNORECASE,
)
_PLAIN_NUMBER = re.compile(r"(?:rs\.?|inr|₹)?\s*\d[\d,]*(?:\.\d+)?\s*(?:k|lakhs?|lacs?)?\b", re.IGNORECASE)
_AMOUNT_FILLERS = {
    "i", "make", "get", "earn", "it", "it's", "its", "is", "my", "about", "around", "roughly",
    "approximately", "a", "per", "each", "every", "month", "monthly",
}
_CONFIRM_OPTIONS = {
    "replace": re.compile(r"\b(replace|overwrite|update|change)\b", re.IGNORECASE),
    "add": re.compile(r"\b(add|on top|both|sum|plus)\b", re.IGNORECASE),
    "keep": re.compile(r"\b(keep|no|nope|don't|do not|cancel|leave|skip)\b", re.IGNORECASE),
}


@dataclass(frozen=True)
class BotReply:
    """Reply text plus the intent and system action, used by --debug and the evaluation."""

    text: str
    intent: str
    action: str


class DialogueManager:
    """Runs one conversation on top of a ``DialogueState``."""

    def __init__(self, state: DialogueState | None = None) -> None:
        self.state = state if state is not None else DialogueState()
        self.config = load_budget_categories()

    # ================================================================ public API
    def greeting(self) -> str:
        """Opening line: an introduction, or a recap when a saved session is resumed."""
        if self.state.is_empty():
            return INTRO
        text = f"Welcome back! {self._totals()}"
        if self.state.pending is not None:
            return f"{text} {self._question(self.state.pending)}"
        return text

    def handle(self, text: str) -> BotReply:
        """Process one user message, update the state and return the reply."""
        reply = self._respond(text)
        self.state.history.append(
            Turn(user=text[:MAX_INPUT_CHARS], bot=reply.text, intent=reply.intent, action=reply.action)
        )
        return reply

    def _respond(self, text: str) -> BotReply:
        # 1. Input guards. These leave any open question untouched.
        if not text.strip():
            return BotReply(f"I didn't catch anything there. {HELP}", "empty", "reprompt")
        if len(text) > MAX_INPUT_CHARS:
            return BotReply(
                f"That message is too long ({len(text)} characters). Please keep it under "
                f"{MAX_INPUT_CHARS} and mention one amount at a time.",
                "too_long",
                "reprompt",
            )
        if _RESET.fullmatch(text.strip()):
            self.state = DialogueState(income_prompted=True)
            return BotReply(
                "Okay, I've cleared your budget. What is your monthly income?", "reset", "reset"
            )

        # 2. NLU.
        parsed = parse_utterance(text, self.config)

        # 3. Try the message as an answer to the open question.
        income_prompted, self.state.income_prompted = self.state.income_prompted, False
        if self.state.pending is not None:
            reply = self._resolve_pending(parsed, self.state.pending)
            if reply is not None:
                return reply
            self.state.pending = None  # not an answer: the user moved on

        # 4-6. Intent policy.
        return self._apply_policy(parsed, income_prompted)

    # ========================================================== pending resolver
    def _resolve_pending(self, parsed: ParsedUtterance, pending: PendingAction) -> BotReply | None:
        """Interpret the message as an answer; ``None`` means it is not one."""
        if pending.kind == CONFIRM_REPLACE:
            return self._resolve_confirmation(parsed, pending)
        if pending.kind in (AWAITING_CATEGORY, AWAITING_REVISION_TARGET):
            return self._resolve_category(parsed, pending)
        return self._resolve_amount(parsed, pending)

    def _resolve_amount(self, parsed: ParsedUtterance, pending: PendingAction) -> BotReply | None:
        """The bot asked 'how much for <category>?'."""
        same_category = parsed.category == pending.category
        if parsed.intent in _TOPIC_CHANGES:
            return None
        if parsed.category is not None and not same_category:
            return None  # "groceries 5000" while asked about Housing
        if self._is_skip(parsed):
            return self._skip_pending(pending)
        if parsed.amount is None:
            return self._reprompt(pending)
        if _RELATIVE.search(parsed.cleaned_text):
            return None  # "it went up by 2000" is a change, not the amount itself

        if parsed.category is None:
            if pending.kind == AWAITING_MISSING and self._is_correction(parsed):
                return None  # "actually make it 18000" corrects last_category
            if parsed.tx_type not in (None, pending.tx_type):
                return None  # "I earn 50k" while asked about an expense
            if _NAMED_TARGET.search(parsed.cleaned_text):
                return None  # "500 on gym": some other, unrecognised category

        error = self._amount_error(parsed.amount)
        if error:
            return self._reprompt(pending, error)
        self.state.pending = None
        apply = self._revise if pending.is_revision else self._apply_add
        return apply(pending.category, pending.tx_type, parsed.amount, "provide_amount")

    def _resolve_category(self, parsed: ParsedUtterance, pending: PendingAction) -> BotReply | None:
        """The bot knows the amount and asked which category it belongs to."""
        category = parsed.category
        if category is None and re.search(r"\bother\b", parsed.cleaned_text, re.IGNORECASE):
            category = "Other Income" if pending.tx_type == "income" else "Other Expense"
        short_answer = category is not None and len(parsed.cleaned_text.split()) <= 2
        if parsed.intent in _TOPIC_CHANGES and not short_answer:
            return None
        if category is None and self._is_skip(parsed):
            self.state.pending = None
            return BotReply(
                f"Okay, I won't record {format_inr(pending.amount)}.", "skip_category", "cancel"
            )

        if parsed.amount is not None:  # a restated amount replaces the pending one
            error = self._amount_error(parsed.amount)
            if error:
                return self._reprompt(pending, error)
            pending.amount = parsed.amount
        if category is None:
            if parsed.amount is None:
                return self._reprompt(pending)
            pending.tx_type = parsed.tx_type or pending.tx_type
            return BotReply(self._question(pending), parsed.intent, "ask_category")

        self.state.pending = None
        apply = self._revise if pending.kind == AWAITING_REVISION_TARGET else self._apply_add
        return apply(category, self._tx_type(category), pending.amount, "provide_category")

    def _resolve_confirmation(
        self, parsed: ParsedUtterance, pending: PendingAction
    ) -> BotReply | None:
        """The bot asked 'replace, add or keep?'."""
        if parsed.amount is not None or parsed.category not in (None, pending.category):
            return None  # a new statement; last_category still points at this category
        chosen = [name for name, rx in _CONFIRM_OPTIONS.items() if rx.search(parsed.cleaned_text)]
        if len(chosen) != 1:
            # Nothing or something contradictory ("don't replace"): never guess with money.
            return None if not chosen and parsed.intent in _TOPIC_CHANGES else self._reprompt(pending)

        self.state.pending = None
        category, tx_type = pending.category, pending.tx_type
        current = self.state.bucket(tx_type)[category]
        if chosen == ["replace"]:
            return self._revise(category, tx_type, pending.amount, "confirm")
        if chosen == ["keep"]:
            return self._with_follow_up(
                f"Okay, keeping {category} at {format_inr(current)}.", "confirm", "keep"
            )
        total = round(current + pending.amount, 2)
        error = self._amount_error(total)
        if error:
            return BotReply(error, "confirm", "error")
        self.state.set_amount(category, tx_type, total)
        return self._with_follow_up(
            f"Added {format_inr(pending.amount)} to {category}; it is now {format_inr(total)}.",
            "confirm",
            "add_on_top",
        )

    def _skip_pending(self, pending: PendingAction) -> BotReply:
        self.state.pending = None
        if pending.kind == AWAITING_MISSING:
            return self._skip_category(pending.category, "skip_category")
        return BotReply(
            f"Okay, I won't change {pending.category} for now.", "skip_category", "cancel"
        )

    def _reprompt(self, pending: PendingAction, error: str | None = None) -> BotReply:
        """Ask again, or give up after ``MAX_ATTEMPTS`` unusable answers."""
        pending.attempts += 1
        if pending.attempts >= MAX_ATTEMPTS:
            self.state.pending = None
            return BotReply(f"Let's leave that for now. {HELP}", "unresolved", "abandon")
        if error and pending.kind == AWAITING_MISSING:
            error += " (say 'skip' if it doesn't apply)"
        return BotReply(error or self._question(pending, again=True), "clarify", "reprompt")

    # ============================================================= intent policy
    def _apply_policy(self, parsed: ParsedUtterance, income_prompted: bool) -> BotReply:
        intent, category, amount = parsed.intent, parsed.category, parsed.amount

        if intent == "load_profile":
            return self._load_profile(parsed.user_id)
        if intent == "get_advice":
            return self._advice()
        if intent == "query_summary":
            return BotReply(self._summary_text(), intent, "summary")
        if intent == "check_missing" and (amount is None or category is None):
            return self._ask_missing()
        if intent == "greeting":
            if self.state.is_empty():
                return BotReply(INTRO, intent, "greet")
            return self._with_follow_up(f"Hello again! {self._totals()}", intent, "greet")
        if self._is_skip(parsed):
            if category in self.state.missing_essentials(self.config):
                return self._skip_category(category, intent)
            return BotReply(f"There's nothing to skip right now. {HELP}", intent, "fallback")

        relative = _RELATIVE.search(parsed.cleaned_text)
        if relative and amount is not None:
            return self._revise_by(category, amount if relative["up"] else -amount, intent)
        if amount is not None and self._is_correction(parsed):
            return self._correct(category, amount, intent)
        if intent == "revise_amount":  # a category but no amount: "change my rent"
            return self._ask_amount(category, intent, is_revision=True)
        if amount is None:
            if category is not None:
                return self._ask_amount(category, intent)
            return BotReply(f"Sorry, I didn't understand that. {HELP}", intent, "fallback")

        # A new amount.
        if category is None and income_prompted and self._is_plain_amount(parsed):
            category = "Salary"  # "60000" right after "What is your monthly income?"
        if category is not None:
            return self._apply_add(category, self._tx_type(category), amount, intent)
        error = self._amount_error(amount)
        if error:
            return BotReply(error, intent, "error")
        self.state.pending = PendingAction(AWAITING_CATEGORY, tx_type=parsed.tx_type, amount=amount)
        return BotReply(self._question(self.state.pending), intent, "ask_category")

    # ============================================================= state updates
    def _apply_add(self, category: str, tx_type: str, amount: float, intent: str) -> BotReply:
        """Record an amount; if the category already has one, ask before changing it."""
        error = self._amount_error(amount)
        if error:
            return BotReply(error, intent, "error")
        if category in self.state.bucket(tx_type):
            self.state.last_category = category
            self.state.pending = PendingAction(
                CONFIRM_REPLACE, category=category, tx_type=tx_type, amount=amount
            )
            return BotReply(self._question(self.state.pending), intent, "confirm_replace")
        self.state.set_amount(category, tx_type, amount)
        return self._with_follow_up(
            f"Got it - {category}: {format_inr(amount)} per month ({tx_type}).",
            intent,
            "set_amount",
            announce_complete=True,
        )

    def _correct(self, category: str | None, amount: float, intent: str) -> BotReply:
        """Handle 'change X to N' and 'make it N', using context when X is not named."""
        error = self._amount_error(amount)
        if error:
            return BotReply(error, intent, "error")
        category = category or self.state.last_category
        if category is None:
            self.state.pending = PendingAction(AWAITING_REVISION_TARGET, amount=amount)
            return BotReply(self._question(self.state.pending), intent, "ask_category")
        return self._revise(category, self._tx_type(category), amount, intent)

    def _revise(self, category: str, tx_type: str, amount: float, intent: str) -> BotReply:
        """Overwrite an amount and report old -> new and the new balance."""
        error = self._amount_error(amount)
        if error:
            return BotReply(error, intent, "error")
        old = self.state.bucket(tx_type).get(category)
        if old is None:  # nothing to correct yet, so this is simply a new amount
            return self._apply_add(category, tx_type, amount, intent)
        self.state.set_amount(category, tx_type, amount)
        net = self.state.summary()["net_balance"]
        return self._with_follow_up(
            f"Updated {category} from {format_inr(old)} to {format_inr(amount)}. "
            f"Your net balance is now {format_inr(net)}.",
            intent,
            "revise_amount",
        )

    def _revise_by(self, category: str | None, change: float, intent: str) -> BotReply:
        """Handle relative changes such as 'my rent went up by 2000'."""
        category = category or self.state.last_category
        current = None
        if category is not None:
            current = self.state.bucket(self._tx_type(category)).get(category)
        if current is None:
            return BotReply(
                "I don't have a current amount to change. "
                "Please tell me the new monthly total, e.g. 'My rent is 18000'.",
                intent,
                "error",
            )
        return self._revise(category, self._tx_type(category), round(current + change, 2), intent)

    def _skip_category(self, category: str, intent: str) -> BotReply:
        self.state.skipped.add(category)
        return self._with_follow_up(
            f"Okay, I'll leave {category} out of your budget.", intent, "skip", announce_complete=True
        )

    def _load_profile(self, user_id: str) -> BotReply:
        """Replace the current budget with a synthetic profile, summed per category."""
        try:
            transactions = load_transactions()
        except (OSError, KeyError, ValueError) as exc:
            return BotReply(f"I couldn't read the profile data: {exc}", "load_profile", "error")
        own = [tx for tx in transactions if tx.user_id == user_id]
        if not own:
            available = ", ".join(sorted({tx.user_id for tx in transactions}))
            return BotReply(
                f"I couldn't find profile {user_id}. Available profiles: {available}.",
                "load_profile",
                "error",
            )
        replaced = "" if self.state.is_empty() else " This replaced your previous budget."
        self.state = DialogueState(user_id=user_id, history=self.state.history)
        for tx in own:
            bucket = self.state.bucket(tx.tx_type)
            bucket[tx.category] = round(bucket.get(tx.category, 0.0) + tx.amount, 2)
        return self._with_follow_up(
            f"Loaded profile {user_id} ({len(own)} transactions).{replaced} {self._totals()}",
            "load_profile",
            "load_profile",
            announce_complete=True,
        )

    # ================================================================= questions
    def _ask_amount(self, category: str, intent: str, is_revision: bool = False) -> BotReply:
        if is_revision:
            self.state.last_category = category  # so "increase it by 500" knows what "it" is
        self.state.pending = PendingAction(
            AWAITING_AMOUNT,
            category=category,
            tx_type=self._tx_type(category),
            is_revision=is_revision,
        )
        return BotReply(self._question(self.state.pending), intent, "ask_amount")

    def _ask_missing(self) -> BotReply:
        missing = self.state.missing_essentials(self.config)
        if not missing:
            return self._with_follow_up(
                "Nothing essential is missing.", "check_missing", "none_missing"
            )
        self.state.pending = PendingAction(AWAITING_MISSING, category=missing[0], tx_type="expense")
        return BotReply(
            f"You haven't added these essential categories yet: {', '.join(missing)}. "
            f"Let's start with {missing[0]} - {self._missing_question(missing[0])}",
            "check_missing",
            "ask_missing",
        )

    def _with_follow_up(
        self, text: str, intent: str, action: str, announce_complete: bool = False
    ) -> BotReply:
        """Append the next useful question: income first, then missing essentials."""
        missing = self.state.missing_essentials(self.config)
        if not self.state.income:
            self.state.income_prompted = True
            text += f" {INCOME_QUESTION}"
        elif missing:
            self.state.pending = PendingAction(
                AWAITING_MISSING, category=missing[0], tx_type="expense"
            )
            text += f" {self._question(self.state.pending)}"
        elif announce_complete:
            text += f" {COMPLETE}"
        return BotReply(text, intent, action)

    def _question(self, pending: PendingAction, again: bool = False) -> str:
        """Wording of an open question (``again`` drops the lead-in when re-asking)."""
        category = pending.category
        if pending.kind == AWAITING_MISSING:
            return f"You haven't told me about {category} yet - {self._missing_question(category)}"
        if pending.kind == AWAITING_AMOUNT:
            if pending.is_revision:
                return f"What is the new monthly amount for {category}?"
            if pending.tx_type == "income":
                return f"How much {category.lower()} income do you get per month?"
            question = self._spend_question(category.lower())
            return question[0].upper() + question[1:]
        if pending.kind == CONFIRM_REPLACE:
            current = self.state.bucket(pending.tx_type)[category]
            return (
                f"You already have {category} at {format_inr(current)}. Should I replace it with "
                f"{format_inr(pending.amount)}, add it on top (total "
                f"{format_inr(current + pending.amount)}), or keep the current amount? "
                "(replace / add / keep)"
            )
        options = ", ".join(self._category_options(pending))
        if pending.kind == AWAITING_REVISION_TARGET:
            return (
                f"Which category should I set to {format_inr(pending.amount)}? "
                f"Please choose a category: {options}. (Say 'skip' to cancel.)"
            )
        lead = "" if again else f"Which category is {format_inr(pending.amount)} for? "
        return (
            f"{lead}Please choose a category: {options}. "
            "(Say 'other' if none fits, or 'skip' to cancel.)"
        )

    @staticmethod
    def _spend_question(name: str) -> str:
        if name.lower() == "savings":
            return f"how much do you put into {name} each month?"
        return f"how much do you spend on {name} per month?"

    def _missing_question(self, category: str) -> str:
        return f"{self._spend_question(category)} (say 'skip' if it doesn't apply)"

    def _category_options(self, pending: PendingAction) -> list[str]:
        if pending.kind == AWAITING_REVISION_TARGET and not self.state.is_empty():
            return [*self.state.income, *self.state.expenses]
        income = self.config["income_categories"]
        expenses = (
            self.config["essential_expense_categories"]
            + self.config["discretionary_expense_categories"]
        )
        if pending.tx_type == "income":
            return income
        return expenses if pending.tx_type == "expense" else income + expenses

    # =================================================================== reports
    def _totals(self) -> str:
        totals = self.state.summary()
        return (
            f"Income {format_inr(totals['total_income'])}, "
            f"expenses {format_inr(totals['total_expenses'])}, "
            f"net {format_inr(totals['net_balance'])}."
        )

    def _summary_text(self) -> str:
        if self.state.is_empty():
            return f"Your budget is empty so far. {HELP}"
        totals = self.state.summary()
        profile = f" ({self.state.user_id})" if self.state.user_id else ""
        lines = [f"Budget summary{profile}:"]
        for label, total, bucket in (
            ("Income", totals["total_income"], self.state.income),
            ("Expenses", totals["total_expenses"], self.state.expenses),
        ):
            lines.append(f"  {label}: {format_inr(total)}")
            for category, amount in sorted(bucket.items(), key=lambda kv: kv[1], reverse=True):
                lines.append(f"    - {category}: {format_inr(amount)}")
        net = totals["net_balance"]
        status = "surplus" if net > 0 else "deficit" if net < 0 else "balanced"
        lines.append(f"  Net balance: {format_inr(net)} ({status})")
        missing = self.state.missing_essentials(self.config)
        if missing:
            lines.append(f"  Still missing: {', '.join(missing)}")
        return "\n".join(lines)

    def _advice(self) -> BotReply:
        text = format_advice(analyze_budget(self.state.income, self.state.expenses, self.config))
        missing = self.state.missing_essentials(self.config)
        if not self.state.income:
            self.state.income_prompted = True
        elif missing:
            text += f"\nNote: this doesn't include {', '.join(missing)} yet, so it may change."
        return BotReply(text, "get_advice", "advice")

    # =================================================================== helpers
    def _tx_type(self, category: str) -> str:
        return "income" if category in self.config["income_categories"] else "expense"

    @staticmethod
    def _amount_error(amount: float) -> str | None:
        """Return an explanation if the amount cannot be a monthly budget entry."""
        if amount <= 0:
            shown = f"{amount:.2f}".rstrip("0").rstrip(".")
            return (
                f"Amounts must be greater than zero, but I read {shown}. "
                "Please give a positive monthly amount."
            )
        if amount > MAX_AMOUNT:
            return (
                f"{format_inr(amount)} looks too large for one monthly amount. "
                "Please check the number and try again."
            )
        return None

    @staticmethod
    def _is_correction(parsed: ParsedUtterance) -> bool:
        return (
            parsed.intent == "revise_amount"
            or _MAKE_IT.search(parsed.cleaned_text) is not None
            or _RELATIVE.search(parsed.cleaned_text) is not None
        )

    @staticmethod
    def _is_skip(parsed: ParsedUtterance) -> bool:
        """'skip', 'none', and also 'skip healthcare' (which the NLU reads as an expense)."""
        if parsed.intent == "skip_category":
            return True
        return (
            parsed.amount is None
            and parsed.category is not None
            and _SKIP_NAMED.search(parsed.cleaned_text) is not None
        )

    @staticmethod
    def _is_plain_amount(parsed: ParsedUtterance) -> bool:
        """True for '60000' or 'I make about 1.2 lakh', False for 'gym 500'."""
        rest = _PLAIN_NUMBER.sub(" ", parsed.cleaned_text.lower())
        return all(word in _AMOUNT_FILLERS for word in re.findall(r"[a-z']+", rest))
