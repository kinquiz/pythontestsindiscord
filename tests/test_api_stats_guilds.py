from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import database
from web import stats


@pytest.fixture
def db_counts(monkeypatch):
    monkeypatch.setattr(database, "count_messages", AsyncMock(return_value=10))
    monkeypatch.setattr(database, "count_warnings", AsyncMock(return_value=2))


def make_guild(guild_id, member_count, icon=None, owner_id=1):
    return SimpleNamespace(id=guild_id, name=f"g{guild_id}", member_count=member_count, icon=icon, owner_id=owner_id)


class TestStats:
    def test_summary(self, api_client, fake_bot, db_counts):
        fake_bot.guilds = [make_guild(1, 5), make_guild(2, None)]
        fake_bot.latency = 0.1234
        fake_bot.user = "Bot#0001"

        body = api_client.get("/api/stats").json()

        assert body["guild_count"] == 2
        assert body["member_count"] == 5
        assert body["latency_ms"] == 123.4
        assert body["bot_user"] == "Bot#0001"
        assert body["total_messages_logged"] == 10
        assert body["warnings_issued"] == 2

    @pytest.mark.parametrize("latency", [float("nan"), None])
    def test_unknown_latency_is_null(self, api_client, fake_bot, db_counts, latency):
        fake_bot.latency = latency
        fake_bot.user = None

        body = api_client.get("/api/stats").json()

        assert body["latency_ms"] is None
        assert body["bot_user"] is None


@pytest.mark.parametrize("requested, expected", [(24, 24), (0, 1), (1000, 168)])
def test_history_clamps_hours(api_client, requested, expected):
    body = api_client.get("/api/stats/history", params={"hours": requested}).json()

    assert body["hours"] == expected
    assert len(body["buckets"]) == expected


def test_list_guilds(api_client, fake_bot):
    fake_bot.guilds = [
        make_guild(1, 5, icon=SimpleNamespace(url="https://cdn/icon.png")),
        make_guild(2, 3, owner_id=None),
    ]

    items = api_client.get("/api/guilds").json()["items"]

    assert items[0] == {"id": "1", "name": "g1", "member_count": 5, "icon_url": "https://cdn/icon.png", "owner_id": "1"}
    assert items[1]["icon_url"] is None
    assert items[1]["owner_id"] is None


def test_list_guilds_empty(api_client):
    assert api_client.get("/api/guilds").json() == {"items": []}
