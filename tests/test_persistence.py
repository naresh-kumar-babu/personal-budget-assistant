"""Tests for session persistence and budget export."""

import csv
import json

import pytest

from src.dialogue_manager import DialogueManager
from src.persistence import (
    SessionError,
    export_budget_csv,
    load_session,
    save_session,
    session_path,
)


def build_state():
    dm = DialogueManager()
    for text in ("My salary is 60000", "15000", "Actually make it 18000"):
        dm.handle(text)
    return dm.state


def test_save_and_load_roundtrip(tmp_path):
    state = build_state()
    path = save_session(state, tmp_path / "s.json")
    restored = load_session(path)
    assert restored.to_dict() == state.to_dict()
    # the restored session continues the same conversation
    dm = DialogueManager(state=restored)
    assert dm.state.pending.category == "Food"
    dm.handle("5000")
    assert dm.state.expenses["Food"] == 5000.0


def test_session_names_are_validated(tmp_path):
    assert session_path("alice_1", tmp_path).name == "alice_1.json"
    for bad in ("../secret", "a b", "", "x" * 41):
        with pytest.raises(SessionError):
            session_path(bad, tmp_path)


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        json.dumps({"schema_version": 99, "state": {}}),
        json.dumps({"schema_version": 1}),
        json.dumps({"schema_version": 1, "state": {"expenses": {"Food": -5}}}),
        json.dumps({"schema_version": 1, "state": {"expenses": {"Food": True}}}),
    ],
)
def test_corrupt_sessions_raise_clear_error(tmp_path, content):
    path = tmp_path / "bad.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(SessionError):
        load_session(path)


def test_missing_session(tmp_path):
    with pytest.raises(SessionError):
        load_session(tmp_path / "none.json")


def test_export_budget_csv(tmp_path):
    out = export_budget_csv(build_state(), tmp_path / "budget.csv")
    rows = list(csv.reader(out.open(encoding="utf-8")))
    assert rows[0] == ["type", "category", "monthly_amount"]
    assert ["income", "Salary", "60000.00"] in rows
    assert ["expense", "Housing", "18000.00"] in rows
    assert ["total", "net_balance", "42000.00"] in rows
