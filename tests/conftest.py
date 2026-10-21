"""Shared fixtures: an isolated SQLite database, a dashboard TestClient and a network guard."""
import ipaddress
from unittest.mock import MagicMock

import aiohttp
import pytest
from fastapi.testclient import TestClient

import config
import database


def _no_network_session(*args, **kwargs):
    raise RuntimeError("Tests must not open real HTTP sessions; mock twitch_api._send or aiohttp.ClientSession")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Fails any test that would send a real request through aiohttp (e.g. to Twitch)."""
    monkeypatch.setattr(aiohttp, "ClientSession", _no_network_session)


@pytest.fixture
async def db(tmp_path, monkeypatch):
    """Fresh database file per test."""
    monkeypatch.setattr(database, "DB_PATH", str(tmp_path / "test.db"))
    await database.init_db()


@pytest.fixture
def fake_bot():
    bot = MagicMock()
    bot.guilds = []
    bot.get_guild.return_value = None
    bot.get_channel.return_value = None
    bot.get_user.return_value = None
    return bot


@pytest.fixture
def dashboard_app(monkeypatch, fake_bot):
    """Dashboard app that accepts requests from localhost."""
    monkeypatch.setattr(config, "DASHBOARD_SECRET_KEY", "test-secret")
    monkeypatch.setattr(config, "ALLOWED_IP_NETWORKS", [ipaddress.ip_network("127.0.0.0/8")])
    from web.app import create_app

    return create_app(fake_bot)


@pytest.fixture
def anon_client(dashboard_app):
    """Client without a session."""
    with TestClient(dashboard_app, client=("127.0.0.1", 50000), follow_redirects=False) as client:
        yield client


@pytest.fixture
def api_client(dashboard_app):
    """Client with the API auth dependency overridden to a logged-in user."""
    from web.deps import require_login_api

    dashboard_app.dependency_overrides[require_login_api] = lambda: "admin"
    with TestClient(dashboard_app, client=("127.0.0.1", 50000)) as client:
        yield client
    dashboard_app.dependency_overrides.clear()
