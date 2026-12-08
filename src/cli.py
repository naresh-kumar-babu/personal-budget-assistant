"""Command-line chat interface for the Personal Budget Assistant.

Run with::

    python -m src.cli                    # new, unsaved conversation
    python -m src.cli --session alice    # auto-save to sessions/alice.json and resume later
    python -m src.cli --debug            # print intent, action and dialogue state each turn

Interface commands (handled here, not by the NLU):
  export        write the current budget to exports/<session or 'budget'>.csv
  quit / exit   leave the chat
"""

from __future__ import annotations

import argparse
import json
import sys

from src.dialogue_manager import DialogueManager
from src.persistence import (
    EXPORTS_DIR,
    SessionError,
    export_budget_csv,
    load_session,
    save_session,
    session_path,
)


def _configure_console() -> None:
    """Avoid UnicodeEncodeError for symbols such as the rupee sign on Windows consoles."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass


def main(argv: list[str] | None = None) -> None:
    _configure_console()
    parser = argparse.ArgumentParser(description="Personal Budget Assistant (CLI)")
    parser.add_argument("--session", help="name of a session to auto-save and resume")
    parser.add_argument(
        "--debug", action="store_true", help="show intent, action and state after each turn"
    )
    args = parser.parse_args(argv)

    manager = DialogueManager()
    path = None
    if args.session:
        try:
            path = session_path(args.session)
        except SessionError as exc:
            parser.error(str(exc))
        if path.exists():
            try:
                manager.state = load_session(path)
                print(f"[Resumed session '{args.session}' with {len(manager.state.history)} earlier turns]")
            except SessionError as exc:
                print(f"[Could not resume: {exc} Starting a new session.]")

    print(f"Bot: {manager.greeting()}\n")
    while True:
        try:
            text = input("You: ")
        except (EOFError, KeyboardInterrupt):
            print()
            break
        command = text.strip().lower()
        if command in {"quit", "exit", "bye"}:
            print("Bot: Goodbye!")
            break
        if command == "export":
            out = EXPORTS_DIR / f"{args.session or 'budget'}.csv"
            export_budget_csv(manager.state, out)
            print(f"Bot: Exported your budget to {out}\n")
            continue

        reply = manager.handle(text)
        print(f"Bot: {reply.text}\n")
        if path is not None:
            save_session(manager.state, path)
        if args.debug:
            state = manager.state.to_dict()
            state.pop("history", None)
            print(f"[debug] intent={reply.intent} action={reply.action}")
            print(f"[debug] state={json.dumps(state, default=str)}\n")


if __name__ == "__main__":
    main()
