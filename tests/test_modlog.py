from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

import config
import database
from utils import modlog
from tests.helpers import make_guild, make_http_response, make_member, sent_embed


@pytest.fixture
def log_channel():
    channel = MagicMock()
    channel.name = config.LOG_CHANNEL_NAME
    channel.send = AsyncMock()
    return channel


@pytest.fixture
def persist_mock(monkeypatch):
    mock = AsyncMock(return_value=1)
    monkeypatch.setattr(database, "log_mod_action", mock)
    return mock


class TestTruncate:
    def test_short_value_unchanged(self):
        assert modlog._truncate("abc", limit=5) == "abc"

    def test_value_at_limit_unchanged(self):
        assert modlog._truncate("abcde", limit=5) == "abcde"

    def test_long_value_is_cut_with_ellipsis(self):
        result = modlog._truncate("x" * 2000)
        assert len(result) == 1024
        assert result.endswith("...")


class TestLogAction:
    async def test_no_guild_does_nothing(self, persist_mock):
        await modlog.log_action(None, "Kick", make_member())
        persist_mock.assert_not_awaited()

    async def test_persists_and_posts_embed(self, persist_mock, log_channel):
        guild = make_guild(guild_id=10, text_channels=[log_channel])
        moderator, target = make_member(1), make_member(2)

        await modlog.log_action(guild, "Kick", moderator, target=target, reason="spam", extra={"Note": 5})

        kwargs = persist_mock.await_args.kwargs
        assert kwargs["guild_id"] == 10
        assert kwargs["action"] == "Kick"
        assert kwargs["moderator_id"] == "1"
        assert kwargs["target_id"] == 2
        assert kwargs["reason"] == "spam"

        embed = sent_embed(log_channel.send)
        assert embed.title == "🛠️ Kick"
        assert [f.name for f in embed.fields] == ["Moderator", "Target", "Reason", "Note"]
        assert embed.fields[2].value == "spam"
        assert embed.fields[3].value == "5"

    async def test_explicit_target_id_wins(self, persist_mock):
        await modlog.log_action(make_guild(), "Restore", make_member(1), target_id=99)
        assert persist_mock.await_args.kwargs["target_id"] == 99

    async def test_missing_reason_placeholder(self, persist_mock, log_channel):
        await modlog.log_action(make_guild(text_channels=[log_channel]), "Unmute", make_member())
        embed = sent_embed(log_channel.send)
        assert embed.fields[-1].value == "No reason provided"

    async def test_target_without_mention_uses_id(self, persist_mock, log_channel):
        await modlog.log_action(
            make_guild(text_channels=[log_channel]), "Purge", make_member(), target=discord.Object(id=55)
        )
        target_field = sent_embed(log_channel.send).fields[1]
        assert target_field.value == "<@55> (`55`)"

    async def test_persist_false_skips_database(self, persist_mock, log_channel):
        await modlog.log_action(make_guild(text_channels=[log_channel]), "Warn", make_member(), persist=False)
        persist_mock.assert_not_awaited()
        log_channel.send.assert_awaited_once()

    async def test_database_error_is_swallowed(self, monkeypatch, log_channel):
        monkeypatch.setattr(database, "log_mod_action", AsyncMock(side_effect=RuntimeError("db down")))
        await modlog.log_action(make_guild(text_channels=[log_channel]), "Kick", make_member())
        log_channel.send.assert_awaited_once()

    async def test_no_log_channel_still_persists(self, persist_mock):
        other = SimpleNamespace(name="general")
        await modlog.log_action(make_guild(text_channels=[other]), "Kick", make_member())
        persist_mock.assert_awaited_once()

    async def test_discord_send_error_is_swallowed(self, persist_mock, log_channel):
        log_channel.send.side_effect = discord.Forbidden(make_http_response(), "no perms")
        await modlog.log_action(make_guild(text_channels=[log_channel]), "Kick", make_member())
