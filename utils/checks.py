"""Command guards: role hierarchy check and the admin-role gate."""
import discord
from discord import app_commands

import config


def can_moderate(actor: discord.Member, target: discord.Member) -> bool:
    """True if actor may moderate target: never the owner; the owner can act on anyone; otherwise top role must be higher."""
    if target.id == actor.guild.owner_id:
        return False
    if actor.id == actor.guild.owner_id:
        return True
    return actor.top_role > target.top_role


"""
--- Admin-role gate for Discord commands (independent of the dashboard IP allowlist) ---

Commands enforced by bot.StatsTrackingTree; read-only /warnings is intentionally excluded.
"""
ADMIN_ONLY_COMMANDS = frozenset(
    {
        "kick", "ban", "unban", "mute", "unmute", "warn", "clear", "slowmode",
        "restore-message", "snipe", "purge-user-logs",
    }
)


class AdminRoleRequired(app_commands.CheckFailure):
    """Raised when a user without the admin role invokes a command from ADMIN_ONLY_COMMANDS."""

    def __init__(self, command_name: str):
        self.command_name = command_name
        super().__init__(f"The admin role is required to use /{command_name}.")


def is_admin(interaction: discord.Interaction) -> bool:
    """True for the guild owner, members with Administrator permission, or holders of config.ADMIN_ROLE_ID."""
    guild = interaction.guild
    member = interaction.user
    if guild is None or not isinstance(member, discord.Member):
        return False

    if member.id == guild.owner_id:
        return True
    if member.guild_permissions.administrator:
        return True
    if config.ADMIN_ROLE_ID is not None and any(role.id == config.ADMIN_ROLE_ID for role in member.roles):
        return True
    return False
