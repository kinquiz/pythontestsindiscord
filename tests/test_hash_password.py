import bcrypt
import pytest

from web import hash_password


def extract_hash(output: str) -> str:
    line = next(line for line in output.splitlines() if line.startswith("DASHBOARD_PASSWORD_HASH="))
    return line.split("=", 1)[1]


def test_hashes_password_from_argv(monkeypatch, capsys):
    monkeypatch.setattr(hash_password.sys, "argv", ["hash_password", "my-password"])

    hash_password.main()

    hashed = extract_hash(capsys.readouterr().out)
    assert bcrypt.checkpw(b"my-password", hashed.encode())


def test_prompts_when_no_argument(monkeypatch, capsys):
    monkeypatch.setattr(hash_password.sys, "argv", ["hash_password"])
    monkeypatch.setattr(hash_password.getpass, "getpass", lambda prompt: "typed")

    hash_password.main()

    assert bcrypt.checkpw(b"typed", extract_hash(capsys.readouterr().out).encode())


def test_empty_password_exits_with_error(monkeypatch, capsys):
    monkeypatch.setattr(hash_password.sys, "argv", ["hash_password", ""])

    with pytest.raises(SystemExit) as exc_info:
        hash_password.main()

    assert exc_info.value.code == 1
    assert "cannot be empty" in capsys.readouterr().err
