"""Tests for the dialogue state and dialogue manager (module M3)."""

import json

import pytest

from scripts.evaluate_dialogue import load_scenarios, run_scenario
from src.dialogue_manager import DialogueManager
from src.state import AWAITING_CATEGORY, AWAITING_MISSING, DialogueState


def chat(*messages):
    """Send messages to a new conversation; return the manager and the last reply."""
    dm = DialogueManager()
    reply = None
    for message in messages:
        reply = dm.handle(message)
    return dm, reply


# ------------------------------------------------------------ end-to-end scenarios
@pytest.mark.parametrize("scenario", load_scenarios(), ids=lambda s: s["id"])
def test_scenario(scenario):
    result = run_scenario(scenario)
    wrong = [t for t in result["turns"] if not t["action_ok"]]
    assert result["passed"], f"checks={result['checks']} wrong turns={wrong}"


# ------------------------------------------------------- context vs. open question
def test_correction_goes_to_previous_category_not_the_open_question():
    dm, _ = chat("My salary is 60000", "15000")
    assert dm.state.pending.category == "Food"
    reply = dm.handle("Actually make it 18000")
    assert reply.action == "revise_amount"
    assert dm.state.expenses == {"Housing": 18000.0}
    assert dm.state.pending.category == "Food"  # the open question is asked again
    assert dm.state.revisions == [
        {"category": "Housing", "tx_type": "expense", "old": 15000.0, "new": 18000.0}
    ]


def test_unrecognised_target_does_not_answer_the_open_question():
    dm, reply = chat("My salary is 60000", "I spent 500 on gym")
    assert reply.action == "ask_category"
    assert dm.state.expenses == {}
    assert dm.state.pending.kind == AWAITING_CATEGORY


def test_income_statement_does_not_answer_an_expense_question():
    dm, reply = chat("My salary is 60000", "I earn 5000")
    assert reply.action == "ask_category"
    assert "Freelance" in reply.text and "Housing" not in reply.text
    dm.handle("freelance")
    assert dm.state.income == {"Salary": 60000.0, "Freelance": 5000.0}


def test_other_category_is_recorded_and_open_question_returns():
    dm, _ = chat("My salary is 60000", "groceries 5000")
    assert dm.state.expenses == {"Food": 5000.0}
    assert (dm.state.pending.kind, dm.state.pending.category) == (AWAITING_MISSING, "Housing")


def test_restated_amount_replaces_the_pending_amount():
    dm, _ = chat("I spent 500 on gym", "sorry, I meant 700", "entertainment")
    assert dm.state.expenses == {"Entertainment": 700.0}


# ------------------------------------------------------------------- corrections
def test_correction_without_context_asks_for_the_category():
    dm, reply = chat("Actually make it 5000")
    assert reply.action == "ask_category"
    dm.handle("food")
    assert dm.state.expenses == {"Food": 5000.0}


def test_revision_without_amount_asks_then_overwrites():
    dm, reply = chat("My salary is 60000", "rent is 15000", "change my rent")
    assert reply.action == "ask_amount"
    assert dm.handle("17000").action == "revise_amount"
    assert dm.state.expenses["Housing"] == 17000.0


def test_relative_changes_use_the_current_amount():
    dm, _ = chat("My salary is 60000", "rent is 15000", "my rent went up by 2000")
    assert dm.state.expenses["Housing"] == 17000.0
    dm.handle("reduce it by 500")
    assert dm.state.expenses["Housing"] == 16500.0


def test_relative_change_without_a_current_amount_stores_nothing():
    dm, reply = chat("My salary is 60000", "my rent went up by 2000")
    assert reply.action == "error"
    assert dm.state.expenses == {}


# ---------------------------------------------------- confirmation, skip, recovery
def test_contradictory_confirmation_is_asked_again():
    dm, _ = chat("Load profile USR-001", "I spent 500 on food")
    assert dm.handle("don't replace").action == "reprompt"
    assert dm.state.expenses["Food"] == 8600.0
    assert dm.handle("keep").action == "keep"


def test_adding_on_top_cannot_exceed_the_limit():
    dm, reply = chat("rent is 9000000", "rent is 2000000", "add")
    assert reply.action == "error"
    assert dm.state.expenses == {"Housing": 9000000.0}


def test_skipped_category_can_be_named_and_filled_later():
    dm, reply = chat("My salary is 60000", "skip healthcare")
    assert reply.action == "skip"
    assert dm.state.skipped == {"Healthcare"}
    dm.handle("medicine is 800")
    assert dm.state.skipped == set()
    assert dm.state.expenses == {"Healthcare": 800.0}


def test_bare_amount_after_income_question_is_salary():
    dm, _ = chat("reset", "I make about 1.2 lakh")
    assert dm.state.income == {"Salary": 120000.0}
    dm, reply = chat("reset", "gym 500")  # names something else, so it is not the income
    assert reply.action == "ask_category"
    assert dm.state.income == {}


def test_guards_keep_the_open_question():
    dm, _ = chat("My salary is 60000", "", "x" * 501)
    assert dm.state.pending.category == "Housing"
    assert len(dm.state.history[-1].user) == 500


# ------------------------------------------------------------------------- state
def test_state_survives_json_roundtrip_with_open_question():
    dm, _ = chat("My salary is 60000", "skip", "food 5000", "I spent 900 on food")
    data = json.loads(json.dumps(dm.state.to_dict()))
    restored = DialogueState.from_dict(data)
    assert restored == dm.state
    resumed = DialogueManager(state=restored)
    assert "replace / add / keep" in resumed.greeting()
    resumed.handle("add")
    assert resumed.state.expenses["Food"] == 5900.0


@pytest.mark.parametrize("bad", [{"income": [1]}, {"pending": {"kind": "nonsense"}}])
def test_from_dict_rejects_malformed_state(bad):
    with pytest.raises((TypeError, ValueError)):
        DialogueState.from_dict(bad)
