"""
Records moderation actions: a row in mod_actions plus an embed in the #logs channel.
Never raises — DB and Discord errors are only logged.
"""
import logging
from datetime import datetime, timezone

import discord

import config
import database

logger = logging.getLogger("bot.modlog")

"""Discord's embed field value limit."""
_MAX_FIELD_VALUE = 1024


def _truncate(value: str, limit: int = _MAX_FIELD_VALUE) -> str:
    """Cuts value to `limit` chars, ending with "..." if truncated."""
    if len(value) <= limit:
        return value
    return value[: limit - 3] + "..."


async def log_action(
    guild: discord.Guild | None,
    action: str,
    moderator: discord.abc.User,
    target: discord.abc.User | discord.Object | None = None,
    reason: str | None = None,
    extra: dict[str, str] | None = None,
    color: int = config.EMBED_COLOR,
    persist: bool = True,
    target_id: int | None = None,
) -> None:
    """Persists the action (unless persist=False) and posts it to #logs; no-op outside a guild.
    `target_id` overrides the id taken from `target`."""
    if guild is None:
        return

    now = datetime.now(timezone.utc)

    if persist:
        try:
            await database.log_mod_action(
                guild_id=guild.id,
                action=action,
                moderator_id=str(moderator.id),
                target_id=target_id if target_id is not None else getattr(target, "id", None),
                reason=reason,
                timestamp=int(now.timestamp()),
            )
        except Exception:
            """A DB failure must not break the calling command."""
            logger.exception("Failed to persist mod action %r to the database", action)

    log_channel = discord.utils.get(guild.text_channels, name=config.LOG_CHANNEL_NAME)
    if log_channel is None:
        return

    embed = discord.Embed(title=f"🛠️ {action}", color=color, timestamp=now)
    embed.add_field(name="Moderator", value=f"{moderator.mention} (`{moderator.id}`)", inline=True)

    if target is not None:
        target_mention = getattr(target, "mention", None) or f"<@{target.id}>"
        embed.add_field(name="Target", value=f"{target_mention} (`{target.id}`)", inline=True)

    embed.add_field(name="Reason", value=_truncate(reason or "No reason provided"), inline=False)

    if extra:
        for name, value in extra.items():
            embed.add_field(name=name, value=_truncate(str(value)), inline=True)

    try:
        await log_channel.send(embed=embed)
    except discord.HTTPException:
        """Includes Forbidden and rate limits."""
        logger.warning("Failed to post log embed for %r to #%s", action, config.LOG_CHANNEL_NAME)
