"""Entry point: loads Cogs, syncs slash commands, starts the dashboard, handles command errors globally."""
import asyncio
import logging

import discord
import uvicorn
from discord import app_commands
from discord.ext import commands

import config
import database
from utils import checks
from utils.embeds import error_embed
from utils.modlog import log_action
from web import stats
from web.app import create_app

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("bot")

"""Members intent: roles/timeouts; message_content: message logging needs the text of every message."""
intents = discord.Intents.default()
intents.members = True
intents.message_content = True

EXTENSIONS = (
    "cogs.admin_cog",
    "cogs.moderation_cog",
    "cogs.message_logging_cog",
    "cogs.stats_channels_cog",
    "cogs.twitch_notifications_cog",
    "cogs.autorole",
)


class StatsTrackingTree(app_commands.CommandTree):
    """Command tree that runs the admin-role gate and records command usage before every command."""

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.type != discord.InteractionType.application_command or interaction.command is None:
            return True

        command_name = interaction.command.qualified_name
        if command_name in checks.ADMIN_ONLY_COMMANDS and not checks.is_admin(interaction):
            raise checks.AdminRoleRequired(command_name)

        stats.record_command_use()
        return True


class ModBot(commands.Bot):
    def __init__(self):
        super().__init__(
            command_prefix=config.COMMAND_PREFIX,
            intents=intents,
            help_command=None,
            tree_cls=StatsTrackingTree,
        )

    async def setup_hook(self) -> None:
        """Initializes the DB, loads Cogs, syncs commands and starts the dashboard if configured."""
        await database.init_db()
        logger.info("Database initialized")
        stats.mark_started()

        for extension in EXTENSIONS:
            await self.load_extension(extension)
            logger.info("Loaded extension: %s", extension)

        if config.GUILD_ID:
            """Guild-scoped sync is near-instant (handy for development)."""
            guild = discord.Object(id=int(config.GUILD_ID))
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
            logger.info("Synced commands to guild %s", config.GUILD_ID)
        else:
            await self.tree.sync()
            logger.info("Synced global commands (can take up to an hour to appear)")

        if config.DASHBOARD_ENABLED:
            if not config.DASHBOARD_PASSWORD_HASH or not config.DASHBOARD_SECRET_KEY:
                logger.error(
                    "Dashboard is enabled but DASHBOARD_PASSWORD_HASH and/or "
                    "DASHBOARD_SECRET_KEY are not set in .env — skipping dashboard "
                    "startup. Run `python -m web.hash_password` to generate a hash."
                )
            else:
                self.loop.create_task(self._start_dashboard())

    async def _start_dashboard(self) -> None:
        """Runs the dashboard inside the bot's own event loop (Server.serve(), not uvicorn.run())."""
        app = create_app(self)
        server_config = uvicorn.Config(
            app, host=config.DASHBOARD_HOST, port=config.DASHBOARD_PORT, log_level="warning"
        )
        server = uvicorn.Server(server_config)
        logger.info("Starting dashboard on http://%s:%s", config.DASHBOARD_HOST, config.DASHBOARD_PORT)
        try:
            await server.serve()
        except Exception:
            logger.exception("Dashboard server crashed")

    async def on_ready(self) -> None:
        logger.info("Logged in as %s (ID: %s)", self.user, self.user.id)
        logger.info("Members intent: %s", self.intents.members)
        logger.info("Connected guilds: %s", [g.name for g in self.guilds])


bot = ModBot()
@bot.listen("on_member_join")
async def debug_member_join(member: discord.Member):
    logger.warning(
        "[DEBUG JOIN] EVENT RECEIVED | User: %s | Guild: %s",
        member,
        member.guild.name
    )

@bot.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
    """Maps any app command error to an ephemeral error embed.
    Discord exceptions raised inside a command arrive wrapped in CommandInvokeError,
    so those are matched on `original`.
    """
    original = getattr(error, "original", error)
    if isinstance(error, checks.AdminRoleRequired):
        """Must precede the generic CheckFailure branch (it's a subclass)."""
        logger.warning("Denied /%s for %s (missing admin role)", error.command_name, interaction.user)
        await log_action(
            interaction.guild, "Access Denied", interaction.user,
            reason=f"Attempted to use /{error.command_name} without the admin role",
        )
        embed = error_embed("Access Denied", "You don't have permission to use this command.")
    elif isinstance(error, app_commands.MissingPermissions):
        embed = error_embed("Missing Permissions", "You don't have permission to use this command.")
    elif isinstance(error, app_commands.BotMissingPermissions):
        missing = ", ".join(error.missing_permissions)
        embed = error_embed("Bot Missing Permissions", f"I need the following permission(s): `{missing}`.")
    elif isinstance(error, app_commands.CommandOnCooldown):
        embed = error_embed("Slow Down", f"Try again in {error.retry_after:.1f}s.")
    elif isinstance(error, app_commands.CheckFailure):
        embed = error_embed("Check Failed", "You don't meet the requirements to use this command.")
    elif isinstance(original, discord.Forbidden):
        embed = error_embed("Forbidden", "Discord refused that action — check my role position and permissions.")
    elif isinstance(original, discord.NotFound):
        embed = error_embed("Not Found", "That Discord resource no longer exists.")
    elif isinstance(original, discord.HTTPException):
        logger.warning("Discord API error in an app command: %s", original)
        embed = error_embed("Discord API Error", "Discord rejected that request. Please try again in a moment.")
    else:
        logger.exception("Unhandled app command error", exc_info=original)
        embed = error_embed("Something Went Wrong", "An unexpected error occurred while running that command.")
    if interaction.response.is_done():
        await interaction.followup.send(embed=embed, ephemeral=True)
    else:
        await interaction.response.send_message(embed=embed, ephemeral=True)

async def main() -> None:
    if not config.BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN is not set. Copy .env.example to .env and fill it in.")
    async with bot:
        await bot.start(config.BOT_TOKEN)

if __name__ == "__main__":
    asyncio.run(main())
