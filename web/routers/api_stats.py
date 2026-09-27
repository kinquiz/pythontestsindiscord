"""Overview API: summary stats and hourly command-usage history."""
import math

from fastapi import APIRouter, Depends

import database
from web import stats
from web.deps import get_bot, require_login_api

router = APIRouter()


@router.get("/stats")
async def get_stats(user: str = Depends(require_login_api), bot=Depends(get_bot)):
    guilds = bot.guilds
    member_count = sum(g.member_count or 0 for g in guilds)

    """bot.latency is NaN until the first heartbeat; NaN isn't valid JSON, so report None."""
    latency = bot.latency
    latency_ms = round(latency * 1000, 1) if latency is not None and not math.isnan(latency) else None

    return {
        "bot_user": str(bot.user) if bot.user else None,
        "uptime_seconds": int(stats.uptime_seconds()),
        "guild_count": len(guilds),
        "member_count": member_count,
        "latency_ms": latency_ms,
        "total_messages_logged": await database.count_messages(),
        "warnings_issued": await database.count_warnings(),
        "commands_run_today": stats.commands_run_today(),
    }


@router.get("/stats/history")
async def get_stats_history(hours: int = 24, user: str = Depends(require_login_api)):
    """Clamped to 1..168 hours (one week)."""
    hours = max(1, min(hours, 168))
    return {"hours": hours, "buckets": stats.hourly_history(hours)}
