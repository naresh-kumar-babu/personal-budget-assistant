"""Tests for the command-line interface (autosave, resume, export, quit)."""

from src import cli


def test_cli_autosaves_and_resumes(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "session_path", lambda name: tmp_path / f"{name}.json")
    inputs = iter(["My salary is 50000", "quit"])
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(inputs))
    cli.main(["--session", "demo"])
    assert (tmp_path / "demo.json").exists()

    inputs2 = iter(["summary", "quit"])
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(inputs2))
    cli.main(["--session", "demo"])
    out = capsys.readouterr().out
    assert "Resumed session 'demo'" in out
    assert "Rs 50,000.00" in out


def test_cli_export_command(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "EXPORTS_DIR", tmp_path)
    inputs = iter(["My salary is 50000", "export", "exit"])
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(inputs))
    cli.main([])
    assert (tmp_path / "budget.csv").exists()
    assert "Exported your budget" in capsys.readouterr().out


def test_cli_rejects_unsafe_session_name(capsys):
    import pytest

    with pytest.raises(SystemExit):
        cli.main(["--session", "../etc"])
