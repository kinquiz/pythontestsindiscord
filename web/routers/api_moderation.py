"""
Moderation API: browse warnings and the mod_actions audit log, revoke a warning, unban a user.
Revoke/unban go through moderation_actions.py (unban is shared with /unban).
"""
import discord
from fastapi import APIRouter, Body, Depends, HTTPException

import database
import moderation_actions
from web.deps import DashboardActor, get_bot, require_login_api

router = APIRouter()

MOD_ACTION_TYPES = {"kick", "ban", "unban", "mute", "unmute"}


@router.get("/warnings")
async def list_warnings(
    guild_id: int | None = None,
    user_id: int | None = None,
    moderator_id: int | None = None,
    page: int = 1,
    page_size: int = 25,
    user: str = Depends(require_login_api),
):
    page = max(page, 1)
    page_size = max(1, min(page_size, 100))
    filters = dict(guild_id=guild_id, user_id=user_id, moderator_id=moderator_id)

    total = await database.count_warnings(**filters)
    items = await database.search_warnings(**filters, limit=page_size, offset=(page - 1) * page_size)
    return {"total": total, "page": page, "page_size": page_size, "items": items}


@router.delete("/warnings/{warning_id}")
async def revoke_warning(warning_id: int, user: str = Depends(require_login_api), bot=Depends(get_bot)):
    record = await database.get_warning(warning_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Warning not found")

    guild = bot.get_guild(record["guild_id"])
    if guild is None:
        """Guild unavailable: delete anyway, without a #logs entry."""
        deleted = await database.delete_warning(warning_id)
    else:
        deleted = await moderation_actions.revoke_warning(guild, warning_id, DashboardActor(user))

    if not deleted:
        raise HTTPException(status_code=404, detail="Warning not found")
    return {"revoked": True}


@router.get("/mod-actions")
async def list_mod_actions(
    guild_id: int | None = None,
    action: str | None = None,
    target_id: int | None = None,
    moderator_id: str | None = None,
    page: int = 1,
    page_size: int = 25,
    user: str = Depends(require_login_api),
):
    page = max(page, 1)
    page_size = max(1, min(page_size, 100))
    filters = dict(guild_id=guild_id, action=action, target_id=target_id, moderator_id=moderator_id)

    total = await database.count_mod_actions(**filters)
    items = await database.search_mod_actions(**filters, limit=page_size, offset=(page - 1) * page_size)
    return {"total": total, "page": page, "page_size": page_size, "items": items, "action_types": sorted(MOD_ACTION_TYPES)}


@router.post("/mod-actions/unban")
async def unban_user(
    guild_id: int = Body(...), target_user_id: int = Body(...),
    user: str = Depends(require_login_api), bot=Depends(get_bot),
):
    guild = bot.get_guild(guild_id)
    if guild is None:
        raise HTTPException(status_code=404, detail="Bot is not in that server")

    try:
        unbanned = await moderation_actions.unban_user(guild, target_user_id, DashboardActor(user))
    except discord.NotFound:
        raise HTTPException(status_code=404, detail="That user isn't currently banned")
    except discord.Forbidden:
        raise HTTPException(status_code=403, detail="Bot lacks permission to unban in that server")
    except discord.HTTPException as e:
        raise HTTPException(status_code=502, detail=f"Discord rejected the unban: {e}")

    return {"unbanned": True, "user": str(unbanned)}
