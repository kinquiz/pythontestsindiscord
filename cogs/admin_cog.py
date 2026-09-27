"""Server administration: /kick, /ban, /unban, /clear, /slowmode."""
import discord
from discord import app_commands
from discord.ext import commands

import moderation_actions
from utils.checks import can_moderate
from utils.embeds import error_embed, success_embed
from utils.modlog import log_action


class AdminCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="kick", description="Kick a member from the server.")
    @app_commands.describe(user="The member to kick", reason="Why they're being kicked")
    @app_commands.checks.has_permissions(kick_members=True)
    @app_commands.checks.bot_has_permissions(kick_members=True)
    @app_commands.guild_only()
    async def kick(self, interaction: discord.Interaction, user: discord.Member, reason: str | None = None) -> None:
        if not can_moderate(interaction.user, user):
            await interaction.response.send_message(
                embed=error_embed("Not Allowed", "You can't kick someone with an equal or higher role than you."),
                ephemeral=True,
            )
            return

        await user.kick(reason=reason)
        await interaction.response.send_message(
            embed=success_embed("Member Kicked", f"{user.mention} was kicked.\n**Reason:** {reason or 'No reason provided'}")
        )
        await log_action(interaction.guild, "Kick", interaction.user, target=user, reason=reason)

    @app_commands.command(name="ban", description="Ban a member from the server.")
    @app_commands.describe(
        user="The member to ban",
        reason="Why they're being banned",
        delete_days="Days of their message history to delete (0-7, default 0)",
    )
    @app_commands.checks.has_permissions(ban_members=True)
    @app_commands.checks.bot_has_permissions(ban_members=True)
    @app_commands.guild_only()
    async def ban(
        self,
        interaction: discord.Interaction,
        user: discord.Member,
        reason: str | None = None,
        delete_days: app_commands.Range[int, 0, 7] = 0,
    ) -> None:
        if not can_moderate(interaction.user, user):
            await interaction.response.send_message(
                embed=error_embed("Not Allowed", "You can't ban someone with an equal or higher role than you."),
                ephemeral=True,
            )
            return

        await user.ban(reason=reason, delete_message_seconds=delete_days * 86400)
        await interaction.response.send_message(
            embed=success_embed("Member Banned", f"{user.mention} was banned.\n**Reason:** {reason or 'No reason provided'}")
        )
        await log_action(
            interaction.guild, "Ban", interaction.user, target=user, reason=reason,
            extra={"Messages Deleted": f"Last {delete_days} day(s)"} if delete_days else None,
        )

    @app_commands.command(name="unban", description="Unban a user by their ID.")
    @app_commands.describe(user_id="The Discord user ID to unban")
    @app_commands.checks.has_permissions(ban_members=True)
    @app_commands.checks.bot_has_permissions(ban_members=True)
    @app_commands.guild_only()
    async def unban(self, interaction: discord.Interaction, user_id: str) -> None:
        try:
            uid = int(user_id)
        except ValueError:
            await interaction.response.send_message(
                embed=error_embed("Invalid ID", "That doesn't look like a valid user ID."), ephemeral=True
            )
            return

        try:
            unbanned_user = await moderation_actions.unban_user(interaction.guild, uid, interaction.user)
        except discord.NotFound:
            await interaction.response.send_message(
                embed=error_embed("Not Banned", "That user isn't currently banned."), ephemeral=True
            )
            return

        await interaction.response.send_message(
            embed=success_embed("Member Unbanned", f"{unbanned_user} (`{uid}`) was unbanned.")
        )

    @app_commands.command(name="clear", description="Bulk delete messages in this channel.")
    @app_commands.describe(amount="Number of messages to delete (1-100)")
    @app_commands.checks.has_permissions(manage_messages=True)
    @app_commands.checks.bot_has_permissions(manage_messages=True)
    @app_commands.guild_only()
    async def clear(self, interaction: discord.Interaction, amount: app_commands.Range[int, 1, 100]) -> None:
        await interaction.response.defer(ephemeral=True)
        deleted = await interaction.channel.purge(limit=amount)
        await interaction.followup.send(
            embed=success_embed("Messages Cleared", f"Deleted {len(deleted)} message(s) in {interaction.channel.mention}."),
            ephemeral=True,
        )
        await log_action(
            interaction.guild, "Clear Messages", interaction.user,
            reason=f"Deleted {len(deleted)} message(s) in {interaction.channel.mention}",
        )

    @app_commands.command(name="slowmode", description="Set slowmode delay for the current channel.")
    @app_commands.describe(seconds="Delay between messages in seconds (0 to disable, max 21600)")
    @app_commands.checks.has_permissions(manage_channels=True)
    @app_commands.checks.bot_has_permissions(manage_channels=True)
    @app_commands.guild_only()
    async def slowmode(self, interaction: discord.Interaction, seconds: app_commands.Range[int, 0, 21600]) -> None:
        await interaction.channel.edit(slowmode_delay=seconds, reason=f"/slowmode by {interaction.user}")
        description = (
            f"Slowmode disabled in {interaction.channel.mention}."
            if seconds == 0
            else f"Slowmode set to {seconds}s in {interaction.channel.mention}."
        )
        await interaction.response.send_message(embed=success_embed("Slowmode Updated", description))
        await log_action(interaction.guild, "Slowmode", interaction.user, reason=description)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(AdminCog(bot))
