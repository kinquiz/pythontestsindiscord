from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

import config
from cogs import message_logging_cog
from tests.helpers import make_interaction, sent_embed

database = message_logging_cog.database


@pytest.fixture
def cog():
    return message_logging_cog.MessageLoggingCog(MagicMock())


@pytest.fixture(autouse=True)
def logging_config(monkeypatch):
    monkeypatch.setattr(config, "MESSAGE_LOGGING_ENABLED", True)
    monkeypatch.setattr(config, "LOG_BOT_MESSAGES", False)
    monkeypatch.setattr(config, "CHANNEL_LOG_MODE", "blacklist")
    monkeypatch.setattr(config, "CHANNEL_BLACKLIST", set())
    monkeypatch.setattr(config, "MESSAGE_RETENTION_DAYS", 7)


@pytest.fixture
def db_mocks(monkeypatch):
    for name in ("log_message", "get_message", "record_edit", "mark_deleted", "mark_deleted_bulk",
                 "purge_older_than", "get_last_deleted_message"):
        monkeypatch.setattr(database, name, AsyncMock(return_value=None))
    monkeypatch.setattr(message_logging_cog, "save_attachments", AsyncMock(return_value=[]))
    return database


def make_message(message_id=1, content="hello", bot=False, webhook_id=None, guild=True, channel_id=100):
    message = MagicMock()
    message.id = message_id
    message.content = content
    message.author.bot = bot
    message.author.id = 10
    message.webhook_id = webhook_id
    message.guild = MagicMock(id=5) if guild else None
    message.channel.id = channel_id
    message.created_at = datetime.fromtimestamp(1_700_000_000, tz=timezone.utc)
    return message


class TestOnMessage:
    async def test_logs_guild_message(self, cog, db_mocks):
        await cog.on_message(make_message())

        kwargs = db_mocks.log_message.await_args.kwargs
        assert kwargs["message_id"] == 1
        assert kwargs["guild_id"] == 5
        assert kwargs["created_at"] == 1_700_000_000

    @pytest.mark.parametrize(
        "message",
        [
            make_message(guild=False),
            make_message(bot=True),
            make_message(webhook_id=123),
        ],
        ids=["dm", "bot", "webhook"],
    )
    async def test_skips_dms_bots_and_webhooks(self, cog, db_mocks, message):
        await cog.on_message(message)
        db_mocks.log_message.assert_not_awaited()

    async def test_logs_bots_when_enabled(self, cog, db_mocks, monkeypatch):
        monkeypatch.setattr(config, "LOG_BOT_MESSAGES", True)
        await cog.on_message(make_message(bot=True))
        db_mocks.log_message.assert_awaited_once()

    async def test_skips_blacklisted_channel(self, cog, db_mocks, monkeypatch):
        monkeypatch.setattr(config, "CHANNEL_BLACKLIST", {100})
        await cog.on_message(make_message(channel_id=100))
        db_mocks.log_message.assert_not_awaited()

    async def test_disabled_logging(self, cog, db_mocks, monkeypatch):
        monkeypatch.setattr(config, "MESSAGE_LOGGING_ENABLED", False)
        await cog.on_message(make_message())
        db_mocks.log_message.assert_not_awaited()


class TestOnMessageEdit:
    async def test_records_change_against_stored_content(self, cog, db_mocks):
        db_mocks.get_message.return_value = {"content": "stored"}

        await cog.on_message_edit(make_message(content=""), make_message(content="new"))

        args = db_mocks.record_edit.await_args.args
        assert args[:3] == (1, "stored", "new")

    async def test_unknown_message_is_ignored(self, cog, db_mocks):
        await cog.on_message_edit(make_message(), make_message(content="new"))
        db_mocks.record_edit.assert_not_awaited()

    async def test_unchanged_content_is_ignored(self, cog, db_mocks):
        db_mocks.get_message.return_value = {"content": "same"}
        await cog.on_message_edit(make_message(), make_message(content="same"))
        db_mocks.record_edit.assert_not_awaited()

    async def test_bot_edit_is_ignored(self, cog, db_mocks):
        await cog.on_message_edit(make_message(), make_message(bot=True))
        db_mocks.get_message.assert_not_awaited()


class TestDisabledLogging:
    @pytest.fixture(autouse=True)
    def disable(self, monkeypatch):
        monkeypatch.setattr(config, "MESSAGE_LOGGING_ENABLED", False)

    async def test_edit(self, cog, db_mocks):
        await cog.on_message_edit(make_message(), make_message(content="new"))
        db_mocks.get_message.assert_not_awaited()

    async def test_delete(self, cog, db_mocks):
        await cog.on_message_delete(make_message())
        db_mocks.mark_deleted.assert_not_awaited()

    async def test_bulk_delete(self, cog, db_mocks):
        await cog.on_bulk_message_delete([make_message()])
        db_mocks.mark_deleted_bulk.assert_not_awaited()


async def test_edit_in_excluded_channel_is_ignored(cog, db_mocks, monkeypatch):
    monkeypatch.setattr(config, "CHANNEL_BLACKLIST", {100})
    await cog.on_message_edit(make_message(), make_message(content="new", channel_id=100))
    db_mocks.get_message.assert_not_awaited()


class TestDeletes:
    async def test_marks_deleted(self, cog, db_mocks):
        await cog.on_message_delete(make_message(message_id=3))
        assert db_mocks.mark_deleted.await_args.args[0] == 3

    async def test_dm_delete_is_ignored(self, cog, db_mocks):
        await cog.on_message_delete(make_message(guild=False))
        db_mocks.mark_deleted.assert_not_awaited()

    async def test_bulk_delete_skips_dm_messages(self, cog, db_mocks):
        await cog.on_bulk_message_delete([make_message(1), make_message(2, guild=False), make_message(3)])
        assert db_mocks.mark_deleted_bulk.await_args.args[0] == [1, 3]

    async def test_bulk_delete_with_no_guild_messages(self, cog, db_mocks):
        await cog.on_bulk_message_delete([make_message(guild=False)])
        db_mocks.mark_deleted_bulk.assert_not_awaited()


class TestRetentionPurge:
    async def test_purges_and_deletes_files(self, cog, db_mocks, monkeypatch):
        db_mocks.purge_older_than.return_value = [{"attachments": [{"path": "a"}]}, {"attachments": []}]
        delete_files = AsyncMock()
        monkeypatch.setattr(message_logging_cog, "delete_attachment_files", delete_files)
        monkeypatch.setattr(message_logging_cog.time, "time", lambda: 1_000_000)

        await cog.purge_old_logs.coro(cog)

        db_mocks.purge_older_than.assert_awaited_once_with(1_000_000 - 7 * 86400)
        assert delete_files.await_count == 2

    async def test_nothing_to_purge(self, cog, db_mocks, monkeypatch):
        delete_files = AsyncMock()
        monkeypatch.setattr(message_logging_cog, "delete_attachment_files", delete_files)
        db_mocks.purge_older_than.return_value = []

        await cog.purge_old_logs.coro(cog)

        delete_files.assert_not_awaited()

    async def test_errors_do_not_propagate(self, cog, db_mocks):
        db_mocks.purge_older_than.side_effect = RuntimeError("disk error")
        await cog.purge_old_logs.coro(cog)


class TestRestoreMessage:
    async def test_invalid_id(self, cog, db_mocks):
        interaction = make_interaction()
        await cog.restore_message.callback(cog, interaction, "abc")
        assert sent_embed(interaction.response.send_message).title == "❌ Invalid ID"

    async def test_message_from_another_guild_is_hidden(self, cog, db_mocks):
        db_mocks.get_message.return_value = {"guild_id": 999}
        interaction = make_interaction()

        await cog.restore_message.callback(cog, interaction, "1")

        assert sent_embed(interaction.response.send_message).title == "❌ Not Found"

    async def test_restores(self, cog, db_mocks, monkeypatch):
        interaction = make_interaction()
        db_mocks.get_message.return_value = {"guild_id": interaction.guild.id}
        monkeypatch.setattr(message_logging_cog, "build_message_embed", MagicMock(return_value="EMBED"))
        monkeypatch.setattr(message_logging_cog, "build_message_files", MagicMock(return_value=[]))

        await cog.restore_message.callback(cog, interaction, "1")

        assert interaction.response.send_message.await_args.kwargs["embed"] == "EMBED"


class TestSnipe:
    async def test_nothing_to_snipe(self, cog, db_mocks):
        interaction = make_interaction()

        await cog.snipe.callback(cog, interaction, None)

        db_mocks.get_last_deleted_message.assert_awaited_once_with(interaction.channel.id)
        assert sent_embed(interaction.response.send_message).title == "❌ Nothing to Snipe"

    async def test_uses_given_channel(self, cog, db_mocks, monkeypatch):
        db_mocks.get_last_deleted_message.return_value = {"content": "x"}
        monkeypatch.setattr(message_logging_cog, "build_message_embed", MagicMock(return_value="EMBED"))
        monkeypatch.setattr(message_logging_cog, "build_message_files", MagicMock(return_value=[]))
        channel = MagicMock(id=777)

        await cog.snipe.callback(cog, make_interaction(), channel)

        db_mocks.get_last_deleted_message.assert_awaited_once_with(777)


async def test_purge_user_logs_command(cog, monkeypatch):
    purge = AsyncMock(return_value=3)
    monkeypatch.setattr(message_logging_cog.moderation_actions, "purge_user_logs", purge)
    interaction, user = make_interaction(), MagicMock(mention="<@9>")

    await cog.purge_user_logs.callback(cog, interaction, user)

    interaction.response.defer.assert_awaited_once_with(ephemeral=True)
    assert "Deleted 3 logged message(s)" in sent_embed(interaction.followup.send).description
