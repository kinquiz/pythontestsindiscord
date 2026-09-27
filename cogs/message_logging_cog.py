"""
Message logging: stores messages, edits and deletions, purges old logs daily,
and provides /restore-message, /snipe and /purge-user-logs.
"""
import logging
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

import config
import database
import moderation_actions
from utils.attachments import delete_attachment_files, save_attachments
from utils.embeds import error_embed, success_embed
from utils.message_embeds import build_message_embed, build_message_files

logger = logging.getLogger("bot.message_logging")


class MessageLoggingCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self) -> None:
        self.purge_old_logs.start()

    async def cog_unload(self) -> None:
        self.purge_old_logs.cancel()

    """--- Listeners ---"""

    @staticmethod
    def _is_bot_or_webhook(message: discord.Message) -> bool:
        """True for bot or webhook messages (webhooks don't always set author.bot)."""
        return message.author.bot or message.webhook_id is not None

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if not config.MESSAGE_LOGGING_ENABLED or message.guild is None:
            return
        if self._is_bot_or_webhook(message) and not config.LOG_BOT_MESSAGES:
            return
        if not config.should_log_channel(message.channel.id):
            return

        attachments = await save_attachments(message)
        await database.log_message(
            message_id=message.id,
            guild_id=message.guild.id,
            channel_id=message.channel.id,
            author_id=message.author.id,
            content=message.content,
            attachments=attachments,
            created_at=int(message.created_at.timestamp()),
        )

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message) -> None:
        if not config.MESSAGE_LOGGING_ENABLED or after.guild is None:
            return
        if self._is_bot_or_webhook(after) and not config.LOG_BOT_MESSAGES:
            return
        if not config.should_log_channel(after.channel.id):
            return

        """
        Compare with the stored content, not `before` (empty for uncached messages).
        Skip messages that were never logged and edits without a content change (e.g. embed unfurls).
        """
        existing = await database.get_message(after.id)
        if existing is None:
            return
        if existing["content"] == after.content:
            return

        await database.record_edit(after.id, existing["content"], after.content, int(time.time()))

    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message) -> None:
        if not config.MESSAGE_LOGGING_ENABLED or message.guild is None:
            return
        if self._is_bot_or_webhook(message) and not config.LOG_BOT_MESSAGES:
            return
        await database.mark_deleted(message.id, int(time.time()))

    @commands.Cog.listener()
    async def on_bulk_message_delete(self, messages: list[discord.Message]) -> None:
        if not config.MESSAGE_LOGGING_ENABLED:
            return
        message_ids = [message.id for message in messages if message.guild is not None]
        if message_ids:
            await database.mark_deleted_bulk(message_ids, int(time.time()))

    @tasks.loop(hours=24)
    async def purge_old_logs(self) -> None:
        """Daily: deletes logs older than the retention window. Errors are logged, not raised, so the loop keeps running."""
        try:
            cutoff = int(time.time()) - config.MESSAGE_RETENTION_DAYS * 86400
            purged = await database.purge_older_than(cutoff)
            if not purged:
                return
            for record in purged:
                await delete_attachment_files(record["attachments"])
            logger.info("Purged %d message log(s) older than %d day(s)", len(purged), config.MESSAGE_RETENTION_DAYS)
        except Exception:
            logger.exception("Retention purge failed; will retry on the next scheduled run")

    @purge_old_logs.before_loop
    async def before_purge_old_logs(self) -> None:
        """Waits for the DB tables and the bot connection before the first purge."""
        await database.ready.wait()
        await self.bot.wait_until_ready()

    """--- Commands ---"""

    @app_commands.command(name="restore-message", description="Repost a logged message by its ID (e.g. one that was deleted).")
    @app_commands.describe(message_id="The ID of the logged message to restore")
    @app_commands.checks.has_permissions(manage_messages=True)
    @app_commands.guild_only()
    async def restore_message(self, interaction: discord.Interaction, message_id: str) -> None:
        try:
            mid = int(message_id)
        except ValueError:
            await interaction.response.send_message(
                embed=error_embed("Invalid ID", "That doesn't look like a valid message ID."), ephemeral=True
            )
            return

        record = await database.get_message(mid)
        if record is None or record["guild_id"] != interaction.guild.id:
            await interaction.response.send_message(
                embed=error_embed("Not Found", "No logged message with that ID in this server."), ephemeral=True
            )
            return

        embed = build_message_embed(record, "📄 Restored Message")
        await interaction.response.send_message(embed=embed, files=build_message_files(record), ephemeral=True)

    @app_commands.command(name="snipe", description="Show the most recently deleted message in a channel.")
    @app_commands.describe(channel="Channel to check (defaults to the current channel)")
    @app_commands.checks.has_permissions(manage_messages=True)
    @app_commands.guild_only()
    async def snipe(self, interaction: discord.Interaction, channel: discord.TextChannel | None = None) -> None:
        target_channel = channel or interaction.channel
        record = await database.get_last_deleted_message(target_channel.id)
        if record is None:
            await interaction.response.send_message(
                embed=error_embed("Nothing to Snipe", f"No recently deleted messages in {target_channel.mention}."),
                ephemeral=True,
            )
            return

        embed = build_message_embed(record, "🔍 Sniped Message")
        await interaction.response.send_message(embed=embed, files=build_message_files(record), ephemeral=True)

    @app_commands.command(name="purge-user-logs", description="Permanently erase a user's stored message logs.")
    @app_commands.describe(user="The user whose logged messages should be deleted")
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.guild_only()
    async def purge_user_logs(self, interaction: discord.Interaction, user: discord.User) -> None:
        await interaction.response.defer(ephemeral=True)

        purged_count = await moderation_actions.purge_user_logs(interaction.guild, user, interaction.user)

        await interaction.followup.send(
            embed=success_embed("User Logs Purged", f"Deleted {purged_count} logged message(s) for {user.mention}."),
            ephemeral=True,
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(MessageLoggingCog(bot))
