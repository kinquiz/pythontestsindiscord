"""Member moderation: /mute, /unmute (Discord timeouts), /warn, /warnings (stored in SQLite)."""
import discord
from discord import app_commands
from discord.ext import commands

import database
from utils.checks import can_moderate
from utils.embeds import error_embed, success_embed
from utils.modlog import log_action
from utils.time import parse_duration


class ModerationCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="mute", description="Timeout a member so they can't send messages or speak.")
    @app_commands.describe(user="The member to mute", duration="e.g. 10m, 1h, 1d (default 10m)", reason="Why they're being muted")
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.checks.bot_has_permissions(moderate_members=True)
    @app_commands.guild_only()
    async def mute(
        self,
        interaction: discord.Interaction,
        user: discord.Member,
        duration: str = "10m",
        reason: str | None = None,
    ) -> None:
        if not can_moderate(interaction.user, user):
            await interaction.response.send_message(
                embed=error_embed("Not Allowed", "You can't mute someone with an equal or higher role than you."),
                ephemeral=True,
            )
            return

        delta = parse_duration(duration)
        if delta is None:
            await interaction.response.send_message(
                embed=error_embed("Invalid Duration", "Use a value like `10m`, `1h`, or `1d`."), ephemeral=True
            )
            return
        if delta.days > 28:
            await interaction.response.send_message(
                embed=error_embed("Duration Too Long", "Discord timeouts can't exceed 28 days."), ephemeral=True
            )
            return

        await user.timeout(delta, reason=reason)
        """timed_out_until is refreshed from Discord's response."""
        until = discord.utils.format_dt(user.timed_out_until, style="R")
        await interaction.response.send_message(
            embed=success_embed("Member Muted", f"{user.mention} is muted until {until}.\n**Reason:** {reason or 'No reason provided'}")
        )
        await log_action(interaction.guild, "Mute", interaction.user, target=user, reason=reason, extra={"Duration": duration})

    @app_commands.command(name="unmute", description="Remove an active timeout from a member.")
    @app_commands.describe(user="The member to unmute")
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.checks.bot_has_permissions(moderate_members=True)
    @app_commands.guild_only()
    async def unmute(self, interaction: discord.Interaction, user: discord.Member) -> None:
        if user.timed_out_until is None:
            await interaction.response.send_message(
                embed=error_embed("Not Muted", f"{user.mention} isn't currently muted."), ephemeral=True
            )
            return

        await user.timeout(None, reason=f"Unmuted by {interaction.user}")
        await interaction.response.send_message(embed=success_embed("Member Unmuted", f"{user.mention} can speak again."))
        await log_action(interaction.guild, "Unmute", interaction.user, target=user)

    @app_commands.command(name="warn", description="Issue a logged warning to a member.")
    @app_commands.describe(user="The member to warn", reason="Why they're being warned")
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.guild_only()
    async def warn(self, interaction: discord.Interaction, user: discord.Member, reason: str | None = None) -> None:
        if not can_moderate(interaction.user, user):
            await interaction.response.send_message(
                embed=error_embed("Not Allowed", "You can't warn someone with an equal or higher role than you."),
                ephemeral=True,
            )
            return

        warning_id = await database.add_warning(interaction.guild.id, user.id, interaction.user.id, reason or "No reason provided")

        await interaction.response.send_message(
            embed=success_embed("Member Warned", f"{user.mention} was warned (#{warning_id}).\n**Reason:** {reason or 'No reason provided'}")
        )
        """persist=False: the warnings table already records this."""
        await log_action(
            interaction.guild, "Warn", interaction.user, target=user, reason=reason,
            extra={"Warning ID": str(warning_id)}, persist=False,
        )

        try:
            await user.send(embed=error_embed(f"You were warned in {interaction.guild.name}", reason or "No reason provided"))
        except discord.Forbidden:
            """User has DMs closed; the warning is still recorded."""
            pass

    @app_commands.command(name="warnings", description="View a member's warning history.")
    @app_commands.describe(user="The member whose warnings to view")
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.guild_only()
    async def warnings(self, interaction: discord.Interaction, user: discord.Member) -> None:
        records = await database.get_warnings(interaction.guild.id, user.id)
        if not records:
            await interaction.response.send_message(
                embed=success_embed("No Warnings", f"{user.mention} has no warnings on record."), ephemeral=True
            )
            return

        description = "\n".join(
            f"**#{record['id']}** — {record['reason']} "
            f"(<t:{record['timestamp']}:R>, by <@{record['moderator_id']}>)"
            for record in records[:10]
        )
        embed = success_embed(f"Warnings for {user}", description)
        embed.title = f"⚠️ Warnings for {user}"
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ModerationCog(bot))
