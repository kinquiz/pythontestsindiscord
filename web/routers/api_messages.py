"""Message Logs API: search logged messages, view one with edit history, repost it to its channel."""
from datetime import datetime, timezone

import discord
from fastapi import APIRouter, Depends, HTTPException

import database
from utils.message_embeds import build_message_embed, build_message_files
from utils.modlog import log_action
from web.deps import DashboardActor, get_bot, require_login_api

router = APIRouter()


def _to_ts(date_str: str | None, *, end_of_day: bool = False) -> int | None:
    """ISO date/datetime (treated as UTC) -> unix timestamp; None if empty or invalid."""
    if not date_str:
        return None
    try:
        parsed = datetime.fromisoformat(date_str)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        else:
            parsed = parsed.astimezone(timezone.utc)
        # A date-only upper bound includes the entire UTC calendar day.
        if end_of_day and len(date_str) == 10:
            parsed = parsed.replace(hour=23, minute=59, second=59)
        return int(parsed.timestamp())
    except ValueError:
        return None


@router.get("/messages")
async def list_messages(
    guild_id: int | None = None,
    channel_id: int | None = None,
    author_id: int | None = None,
    q: str | None = None,
    deleted_only: bool = False,
    start_date: str | None = None,
    end_date: str | None = None,
    page: int = 1,
    page_size: int = 25,
    user: str = Depends(require_login_api),
):
    page = max(page, 1)
    page_size = max(1, min(page_size, 100))
    filters = dict(
        guild_id=guild_id,
        channel_id=channel_id,
        author_id=author_id,
        query_text=q,
        deleted_only=deleted_only,
        start_ts=_to_ts(start_date),
        end_ts=_to_ts(end_date, end_of_day=True),
    )

    total = await database.count_messages_filtered(**filters)
    items = await database.search_messages(**filters, limit=page_size, offset=(page - 1) * page_size)

    return {"total": total, "page": page, "page_size": page_size, "items": items}


@router.get("/messages/{message_id}")
async def get_message_detail(message_id: int, user: str = Depends(require_login_api)):
    record = await database.get_message(message_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Message not found")
    record["edit_history"] = await database.get_edit_history(message_id)
    return record


@router.post("/messages/{message_id}/restore")
async def restore_message(message_id: int, user: str = Depends(require_login_api), bot=Depends(get_bot)):
    """Reposts a logged message into its original channel and records it in the mod log."""
    record = await database.get_message(message_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Message not found")

    channel = bot.get_channel(record["channel_id"])
    if channel is None:
        raise HTTPException(status_code=404, detail="Bot can no longer see the original channel")

    embed = build_message_embed(record, "♻️ Message Restored (via Dashboard)")
    files = build_message_files(record)
    try:
        await channel.send(embed=embed, files=files)
    except discord.Forbidden:
        raise HTTPException(status_code=403, detail="Bot lacks permission to send messages in that channel")
    except (discord.HTTPException, OSError) as e:
        raise HTTPException(status_code=502, detail=f"Discord rejected the restore: {e}")

    guild = getattr(channel, "guild", None)
    if guild is not None:
        await log_action(
            guild, "Restore Message", DashboardActor(user), target_id=record["author_id"],
            reason=f"Message {message_id} restored to #{getattr(channel, 'name', record['channel_id'])}",
        )

    return {"restored": True, "channel_id": str(record["channel_id"])}
