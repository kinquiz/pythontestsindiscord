from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import pytest

import database
import moderation_actions
from tests.helpers import make_guild, make_http_response, make_member


@pytest.fixture
def log_action_mock(monkeypatch):
    mock = AsyncMock()
    monkeypatch.setattr(moderation_actions, "log_action", mock)
    return mock


class TestUnbanUser:
    async def test_unbans_and_logs(self, log_action_mock):
        guild = make_guild()
        banned_user = SimpleNamespace(id=42)
        guild.fetch_ban = AsyncMock(return_value=SimpleNamespace(user=banned_user))
        guild.unban = AsyncMock()
        moderator = make_member(1)

        result = await moderation_actions.unban_user(guild, 42, moderator)

        assert result is banned_user
        assert guild.fetch_ban.await_args.args[0].id == 42
        guild.unban.assert_awaited_once()
        assert guild.unban.await_args.args[0] is banned_user
        log_action_mock.assert_awaited_once_with(guild, "Unban", moderator, target=banned_user)

    async def test_not_banned_raises_without_logging(self, log_action_mock):
        guild = make_guild()
        guild.fetch_ban = AsyncMock(side_effect=discord.NotFound(make_http_response(404, "Not Found"), "Unknown Ban"))
        guild.unban = AsyncMock()

        with pytest.raises(discord.NotFound):
            await moderation_actions.unban_user(guild, 42, make_member())

        guild.unban.assert_not_awaited()
        log_action_mock.assert_not_awaited()


class TestRevokeWarning:
    @pytest.mark.parametrize("deleted", [True, False])
    async def test_logs_only_when_deleted(self, monkeypatch, log_action_mock, deleted):
        monkeypatch.setattr(database, "delete_warning", AsyncMock(return_value=deleted))

        result = await moderation_actions.revoke_warning(make_guild(), 7, make_member())

        assert result is deleted
        assert log_action_mock.await_count == (1 if deleted else 0)


class TestPurgeUserLogs:
    async def test_deletes_files_and_logs_count(self, monkeypatch, log_action_mock):
        purged = [{"message_id": 1, "attachments": [{"path": "a"}]}, {"message_id": 2, "attachments": []}]
        monkeypatch.setattr(database, "purge_user_messages", AsyncMock(return_value=purged))
        delete_files = AsyncMock()
        monkeypatch.setattr(moderation_actions, "delete_attachment_files", delete_files)
        guild, user = make_guild(guild_id=5), make_member(9)

        count = await moderation_actions.purge_user_logs(guild, user, make_member(1))

        assert count == 2
        database.purge_user_messages.assert_awaited_once_with(5, 9)
        assert delete_files.await_count == 2
        assert "2 logged message(s)" in log_action_mock.await_args.kwargs["reason"]

    async def test_nothing_to_purge(self, monkeypatch, log_action_mock):
        monkeypatch.setattr(database, "purge_user_messages", AsyncMock(return_value=[]))

        assert await moderation_actions.purge_user_logs(make_guild(), make_member(9), make_member(1)) == 0
        log_action_mock.assert_awaited_once()
