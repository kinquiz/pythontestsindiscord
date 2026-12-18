"""
Saves message attachments under config.ATTACHMENTS_DIR (CDN URLs expire) and deletes them on purge.
With download_attachments disabled only the CDN URL is kept.
"""
import asyncio
import os
from pathlib import Path

import discord

import config


def _safe_filename(filename: str) -> str:
    """Reduces a user-supplied filename to a safe basename (path traversal guard)."""
    name = os.path.basename(filename.replace("\\", "/")).strip()
    """Strip NUL bytes, which can truncate paths on some platforms."""
    name = name.replace("\x00", "")
    if not name or name in (".", ".."):
        name = "attachment"
    return name


async def _attachment_dir_for(channel_id: int, message_id: int) -> Path:
    """Creates (if needed) and returns the per-message directory <channel_id>/<message_id>."""
    path = config.ATTACHMENTS_DIR / str(channel_id) / str(message_id)
    await asyncio.to_thread(path.mkdir, parents=True, exist_ok=True)
    return path


async def save_attachments(message: discord.Message) -> list[dict]:
    """Returns one record per attachment: filename, url, content_type and local
    "path" (None if downloading is disabled or failed)."""
    if not message.attachments:
        return []

    target_dir = await _attachment_dir_for(message.channel.id, message.id) if config.DOWNLOAD_ATTACHMENTS else None

    records = []
    for index, attachment in enumerate(message.attachments):
        record = {
            "filename": attachment.filename,
            "url": attachment.url,
            "content_type": attachment.content_type,
            "path": None,
        }
        if target_dir is not None:
            # Multiple uploads may share a filename; keep each stored payload distinct.
            local_path = target_dir / f"{index}_{_safe_filename(attachment.filename)}"
            try:
                await attachment.save(local_path)
                record["path"] = str(local_path)
            except (discord.HTTPException, OSError):
                """Download failed; the record keeps the CDN url."""
                pass
        records.append(record)
    return records


def _delete_attachment_files_sync(attachments: list[dict]) -> None:
    """Deletes local files and their per-message directory once it's empty; errors are ignored."""
    for record in attachments:
        path = record.get("path")
        if not path:
            continue
        file_path = Path(path)
        try:
            file_path.unlink(missing_ok=True)
            file_path.parent.rmdir()
        except OSError:
            pass


async def delete_attachment_files(attachments: list[dict]) -> None:
    """Deletes the local files of purged messages in a worker thread (blocking I/O)."""
    await asyncio.to_thread(_delete_attachment_files_sync, attachments)
