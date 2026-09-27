"""Factories for the Discord objects the tests need (plain mocks, no network)."""
from unittest.mock import AsyncMock, MagicMock

import discord


def make_http_response(status: int = 403, reason: str = "Forbidden") -> MagicMock:
    """Minimal aiohttp-like response accepted by discord.HTTPException subclasses."""
    return MagicMock(status=status, reason=reason)


def make_guild(guild_id: int = 100, owner_id: int = 1, text_channels=None) -> MagicMock:
    guild = MagicMock(spec=discord.Guild)
    guild.id = guild_id
    guild.owner_id = owner_id
    guild.name = "Test Guild"
    guild.text_channels = text_channels or []
    return guild


def make_member(member_id: int = 2, guild=None, top_role: int = 1, administrator: bool = False, roles=()) -> MagicMock:
    member = MagicMock(spec=discord.Member)
    member.id = member_id
    member.guild = guild or make_guild()
    member.top_role = top_role
    member.roles = list(roles)
    member.guild_permissions = MagicMock(administrator=administrator)
    member.mention = f"<@{member_id}>"
    member.timed_out_until = None
    member.kick = AsyncMock()
    member.ban = AsyncMock()
    member.timeout = AsyncMock()
    member.send = AsyncMock()
    member.__str__ = lambda self: f"member{member_id}"
    return member


def make_interaction(user=None, guild=None) -> MagicMock:
    guild = guild or make_guild()
    interaction = MagicMock()
    interaction.guild = guild
    interaction.user = user or make_member(1, guild=guild, top_role=10)
    interaction.response.send_message = AsyncMock()
    interaction.response.defer = AsyncMock()
    interaction.response.is_done = MagicMock(return_value=False)
    interaction.followup.send = AsyncMock()
    interaction.channel.id = 500
    interaction.channel.mention = "<#500>"
    interaction.channel.edit = AsyncMock()
    interaction.channel.purge = AsyncMock(return_value=[])
    return interaction


def sent_embed(send_mock) -> discord.Embed:
    """The embed passed to the last call of a send-like AsyncMock."""
    return send_mock.await_args.kwargs["embed"]
