"""
Async SQLite storage (aiosqlite) shared by the Cogs and the web dashboard.

Tables:
  - warnings:      moderation warnings
  - messages:      rolling log of tracked messages
  - message_edits: previous content of edited messages
  - mod_actions:   append-only audit log written by utils/modlog.log_action
  - bot_state:     small key/value store (e.g. the last announced Twitch stream)
"""
import asyncio
import json
import time

import aiosqlite

from config import DB_PATH

"""Set once init_db() has created all tables; startup background tasks should await it."""
ready = asyncio.Event()

"""SQLite's default limit on bound parameters per statement."""
_SQLITE_MAX_VARIABLES = 999


def _chunked(items: list, size: int = _SQLITE_MAX_VARIABLES):
    """Yields consecutive slices of at most `size` items (for batched IN (...) queries)."""
    for i in range(0, len(items), size):
        yield items[i : i + size]


async def init_db() -> None:
    """Creates tables and indexes if missing, then sets `ready`."""
    async with aiosqlite.connect(DB_PATH) as db:
        """WAL lets dashboard reads run concurrently with the bot's writes."""
        await db.execute("PRAGMA journal_mode=WAL")
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS warnings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                moderator_id INTEGER NOT NULL,
                reason TEXT,
                timestamp INTEGER NOT NULL
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                message_id INTEGER PRIMARY KEY,
                guild_id INTEGER NOT NULL,
                channel_id INTEGER NOT NULL,
                author_id INTEGER NOT NULL,
                content TEXT,
                attachments TEXT,
                created_at INTEGER NOT NULL,
                edited_at INTEGER,
                deleted_at INTEGER
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS message_edits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                message_id INTEGER NOT NULL,
                old_content TEXT,
                edited_at INTEGER NOT NULL
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS mod_actions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                action TEXT NOT NULL,
                moderator_id TEXT NOT NULL,
                target_id INTEGER,
                reason TEXT,
                timestamp INTEGER NOT NULL
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS bot_state (
                key TEXT PRIMARY KEY,
                value TEXT
            )
            """
        )
        """Indexes for retention purge, /snipe, per-user lookups and dashboard filters."""
        await db.execute("CREATE INDEX IF NOT EXISTS idx_messages_channel_id ON messages(channel_id)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_messages_created_at ON messages(created_at)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_messages_author_id ON messages(author_id)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_message_edits_message_id ON message_edits(message_id)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_mod_actions_guild_id ON mod_actions(guild_id)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_mod_actions_timestamp ON mod_actions(timestamp)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_mod_actions_target_id ON mod_actions(target_id)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_mod_actions_moderator_id ON mod_actions(moderator_id)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_warnings_guild_id ON warnings(guild_id)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_warnings_user_id ON warnings(user_id)")
        await db.commit()
    ready.set()


def _build_where(conditions: list[str], params: list) -> str:
    """Joins conditions into a WHERE clause (empty string if there are none)."""
    return f"WHERE {' AND '.join(conditions)}" if conditions else ""


"""--- Warnings ---"""

async def add_warning(guild_id: int, user_id: int, moderator_id: int, reason: str) -> int:
    """Stores a warning and returns its id."""
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "INSERT INTO warnings (guild_id, user_id, moderator_id, reason, timestamp) "
            "VALUES (?, ?, ?, ?, ?)",
            (guild_id, user_id, moderator_id, reason, int(time.time())),
        )
        await db.commit()
        return cursor.lastrowid


async def get_warnings(guild_id: int, user_id: int) -> list[dict]:
    """A user's warnings in a guild, newest first."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM warnings WHERE guild_id = ? AND user_id = ? ORDER BY timestamp DESC",
            (guild_id, user_id),
        ) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]


async def clear_warnings(guild_id: int, user_id: int) -> int:
    """Deletes all of a user's warnings in a guild; returns how many were removed."""
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "DELETE FROM warnings WHERE guild_id = ? AND user_id = ?",
            (guild_id, user_id),
        )
        await db.commit()
        return cursor.rowcount


async def delete_warning(warning_id: int) -> bool:
    """Deletes one warning by id; returns False if it didn't exist."""
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("DELETE FROM warnings WHERE id = ?", (warning_id,))
        await db.commit()
        return cursor.rowcount > 0


async def get_warning(warning_id: int) -> dict | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM warnings WHERE id = ?", (warning_id,)) as cursor:
            row = await cursor.fetchone()
            return dict(row) if row else None


async def search_warnings(
    guild_id: int | None = None,
    user_id: int | None = None,
    moderator_id: int | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    """Paginated warnings matching the given filters, newest first."""
    conditions, params = [], []
    if guild_id is not None:
        conditions.append("guild_id = ?"); params.append(guild_id)
    if user_id is not None:
        conditions.append("user_id = ?"); params.append(user_id)
    if moderator_id is not None:
        conditions.append("moderator_id = ?"); params.append(moderator_id)

    query = f"SELECT * FROM warnings {_build_where(conditions, params)} ORDER BY timestamp DESC LIMIT ? OFFSET ?"
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(query, (*params, limit, offset)) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]


async def count_warnings(
    guild_id: int | None = None, user_id: int | None = None, moderator_id: int | None = None
) -> int:
    conditions, params = [], []
    if guild_id is not None:
        conditions.append("guild_id = ?"); params.append(guild_id)
    if user_id is not None:
        conditions.append("user_id = ?"); params.append(user_id)
    if moderator_id is not None:
        conditions.append("moderator_id = ?"); params.append(moderator_id)

    query = f"SELECT COUNT(*) FROM warnings {_build_where(conditions, params)}"
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(query, params) as cursor:
            row = await cursor.fetchone()
            return row[0]


"""--- Message logging ---"""

def _row_to_message(row: aiosqlite.Row) -> dict:
    """Row -> dict with the attachments JSON decoded into a list."""
    message = dict(row)
    message["attachments"] = json.loads(message["attachments"]) if message["attachments"] else []
    return message


async def log_message(
    message_id: int,
    guild_id: int,
    channel_id: int,
    author_id: int,
    content: str,
    attachments: list[dict],
    created_at: int,
) -> None:
    """Stores a new message; a repeated message_id is ignored so edit/delete marks aren't overwritten."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO messages "
            "(message_id, guild_id, channel_id, author_id, content, attachments, created_at, edited_at, deleted_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL)",
            (message_id, guild_id, channel_id, author_id, content, json.dumps(attachments), created_at),
        )
        await db.commit()


async def get_message(message_id: int) -> dict | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM messages WHERE message_id = ?", (message_id,)) as cursor:
            row = await cursor.fetchone()
            return _row_to_message(row) if row else None


async def record_edit(message_id: int, old_content: str, new_content: str, edited_at: int) -> bool:
    """Updates the message content and saves the old one to message_edits.
    Returns False if the message was never logged."""
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "UPDATE messages SET content = ?, edited_at = ? WHERE message_id = ?",
            (new_content, edited_at, message_id),
        )
        if cursor.rowcount == 0:
            return False

        await db.execute(
            "INSERT INTO message_edits (message_id, old_content, edited_at) VALUES (?, ?, ?)",
            (message_id, old_content, edited_at),
        )
        await db.commit()
        return True


async def get_edit_history(message_id: int) -> list[dict]:
    """Previous versions of a message, oldest first."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM message_edits WHERE message_id = ? ORDER BY edited_at ASC", (message_id,)
        ) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]


async def mark_deleted(message_id: int, deleted_at: int) -> bool:
    """Soft-deletes a logged message; returns False if it isn't in the log."""
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "UPDATE messages SET deleted_at = ? WHERE message_id = ?", (deleted_at, message_id)
        )
        await db.commit()
        return cursor.rowcount > 0


async def mark_deleted_bulk(message_ids: list[int], deleted_at: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.executemany(
            "UPDATE messages SET deleted_at = ? WHERE message_id = ?",
            [(deleted_at, message_id) for message_id in message_ids],
        )
        await db.commit()


async def get_last_deleted_message(channel_id: int) -> dict | None:
    """Most recently deleted logged message in a channel (for /snipe)."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM messages WHERE channel_id = ? AND deleted_at IS NOT NULL "
            "ORDER BY deleted_at DESC LIMIT 1",
            (channel_id,),
        ) as cursor:
            row = await cursor.fetchone()
            return _row_to_message(row) if row else None


async def purge_older_than(cutoff_timestamp: int) -> list[dict]:
    """Deletes messages (and their edit history) created before the cutoff.
    Returns their attachment records so the caller can delete the files."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT message_id, attachments FROM messages WHERE created_at < ?", (cutoff_timestamp,)
        ) as cursor:
            rows = await cursor.fetchall()

        if not rows:
            return []

        message_ids = [row["message_id"] for row in rows]
        for chunk in _chunked(message_ids):
            placeholders = ",".join("?" * len(chunk))
            await db.execute(f"DELETE FROM message_edits WHERE message_id IN ({placeholders})", chunk)
            await db.execute(f"DELETE FROM messages WHERE message_id IN ({placeholders})", chunk)
        await db.commit()

        return [
            {"message_id": row["message_id"], "attachments": json.loads(row["attachments"] or "[]")}
            for row in rows
        ]


async def purge_user_messages(guild_id: int, user_id: int) -> list[dict]:
    """Deletes all logged messages (and edit history) of a user in a guild.
    Returns their attachment records so the caller can delete the files."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT message_id, attachments FROM messages WHERE guild_id = ? AND author_id = ?",
            (guild_id, user_id),
        ) as cursor:
            rows = await cursor.fetchall()

        if not rows:
            return []

        message_ids = [row["message_id"] for row in rows]
        for chunk in _chunked(message_ids):
            placeholders = ",".join("?" * len(chunk))
            await db.execute(f"DELETE FROM message_edits WHERE message_id IN ({placeholders})", chunk)
            await db.execute(f"DELETE FROM messages WHERE message_id IN ({placeholders})", chunk)
        await db.commit()

        return [
            {"message_id": row["message_id"], "attachments": json.loads(row["attachments"] or "[]")}
            for row in rows
        ]


async def count_messages(guild_id: int | None = None) -> int:
    if guild_id is None:
        query, params = "SELECT COUNT(*) FROM messages", ()
    else:
        query, params = "SELECT COUNT(*) FROM messages WHERE guild_id = ?", (guild_id,)
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(query, params) as cursor:
            row = await cursor.fetchone()
            return row[0]


async def search_messages(
    guild_id: int | None = None,
    channel_id: int | None = None,
    author_id: int | None = None,
    query_text: str | None = None,
    deleted_only: bool = False,
    start_ts: int | None = None,
    end_ts: int | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    """Paginated logged messages matching the filters, newest first; query_text is a substring match."""
    conditions, params = [], []
    if guild_id is not None:
        conditions.append("guild_id = ?"); params.append(guild_id)
    if channel_id is not None:
        conditions.append("channel_id = ?"); params.append(channel_id)
    if author_id is not None:
        conditions.append("author_id = ?"); params.append(author_id)
    if query_text:
        conditions.append("content LIKE ?"); params.append(f"%{query_text}%")
    if deleted_only:
        conditions.append("deleted_at IS NOT NULL")
    if start_ts is not None:
        conditions.append("created_at >= ?"); params.append(start_ts)
    if end_ts is not None:
        conditions.append("created_at <= ?"); params.append(end_ts)

    query = (
        f"SELECT * FROM messages {_build_where(conditions, params)} "
        "ORDER BY created_at DESC LIMIT ? OFFSET ?"
    )
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(query, (*params, limit, offset)) as cursor:
            rows = await cursor.fetchall()
            return [_row_to_message(row) for row in rows]


async def count_messages_filtered(
    guild_id: int | None = None,
    channel_id: int | None = None,
    author_id: int | None = None,
    query_text: str | None = None,
    deleted_only: bool = False,
    start_ts: int | None = None,
    end_ts: int | None = None,
) -> int:
    """Total count for the same filters as search_messages."""
    conditions, params = [], []
    if guild_id is not None:
        conditions.append("guild_id = ?"); params.append(guild_id)
    if channel_id is not None:
        conditions.append("channel_id = ?"); params.append(channel_id)
    if author_id is not None:
        conditions.append("author_id = ?"); params.append(author_id)
    if query_text:
        conditions.append("content LIKE ?"); params.append(f"%{query_text}%")
    if deleted_only:
        conditions.append("deleted_at IS NOT NULL")
    if start_ts is not None:
        conditions.append("created_at >= ?"); params.append(start_ts)
    if end_ts is not None:
        conditions.append("created_at <= ?"); params.append(end_ts)

    query = f"SELECT COUNT(*) FROM messages {_build_where(conditions, params)}"
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(query, params) as cursor:
            row = await cursor.fetchone()
            return row[0]


async def list_logged_users(guild_id: int, search: str | None = None, limit: int = 50, offset: int = 0) -> list[dict]:
    """Distinct message authors in a guild, most active first.
    A numeric `search` filters by author_id; non-numeric values are ignored (no usernames are stored)."""
    conditions, params = ["guild_id = ?"], [guild_id]
    if search and search.strip().isdigit():
        conditions.append("author_id = ?")
        params.append(int(search.strip()))

    query = (
        f"SELECT author_id, COUNT(*) AS message_count, MAX(created_at) AS last_seen "
        f"FROM messages {_build_where(conditions, params)} "
        "GROUP BY author_id ORDER BY message_count DESC LIMIT ? OFFSET ?"
    )
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(query, (*params, limit, offset)) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]


async def count_logged_users(guild_id: int, search: str | None = None) -> int:
    conditions, params = ["guild_id = ?"], [guild_id]
    if search and search.strip().isdigit():
        conditions.append("author_id = ?")
        params.append(int(search.strip()))

    query = f"SELECT COUNT(DISTINCT author_id) FROM messages {_build_where(conditions, params)}"
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(query, params) as cursor:
            row = await cursor.fetchone()
            return row[0]


"""--- Moderation action audit log ---"""

async def log_mod_action(
    guild_id: int, action: str, moderator_id: str, target_id: int | None, reason: str | None, timestamp: int
) -> int:
    """Appends an audit log entry and returns its id; moderator_id is text so the dashboard can log as "web-dashboard"."""
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "INSERT INTO mod_actions (guild_id, action, moderator_id, target_id, reason, timestamp) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (guild_id, action, moderator_id, target_id, reason, timestamp),
        )
        await db.commit()
        return cursor.lastrowid


async def search_mod_actions(
    guild_id: int | None = None,
    action: str | None = None,
    target_id: int | None = None,
    moderator_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    """Paginated audit log entries matching the filters, newest first."""
    conditions, params = [], []
    if guild_id is not None:
        conditions.append("guild_id = ?"); params.append(guild_id)
    if action is not None:
        conditions.append("action = ?"); params.append(action)
    if target_id is not None:
        conditions.append("target_id = ?"); params.append(target_id)
    if moderator_id is not None:
        conditions.append("moderator_id = ?"); params.append(str(moderator_id))

    query = (
        f"SELECT * FROM mod_actions {_build_where(conditions, params)} "
        "ORDER BY timestamp DESC LIMIT ? OFFSET ?"
    )
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(query, (*params, limit, offset)) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]


async def count_mod_actions(
    guild_id: int | None = None,
    action: str | None = None,
    target_id: int | None = None,
    moderator_id: str | None = None,
) -> int:
    conditions, params = [], []
    if guild_id is not None:
        conditions.append("guild_id = ?"); params.append(guild_id)
    if action is not None:
        conditions.append("action = ?"); params.append(action)
    if target_id is not None:
        conditions.append("target_id = ?"); params.append(target_id)
    if moderator_id is not None:
        conditions.append("moderator_id = ?"); params.append(str(moderator_id))

    query = f"SELECT COUNT(*) FROM mod_actions {_build_where(conditions, params)}"
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(query, params) as cursor:
            row = await cursor.fetchone()
            return row[0]


"""--- Bot state ---"""

async def get_state(key: str) -> str | None:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT value FROM bot_state WHERE key = ?", (key,)) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else None


async def set_state(key: str, value: str) -> None:
    """Inserts or overwrites a state value."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO bot_state (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        await db.commit()
