from types import SimpleNamespace

import bcrypt
import pytest

import config
from web import auth

IP = "10.0.0.1"


@pytest.fixture(autouse=True)
def clean_attempts(monkeypatch):
    monkeypatch.setattr(auth, "_failed_attempts", auth.defaultdict(list))


@pytest.fixture
def credentials(monkeypatch):
    """Configures admin / s3cret (cheap bcrypt rounds to keep tests fast)."""
    password_hash = bcrypt.hashpw(b"s3cret", bcrypt.gensalt(rounds=4)).decode()
    monkeypatch.setattr(config, "DASHBOARD_USERNAME", "admin")
    monkeypatch.setattr(config, "DASHBOARD_PASSWORD_HASH", password_hash)


class TestRateLimiting:
    def test_not_limited_below_threshold(self):
        for _ in range(auth.MAX_LOGIN_ATTEMPTS - 1):
            auth.record_failed_login(IP)
        assert auth.is_rate_limited(IP) is False

    def test_limited_at_threshold(self):
        for _ in range(auth.MAX_LOGIN_ATTEMPTS):
            auth.record_failed_login(IP)
        assert auth.is_rate_limited(IP) is True
        assert auth.is_rate_limited("10.0.0.2") is False

    def test_attempts_expire_after_window(self, monkeypatch):
        monkeypatch.setattr(auth.time, "time", lambda: 1000.0)
        for _ in range(auth.MAX_LOGIN_ATTEMPTS):
            auth.record_failed_login(IP)

        monkeypatch.setattr(auth.time, "time", lambda: 1000.0 + auth.LOGIN_WINDOW_SECONDS)

        assert auth.is_rate_limited(IP) is False
        assert IP not in auth._failed_attempts

    def test_clear_failed_logins(self):
        for _ in range(auth.MAX_LOGIN_ATTEMPTS):
            auth.record_failed_login(IP)
        auth.clear_failed_logins(IP)
        assert auth.is_rate_limited(IP) is False

    def test_clearing_unknown_ip_is_safe(self):
        auth.clear_failed_logins("never-seen")


class TestVerifyCredentials:
    def test_correct_credentials(self, credentials):
        assert auth.verify_credentials("admin", "s3cret") is True

    @pytest.mark.parametrize("username, password", [("admin", "wrong"), ("root", "s3cret"), ("", "")])
    def test_wrong_credentials(self, credentials, username, password):
        assert auth.verify_credentials(username, password) is False

    def test_no_hash_configured(self, monkeypatch):
        monkeypatch.setattr(config, "DASHBOARD_PASSWORD_HASH", None)
        assert auth.verify_credentials("admin", "anything") is False

    def test_malformed_hash(self, monkeypatch):
        monkeypatch.setattr(config, "DASHBOARD_USERNAME", "admin")
        monkeypatch.setattr(config, "DASHBOARD_PASSWORD_HASH", "not-a-bcrypt-hash")
        assert auth.verify_credentials("admin", "anything") is False


def test_session_helpers():
    request = SimpleNamespace(session={})

    assert auth.current_user(request) is None
    auth.login(request, "admin")
    assert auth.current_user(request) == "admin"
    auth.logout(request)
    assert auth.current_user(request) is None
