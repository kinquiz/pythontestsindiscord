import bcrypt
import pytest

import config
from web import auth


@pytest.fixture(autouse=True)
def credentials(monkeypatch):
    monkeypatch.setattr(config, "DASHBOARD_USERNAME", "admin")
    monkeypatch.setattr(config, "DASHBOARD_PASSWORD_HASH", bcrypt.hashpw(b"s3cret", bcrypt.gensalt(rounds=4)).decode())
    monkeypatch.setattr(auth, "_failed_attempts", auth.defaultdict(list))


def login(client, password="s3cret"):
    return client.post("/login", data={"username": "admin", "password": password})


def test_login_page_renders_for_anonymous(anon_client):
    response = anon_client.get("/login")
    assert response.status_code == 200
    assert "<form" in response.text


@pytest.mark.parametrize("path", ["/", "/overview", "/servers", "/messages", "/moderation", "/settings", "/users"])
def test_pages_redirect_anonymous_to_login(anon_client, path):
    response = anon_client.get(path)
    assert response.status_code == 302
    assert response.headers["location"] == "/login"


def test_api_rejects_anonymous_with_401(anon_client):
    assert anon_client.get("/api/stats").status_code == 401


def test_successful_login_opens_pages(anon_client):
    response = login(anon_client)
    assert response.status_code == 303
    assert response.headers["location"] == "/"

    assert anon_client.get("/servers").status_code == 200
    assert anon_client.get("/login").status_code == 303


def test_wrong_password(anon_client):
    response = login(anon_client, password="nope")
    assert response.status_code == 401
    assert "Invalid username or password" in response.text


def test_rate_limit_after_repeated_failures(anon_client):
    for _ in range(auth.MAX_LOGIN_ATTEMPTS):
        login(anon_client, password="nope")

    response = login(anon_client)
    assert response.status_code == 429


def test_logout_clears_session(anon_client):
    login(anon_client)

    response = anon_client.post("/logout")

    assert response.status_code == 303
    assert anon_client.get("/").status_code == 302


def test_request_from_disallowed_ip_is_blocked(dashboard_app):
    from fastapi.testclient import TestClient

    with TestClient(dashboard_app, client=("8.8.8.8", 50000)) as client:
        assert client.get("/login").status_code == 403
