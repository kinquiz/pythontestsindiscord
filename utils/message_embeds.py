"""Embed and file attachments for a logged message (used by /restore-message, /snipe and the dashboard)."""
from pathlib import Path

import discord

from utils.embeds import info_embed

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}


def is_image(filename: str) -> bool:
    return Path(filename).suffix.lower() in IMAGE_EXTENSIONS


def build_message_files(record: dict) -> list[discord.File]:
    """discord.File objects for attachments that still exist on disk."""
    files = []
    for attachment in record["attachments"]:
        path = attachment.get("path")
        if path and Path(path).exists():
            files.append(discord.File(path, filename=attachment["filename"]))
    return files


def build_message_embed(record: dict, title: str) -> discord.Embed:
    """Embed with the message text, metadata, first image preview and a list of unavailable attachments."""
    content = record["content"] or "*No text content*"
    if len(content) > 4096:
        content = content[:4093] + "..."
    embed = info_embed(title, content)
    embed.add_field(name="Author", value=f"<@{record['author_id']}> (`{record['author_id']}`)", inline=True)
    embed.add_field(name="Channel", value=f"<#{record['channel_id']}>", inline=True)
    embed.add_field(name="Originally Sent", value=f"<t:{record['created_at']}:F>", inline=True)
    if record.get("edited_at"):
        embed.add_field(name="Last Edited", value=f"<t:{record['edited_at']}:R>", inline=True)
    if record.get("deleted_at"):
        embed.add_field(name="Deleted", value=f"<t:{record['deleted_at']}:R>", inline=True)

    available = [a["filename"] for a in record["attachments"] if a.get("path")]
    missing = [a["filename"] for a in record["attachments"] if not a.get("path")]
    first_image = next((name for name in available if is_image(name)), None)
    if first_image:
        embed.set_image(url=f"attachment://{first_image}")
    if missing:
        embed.add_field(name="Unavailable Attachments", value="\n".join(missing), inline=False)

    return embed
