from unittest.mock import AsyncMock

import pytest

import database
import moderation_actions
from tests.helpers import make_guild


@pytest.fixture
def db_mocks(monkeypatch):
    mocks = {
        "count_logged_users": AsyncMock(return_value=2),
        "list_logged_users": AsyncMock(return_value=[
            {"author_id": 1, "message_count": 5, "last_seen": 100},
            {"author_id": 2, "message_count": 1, "last_seen": 50},
        ]),
        "get_warnings": AsyncMock(return_value=[{"id": 3}]),
    }
    for name, mock in mocks.items():
        monkeypatch.setattr(database, name, mock)
    return mocks


def test_list_users_resolves_cached_names(api_client, db_mocks, fake_bot):
    fake_bot.get_user.side_effect = lambda user_id: "alice" if user_id == 1 else None

    body = api_client.get("/api/users", params={"guild_id": 100, "search": "1", "page": 2, "page_size": 5}).json()

    assert body["total"] == 2
    assert [item["display_name"] for item in body["items"]] == ["alice", None]
    db_mocks["list_logged_users"].assert_awaited_once_with(100, "1", limit=5, offset=5)


def test_list_users_requires_guild_id(api_client, db_mocks):
    assert api_client.get("/api/users").status_code == 422


def test_user_warnings(api_client, db_mocks):
    assert api_client.get("/api/users/9/warnings", params={"guild_id": 100}).json() == {"items": [{"id": 3}]}
    db_mocks["get_warnings"].assert_awaited_once_with(100, 9)


class TestPurgeUser:
    def test_guild_not_found(self, api_client):
        assert api_client.post("/api/users/9/purge", json={"guild_id": 100}).status_code == 404

    def test_purges_uncached_user_by_id(self, api_client, fake_bot, monkeypatch):
        fake_bot.get_guild.return_value = make_guild()
        purge = AsyncMock(return_value=4)
        monkeypatch.setattr(moderation_actions, "purge_user_logs", purge)

        response = api_client.post("/api/users/9/purge", json={"guild_id": 100})

        assert response.json() == {"purged_count": 4}
        target = purge.await_args.args[1]
        assert target.id == 9
