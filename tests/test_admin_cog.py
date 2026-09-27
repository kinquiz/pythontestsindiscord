from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from cogs import admin_cog
from tests.helpers import make_http_response, make_interaction, make_member, sent_embed


@pytest.fixture
def cog():
    return admin_cog.AdminCog(MagicMock())


@pytest.fixture
def log_action_mock(monkeypatch):
    mock = AsyncMock()
    monkeypatch.setattr(admin_cog, "log_action", mock)
    return mock


@pytest.fixture
def allow_moderation(monkeypatch):
    monkeypatch.setattr(admin_cog, "can_moderate", lambda actor, target: True)


@pytest.fixture
def deny_moderation(monkeypatch):
    monkeypatch.setattr(admin_cog, "can_moderate", lambda actor, target: False)


class TestKick:
    async def test_kicks_and_logs(self, cog, log_action_mock, allow_moderation):
        interaction, target = make_interaction(), make_member(2)

        await cog.kick.callback(cog, interaction, target, "spam")

        target.kick.assert_awaited_once_with(reason="spam")
        assert sent_embed(interaction.response.send_message).title == "✅ Member Kicked"
        assert log_action_mock.await_args.args[1] == "Kick"

    async def test_refuses_equal_or_higher_role(self, cog, log_action_mock, deny_moderation):
        interaction, target = make_interaction(), make_member(2)

        await cog.kick.callback(cog, interaction, target, None)

        target.kick.assert_not_awaited()
        log_action_mock.assert_not_awaited()
        assert interaction.response.send_message.await_args.kwargs["ephemeral"] is True


class TestBan:
    async def test_bans_with_message_deletion(self, cog, log_action_mock, allow_moderation):
        interaction, target = make_interaction(), make_member(2)

        await cog.ban.callback(cog, interaction, target, "raid", 2)

        target.ban.assert_awaited_once_with(reason="raid", delete_message_seconds=2 * 86400)
        assert log_action_mock.await_args.kwargs["extra"] == {"Messages Deleted": "Last 2 day(s)"}

    async def test_no_extra_when_nothing_deleted(self, cog, log_action_mock, allow_moderation):
        await cog.ban.callback(cog, make_interaction(), make_member(2), None, 0)
        assert log_action_mock.await_args.kwargs["extra"] is None

    async def test_refuses_equal_or_higher_role(self, cog, log_action_mock, deny_moderation):
        target = make_member(2)
        await cog.ban.callback(cog, make_interaction(), target, None, 0)
        target.ban.assert_not_awaited()


class TestUnban:
    async def test_unbans(self, cog, monkeypatch):
        unban = AsyncMock(return_value="user#1")
        monkeypatch.setattr(admin_cog.moderation_actions, "unban_user", unban)
        interaction = make_interaction()

        await cog.unban.callback(cog, interaction, "42")

        assert unban.await_args.args[1] == 42
        assert sent_embed(interaction.response.send_message).title == "✅ Member Unbanned"

    async def test_invalid_id(self, cog, monkeypatch):
        unban = AsyncMock()
        monkeypatch.setattr(admin_cog.moderation_actions, "unban_user", unban)
        interaction = make_interaction()

        await cog.unban.callback(cog, interaction, "abc")

        unban.assert_not_awaited()
        assert sent_embed(interaction.response.send_message).title == "❌ Invalid ID"

    async def test_not_banned(self, cog, monkeypatch):
        error = discord.NotFound(make_http_response(404, "Not Found"), "Unknown Ban")
        monkeypatch.setattr(admin_cog.moderation_actions, "unban_user", AsyncMock(side_effect=error))
        interaction = make_interaction()

        await cog.unban.callback(cog, interaction, "42")

        assert sent_embed(interaction.response.send_message).title == "❌ Not Banned"


async def test_clear_deletes_and_reports_count(cog, log_action_mock):
    interaction = make_interaction()
    interaction.channel.purge.return_value = [object()] * 3

    await cog.clear.callback(cog, interaction, 5)

    interaction.response.defer.assert_awaited_once_with(ephemeral=True)
    interaction.channel.purge.assert_awaited_once_with(limit=5)
    assert "Deleted 3 message(s)" in sent_embed(interaction.followup.send).description
    log_action_mock.assert_awaited_once()


@pytest.mark.parametrize("seconds, text", [(0, "Slowmode disabled"), (30, "Slowmode set to 30s")])
async def test_slowmode(cog, log_action_mock, seconds, text):
    interaction = make_interaction()

    await cog.slowmode.callback(cog, interaction, seconds)

    assert interaction.channel.edit.await_args.kwargs["slowmode_delay"] == seconds
    assert sent_embed(interaction.response.send_message).description.startswith(text)
