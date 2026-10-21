"""Embed for a Twitch live notification (used by cogs/twitch_notifications_cog.py)."""
import time

import discord

from utils.embeds import info_embed

TWITCH_URL = "https://www.twitch.tv"

"""Preview size filled into the {width}x{height} placeholders of a stream's thumbnail_url."""
PREVIEW_WIDTH = 1280
PREVIEW_HEIGHT = 720


def stream_url(login: str) -> str:
    return f"{TWITCH_URL}/{login}"


def build_stream_embed(stream: dict, user: dict | None) -> discord.Embed:
    """Embed with the stream title, category, preview, link and streamer avatar.
    `user` is the Helix user (for the avatar) and may be None."""
    url = stream_url(stream["user_login"])
    embed = info_embed(stream.get("title") or "Live on Twitch", f"**{stream['user_name']}** is live on Twitch!\n{url}")
    embed.url = url

    avatar = user.get("profile_image_url") if user else None
    embed.set_author(name=stream["user_name"], url=url, icon_url=avatar or None)
    if avatar:
        embed.set_thumbnail(url=avatar)

    embed.add_field(name="Category", value=stream.get("game_name") or "—", inline=True)

    preview = stream.get("thumbnail_url") or ""
    if preview:
        """Discord caches images by URL; the current time makes it fetch a fresh preview."""
        preview = preview.replace("{width}", str(PREVIEW_WIDTH)).replace("{height}", str(PREVIEW_HEIGHT))
        embed.set_image(url=f"{preview}?t={int(time.time())}")

    return embed
