"""Servers API: guilds the bot is currently in."""
from fastapi import APIRouter, Depends

from web.deps import get_bot, require_login_api

router = APIRouter()


@router.get("/guilds")
async def list_guilds(user: str = Depends(require_login_api), bot=Depends(get_bot)):
    return {
        "items": [
            {
                "id": str(guild.id),
                "name": guild.name,
                "member_count": guild.member_count,
                "icon_url": guild.icon.url if guild.icon else None,
                "owner_id": str(guild.owner_id) if guild.owner_id else None,
            }
            for guild in bot.guilds
        ]
    }
