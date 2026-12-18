from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
from discord import app_commands

import bot as bot_module
from utils import checks
from tests.helpers import make_http_response, make_interaction, sent_embed


@pytest.fixture
def log_action_mock(monkeypatch):
    mock = AsyncMock()
    monkeypatch.setattr(bot_module, "log_action", mock)
    return mock


def wrapped(exc):
    """How discord.py delivers exceptions raised inside a command body."""
    return app_commands.CommandInvokeError(MagicMock(name="cmd"), exc)


class TestErrorHandler:
    @pytest.mark.parametrize(
        "error, title",
        [
            (app_commands.MissingPermissions(["ban_members"]), "❌ Missing Permissions"),
            (app_commands.BotMissingPermissions(["ban_members"]), "❌ Bot Missing Permissions"),
            (app_commands.CommandOnCooldown(MagicMock(), 2.5), "❌ Slow Down"),
            (app_commands.CheckFailure(), "❌ Check Failed"),
            (wrapped(discord.Forbidden(make_http_response(403, "Forbidden"), "no")), "❌ Forbidden"),
            (wrapped(discord.NotFound(make_http_response(404, "Not Found"), "no")), "❌ Not Found"),
            (wrapped(discord.HTTPException(make_http_response(500, "Error"), "no")), "❌ Discord API Error"),
            (wrapped(ValueError("bug")), "❌ Something Went Wrong"),
        ],
    )
    async def test_maps_errors_to_embeds(self, log_action_mock, error, title):
        interaction = make_interaction()

        await bot_module.on_app_command_error(interaction, error)

        assert sent_embed(interaction.response.send_message).title == title
        assert interaction.response.send_message.await_args.kwargs["ephemeral"] is True
        log_action_mock.assert_not_awaited()

    async def test_admin_role_denial_is_logged(self, log_action_mock):
        interaction = make_interaction()

        await bot_module.on_app_command_error(interaction, checks.AdminRoleRequired("ban"))

        assert sent_embed(interaction.response.send_message).title == "❌ Access Denied"
        assert log_action_mock.await_args.args[1] == "Access Denied"
        assert "/ban" in log_action_mock.await_args.kwargs["reason"]

    async def test_uses_followup_when_already_responded(self, log_action_mock):
        interaction = make_interaction()
        interaction.response.is_done.return_value = True

        await bot_module.on_app_command_error(interaction, app_commands.CheckFailure())

        interaction.followup.send.assert_awaited_once()
        interaction.response.send_message.assert_not_awaited()

    async def test_missing_permissions_are_listed(self, log_action_mock):
        interaction = make_interaction()

        await bot_module.on_app_command_error(interaction, app_commands.BotMissingPermissions(["kick_members"]))

        assert "kick_members" in sent_embed(interaction.response.send_message).description


class TestInteractionCheck:
    @pytest.fixture
    def record_mock(self, monkeypatch):
        mock = MagicMock()
        monkeypatch.setattr(bot_module.stats, "record_command_use", mock)
        return mock

    def make_command_interaction(self, name):
        interaction = MagicMock()
        interaction.type = discord.InteractionType.application_command
        interaction.command.qualified_name = name
        return interaction

    async def test_non_command_interactions_pass(self, record_mock):
        interaction = MagicMock(type=discord.InteractionType.component)
        assert await bot_module.bot.tree.interaction_check(interaction) is True
        record_mock.assert_not_called()

    async def test_admin_command_denied_for_non_admin(self, record_mock, monkeypatch):
        monkeypatch.setattr(checks, "is_admin", lambda interaction: False)

        with pytest.raises(checks.AdminRoleRequired):
            await bot_module.bot.tree.interaction_check(self.make_command_interaction("ban"))
        record_mock.assert_not_called()

    async def test_admin_command_allowed_for_admin(self, record_mock, monkeypatch):
        monkeypatch.setattr(checks, "is_admin", lambda interaction: True)

        assert await bot_module.bot.tree.interaction_check(self.make_command_interaction("ban")) is True
        record_mock.assert_called_once()

    async def test_public_command_skips_admin_check(self, record_mock, monkeypatch):
        monkeypatch.setattr(checks, "is_admin", MagicMock(side_effect=AssertionError("should not be called")))

        assert await bot_module.bot.tree.interaction_check(self.make_command_interaction("warnings")) is True
        record_mock.assert_called_once()


class TestSetupHook:
    @pytest.fixture
    def startup(self, monkeypatch):
        """Stubs everything setup_hook touches outside the process."""
        bot = bot_module.bot
        mocks = MagicMock()
        mocks.init_db = AsyncMock()
        mocks.load_extension = AsyncMock()
        mocks.sync = AsyncMock()
        monkeypatch.setattr(bot_module.database, "init_db", mocks.init_db)
        monkeypatch.setattr(bot_module.stats, "mark_started", mocks.mark_started)
        monkeypatch.setattr(bot, "load_extension", mocks.load_extension)
        monkeypatch.setattr(bot.tree, "sync", mocks.sync)
        monkeypatch.setattr(bot.tree, "copy_global_to", mocks.copy_global_to)
        monkeypatch.setattr(bot_module.config, "DASHBOARD_ENABLED", False)
        return mocks

    async def test_initializes_db_and_loads_all_extensions(self, startup, monkeypatch):
        monkeypatch.setattr(bot_module.config, "GUILD_ID", None)

        await bot_module.bot.setup_hook()

        startup.init_db.assert_awaited_once()
        startup.mark_started.assert_called_once()
        loaded = [c.args[0] for c in startup.load_extension.await_args_list]
        assert loaded == list(bot_module.EXTENSIONS)
        startup.sync.assert_awaited_once_with()

    async def test_guild_sync_when_guild_id_set(self, startup, monkeypatch):
        monkeypatch.setattr(bot_module.config, "GUILD_ID", "123")

        await bot_module.bot.setup_hook()

        guild = startup.sync.await_args.kwargs["guild"]
        assert guild.id == 123
        startup.copy_global_to.assert_called_once()

    async def test_dashboard_skipped_without_secrets(self, startup, monkeypatch):
        monkeypatch.setattr(bot_module.config, "GUILD_ID", None)
        monkeypatch.setattr(bot_module.config, "DASHBOARD_ENABLED", True)
        monkeypatch.setattr(bot_module.config, "DASHBOARD_SECRET_KEY", None)
        start_dashboard = MagicMock()
        monkeypatch.setattr(bot_module.ModBot, "_start_dashboard", start_dashboard)

        await bot_module.bot.setup_hook()

        start_dashboard.assert_not_called()

    async def test_dashboard_skipped_with_short_session_key(self, startup, monkeypatch):
        monkeypatch.setattr(bot_module.config, "GUILD_ID", None)
        monkeypatch.setattr(bot_module.config, "DASHBOARD_ENABLED", True)
        monkeypatch.setattr(bot_module.config, "DASHBOARD_PASSWORD_HASH", "configured")
        monkeypatch.setattr(bot_module.config, "DASHBOARD_SECRET_KEY", "too-short")
        start_dashboard = MagicMock()
        monkeypatch.setattr(bot_module.ModBot, "_start_dashboard", start_dashboard)

        await bot_module.bot.setup_hook()

        start_dashboard.assert_not_called()


async def test_main_requires_token(monkeypatch):
    monkeypatch.setattr(bot_module.config, "BOT_TOKEN", None)
    with pytest.raises(RuntimeError, match="BOT_TOKEN"):
        await bot_module.main()
