from unittest.mock import AsyncMock

import discord
import pytest

import database
import moderation_actions
from tests.helpers import make_guild, make_http_response


@pytest.fixture
def db_mocks(monkeypatch):
    mocks = {
        "count_warnings": AsyncMock(return_value=1),
        "search_warnings": AsyncMock(return_value=[{"id": 1}]),
        "get_warning": AsyncMock(return_value={"id": 7, "guild_id": 100}),
        "delete_warning": AsyncMock(return_value=True),
        "count_mod_actions": AsyncMock(return_value=0),
        "search_mod_actions": AsyncMock(return_value=[]),
    }
    for name, mock in mocks.items():
        monkeypatch.setattr(database, name, mock)
    return mocks


def test_list_warnings(api_client, db_mocks):
    body = api_client.get("/api/warnings", params={"user_id": 5, "page": 2, "page_size": 10}).json()

    assert body == {"total": 1, "page": 2, "page_size": 10, "items": [{"id": 1}]}
    assert db_mocks["search_warnings"].await_args.kwargs == {
        "guild_id": None, "user_id": 5, "moderator_id": None, "limit": 10, "offset": 10,
    }


def test_list_mod_actions(api_client, db_mocks):
    body = api_client.get("/api/mod-actions", params={"action": "Kick", "moderator_id": "web-dashboard"}).json()

    assert body["action_types"] == sorted(body["action_types"])
    kwargs = db_mocks["search_mod_actions"].await_args.kwargs
    assert kwargs["action"] == "Kick"
    assert kwargs["moderator_id"] == "web-dashboard"


class TestRevokeWarning:
    def test_not_found(self, api_client, db_mocks):
        db_mocks["get_warning"].return_value = None
        assert api_client.delete("/api/warnings/7").status_code == 404

    def test_through_shared_action_when_guild_available(self, api_client, db_mocks, fake_bot, monkeypatch):
        fake_bot.get_guild.return_value = make_guild()
        revoke = AsyncMock(return_value=True)
        monkeypatch.setattr(moderation_actions, "revoke_warning", revoke)

        response = api_client.delete("/api/warnings/7")

        assert response.json() == {"revoked": True}
        revoke.assert_awaited_once()
        db_mocks["delete_warning"].assert_not_awaited()

    def test_direct_delete_when_guild_unavailable(self, api_client, db_mocks):
        assert api_client.delete("/api/warnings/7").json() == {"revoked": True}
        db_mocks["delete_warning"].assert_awaited_once_with(7)

    def test_race_with_concurrent_delete(self, api_client, db_mocks):
        db_mocks["delete_warning"].return_value = False
        assert api_client.delete("/api/warnings/7").status_code == 404


class TestUnban:
    URL = "/api/mod-actions/unban"
    BODY = {"guild_id": 100, "target_user_id": 42}

    def test_guild_not_found(self, api_client):
        assert api_client.post(self.URL, json=self.BODY).status_code == 404

    def test_success(self, api_client, fake_bot, monkeypatch):
        fake_bot.get_guild.return_value = make_guild()
        monkeypatch.setattr(moderation_actions, "unban_user", AsyncMock(return_value="user#0042"))

        response = api_client.post(self.URL, json=self.BODY)

        assert response.json() == {"unbanned": True, "user": "user#0042"}
        assert moderation_actions.unban_user.await_args.args[1] == 42

    @pytest.mark.parametrize(
        "error, status",
        [
            (discord.NotFound(make_http_response(404, "Not Found"), "Unknown Ban"), 404),
            (discord.Forbidden(make_http_response(403, "Forbidden"), "Missing Permissions"), 403),
            (discord.HTTPException(make_http_response(500, "Server Error"), "boom"), 502),
        ],
    )
    def test_discord_errors(self, api_client, fake_bot, monkeypatch, error, status):
        fake_bot.get_guild.return_value = make_guild()
        monkeypatch.setattr(moderation_actions, "unban_user", AsyncMock(side_effect=error))

        assert api_client.post(self.URL, json=self.BODY).status_code == status

    def test_missing_body_fields(self, api_client):
        assert api_client.post(self.URL, json={"guild_id": 100}).status_code == 422
