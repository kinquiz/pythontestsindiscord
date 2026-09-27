"""Dashboard credential checks, session login/logout and per-IP login rate limiting."""
import time
from collections import defaultdict

import bcrypt
from fastapi import Request

import config

SESSION_USER_KEY = "user"
"""At most MAX_LOGIN_ATTEMPTS failures per IP within LOGIN_WINDOW_SECONDS."""
MAX_LOGIN_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 300

"""In-memory failed-login timestamps per IP; reset on restart."""
_failed_attempts: dict[str, list[float]] = defaultdict(list)

"""Checked on a wrong username so response time doesn't reveal whether the username exists."""
_DUMMY_HASH = bcrypt.hashpw(b"dummy-password-for-constant-time-checks", bcrypt.gensalt()).decode("utf-8")


def is_rate_limited(client_ip: str) -> bool:
    """True if the IP hit the failure limit within the window; also drops expired attempts."""
    now = time.time()
    recent = [t for t in _failed_attempts.get(client_ip, []) if now - t < LOGIN_WINDOW_SECONDS]
    if recent:
        _failed_attempts[client_ip] = recent
    else:
        _failed_attempts.pop(client_ip, None)
    return len(recent) >= MAX_LOGIN_ATTEMPTS


def record_failed_login(client_ip: str) -> None:
    _failed_attempts[client_ip].append(time.time())


def clear_failed_logins(client_ip: str) -> None:
    _failed_attempts.pop(client_ip, None)


def verify_credentials(username: str, password: str) -> bool:
    """Checks username/password against .env; False if no hash is configured or it's malformed."""
    if not config.DASHBOARD_PASSWORD_HASH:
        return False

    username_ok = username == config.DASHBOARD_USERNAME
    hash_to_check = config.DASHBOARD_PASSWORD_HASH if username_ok else _DUMMY_HASH
    try:
        password_ok = bcrypt.checkpw(password.encode("utf-8"), hash_to_check.encode("utf-8"))
    except ValueError:
        return False

    return username_ok and password_ok


def current_user(request: Request) -> str | None:
    return request.session.get(SESSION_USER_KEY)


def login(request: Request, username: str) -> None:
    request.session[SESSION_USER_KEY] = username


def logout(request: Request) -> None:
    request.session.clear()
