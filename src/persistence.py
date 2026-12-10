"""Session persistence: save/restore dialogue state and export the budget.

Sessions are stored as JSON under ``sessions/`` (git-ignored). Writes are atomic
(write to a temporary file, then replace) so a crash mid-write never leaves a
half-written session. Loading validates the schema version and structure and
raises ``SessionError`` with a clear message instead of crashing the assistant.
"""

from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.data_loader import PROJECT_ROOT
from src.state import DialogueState

SCHEMA_VERSION = 1
SESSIONS_DIR = PROJECT_ROOT / "sessions"
EXPORTS_DIR = PROJECT_ROOT / "exports"
_SAFE_NAME = re.compile(r"^[A-Za-z0-9_-]{1,40}$")


class SessionError(Exception):
    """Raised when a session file is missing, corrupt or incompatible."""


def session_path(name: str, directory: Path = SESSIONS_DIR) -> Path:
    """Map a user-supplied session name to a file path, rejecting unsafe names."""
    if not _SAFE_NAME.match(name):
        raise SessionError(
            "Session names may only contain letters, digits, '-' and '_' (max 40 characters)."
        )
    return directory / f"{name}.json"


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def save_session(state: DialogueState, path: Path) -> Path:
    """Persist a dialogue state atomically as versioned JSON."""
    payload = {
        "schema_version": SCHEMA_VERSION,
        "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "state": state.to_dict(),
    }
    _atomic_write_text(path, json.dumps(payload, indent=2, ensure_ascii=False))
    return path


def load_session(path: Path) -> DialogueState:
    """Load and validate a saved JSON session, raising SessionError on corruption."""
    if not path.exists():
        raise SessionError(f"No saved session at {path}.")
    try:
        payload: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SessionError(f"Session file {path.name} is unreadable: {exc}") from exc
    if not isinstance(payload, dict) or payload.get("schema_version") != SCHEMA_VERSION:
        raise SessionError(
            f"Session file {path.name} has an unsupported format "
            f"(expected schema_version {SCHEMA_VERSION})."
        )
    try:
        state = DialogueState.from_dict(payload["state"])
        for bucket in (state.income, state.expenses):
            for category, amount in bucket.items():
                if (
                    not isinstance(category, str)
                    or isinstance(amount, bool)
                    or not isinstance(amount, (int, float))
                    or not math.isfinite(amount)
                    or amount <= 0
                ):
                    raise ValueError(f"invalid amount for {category!r}: {amount!r}")
    except (KeyError, TypeError, ValueError) as exc:
        raise SessionError(f"Session file {path.name} is corrupt: {exc}") from exc
    return state


def export_budget_csv(state: DialogueState, path: Path) -> Path:
    """Write the current budget atomically as CSV rows: type, category, monthly_amount."""
    rows = [("income", c, a) for c, a in state.income.items()] + [
        ("expense", c, a) for c, a in state.expenses.items()
    ]
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["type", "category", "monthly_amount"])
    for tx_type, category, amount in rows:
        writer.writerow([tx_type, category, f"{amount:.2f}"])
    summary = state.summary()
    writer.writerow(["total", "income", f"{summary['total_income']:.2f}"])
    writer.writerow(["total", "expenses", f"{summary['total_expenses']:.2f}"])
    writer.writerow(["total", "net_balance", f"{summary['net_balance']:.2f}"])
    _atomic_write_text(path, buffer.getvalue())
    return path
