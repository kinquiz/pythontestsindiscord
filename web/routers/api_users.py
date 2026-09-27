"""
Users API: authors found in the message log, their warnings, and erasing
a user's logs (same as /purge-user-logs).
"""
import discord
from fastapi import APIRouter, Body, Depends, HTTPException

import database
import moderation_actions
from web.deps import DashboardActor, get_bot, require_login_api

router = APIRouter()


def _resolve_name(bot, user_id: int) -> str | None:
    """Username from the bot's cache, or None if unknown."""
    cached = bot.get_user(user_id)
    return str(cached) if cached else None


@router.get("/users")
async def list_users(
    guild_id: int, search: str | None = None, page: int = 1, page_size: int = 25,
    user: str = Depends(require_login_api), bot=Depends(get_bot),
):
    page = max(page, 1)
    page_size = max(1, min(page_size, 100))

    total = await database.count_logged_users(guild_id, search)
    rows = await database.list_logged_users(guild_id, search, limit=page_size, offset=(page - 1) * page_size)
    for row in rows:
        row["display_name"] = _resolve_name(bot, row["author_id"])

    return {"total": total, "page": page, "page_size": page_size, "items": rows}


@router.get("/users/{user_id}/warnings")
async def get_user_warnings(user_id: int, guild_id: int, user: str = Depends(require_login_api)):
    return {"items": await database.get_warnings(guild_id, user_id)}


@router.post("/users/{user_id}/purge")
async def purge_user(
    user_id: int, guild_id: int = Body(..., embed=True),
    user: str = Depends(require_login_api), bot=Depends(get_bot),
):
    guild = bot.get_guild(guild_id)
    if guild is None:
        raise HTTPException(status_code=404, detail="Bot is not in that server")

    target = bot.get_user(user_id) or discord.Object(id=user_id)
    purged_count = await moderation_actions.purge_user_logs(guild, target, DashboardActor(user))
    return {"purged_count": purged_count}
