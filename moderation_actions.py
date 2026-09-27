"""
Moderation actions shared by slash commands and the web dashboard.
Each one does the Discord call (if any), the DB write and the #logs entry.
"""
import discord

import database
from utils.attachments import delete_attachment_files
from utils.modlog import log_action


async def unban_user(guild: discord.Guild, user_id: int, moderator: discord.abc.User) -> discord.User:
    """Unbans a user and returns them; raises discord.NotFound if they aren't banned."""
    ban_entry = await guild.fetch_ban(discord.Object(id=user_id))
    await guild.unban(ban_entry.user, reason=f"Unbanned by {moderator}")
    await log_action(guild, "Unban", moderator, target=ban_entry.user)
    return ban_entry.user


async def revoke_warning(guild: discord.Guild, warning_id: int, moderator: discord.abc.User) -> bool:
    """Deletes a warning and logs it; returns False if the warning didn't exist."""
    deleted = await database.delete_warning(warning_id)
    if deleted:
        await log_action(guild, "Warning Revoked", moderator, reason=f"Warning #{warning_id} revoked")
    return deleted


async def purge_user_logs(guild: discord.Guild, user: discord.abc.User, moderator: discord.abc.User) -> int:
    """Erases a user's logged messages and attachment files; returns the number of messages removed."""
    purged = await database.purge_user_messages(guild.id, user.id)
    for record in purged:
        await delete_attachment_files(record["attachments"])
    await log_action(
        guild, "Purge User Logs", moderator, target=user,
        reason=f"{len(purged)} logged message(s) erased on request",
    )
    return len(purged)
