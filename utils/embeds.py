"""Builders for consistently styled success/error/info embeds."""
from datetime import datetime, timezone

import discord

import config


def success_embed(title: str, description: str | None = None) -> discord.Embed:
    return discord.Embed(
        title=f"✅ {title}",
        description=description,
        color=config.SUCCESS_COLOR,
        timestamp=datetime.now(timezone.utc),
    )


def error_embed(title: str, description: str | None = None) -> discord.Embed:
    return discord.Embed(
        title=f"❌ {title}",
        description=description,
        color=config.ERROR_COLOR,
        timestamp=datetime.now(timezone.utc),
    )


def info_embed(title: str, description: str | None = None) -> discord.Embed:
    return discord.Embed(
        title=title,
        description=description,
        color=config.EMBED_COLOR,
        timestamp=datetime.now(timezone.utc),
    )
