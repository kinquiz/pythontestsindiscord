"""
Twitch live notifications: polls Helix and posts an embed when the streamer goes live.
The last announced stream ID and the last notification time are stored in the database,
so a restart doesn't announce the same stream again.
"""
import asyncio
import datetime
import logging
import time

import discord
from discord.ext import commands, tasks

import config
import database
import twitch_api
from utils.stream_embeds import build_stream_embed

logger = logging.getLogger("bot.twitch_notifications")

"""A failing send is logged on the first failure, then at most once per this many seconds."""
_FAILURE_LOG_INTERVAL_SECONDS = 3600
"""Pause before the single retry of a failed state save."""
_SAVE_RETRY_DELAY_SECONDS = 1


def _stream_key(login: str) -> str:
    return f"twitch_last_stream_id:{login}"


def _notified_key(login: str) -> str:
    return f"twitch_last_notified_at:{login}"


def stream_age_seconds(stream: dict) -> float | None:
    """Seconds since the stream's started_at; None if it's missing or invalid."""
    started_at = stream.get("started_at")
    if not isinstance(started_at, str):
        return None
    try:
        """Python 3.10's fromisoformat doesn't accept the "Z" suffix Twitch uses."""
        started = datetime.datetime.fromisoformat(started_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    if started.tzinfo is None:
        started = started.replace(tzinfo=datetime.timezone.utc)
    return time.time() - started.timestamp()


def disabled_reason() -> str | None:
    """Why notifications can't run, or None if everything they need is configured."""
    if not config.TWITCH_NOTIFICATIONS_ENABLED:
        return "twitch.notifications_enabled is false in config.json"
    if not twitch_api.is_configured():
        return "TWITCH_CLIENT_ID and/or TWITCH_CLIENT_SECRET are not set in .env"
    if not config.TWITCH_STREAMER_LOGIN:
        return "twitch.streamer_login is empty in config.json"
    if config.TWITCH_NOTIFICATION_CHANNEL_ID is None:
        return "twitch.notification_channel_id is not set in config.json"
    return None


class TwitchNotificationsCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        """Failed sends since the last successful notification, and when a failure was last logged."""
        self._send_failures = 0
        self._failure_logged_at = 0.0

    async def cog_load(self) -> None:
        reason = disabled_reason()
        if reason:
            logger.info("Twitch notifications are off: %s", reason)
            return
        self.check_stream.change_interval(seconds=config.TWITCH_POLL_INTERVAL_SECONDS)
        self.check_stream.start()

    async def cog_unload(self) -> None:
        self.check_stream.cancel()

    @tasks.loop(seconds=90)
    async def check_stream(self) -> None:
        """Announces the stream if it's live, its ID wasn't announced yet, it started recently and
        no notification went out in the last few minutes. Errors are logged, not raised,
        so the loop keeps polling."""
        login = config.TWITCH_STREAMER_LOGIN
        try:
            stream = await twitch_api.get_stream(login)
            if stream is None or stream.get("type") != "live":
                return
            if stream["id"] == await database.get_state(_stream_key(login)):
                return

            skip_reason = await self._skip_reason(stream, login)
            if skip_reason:
                """Marked as announced so it isn't posted later either."""
                await self._save_state(_stream_key(login), stream["id"])
                logger.info("Not announcing Twitch stream %s of %s: %s", stream["id"], login, skip_reason)
                return

            try:
                await self._announce(stream)
            except discord.HTTPException as e:
                self._log_send_failure(e)
                return
            self._log_send_recovery()

            """Saved only after a successful send, so a failed send is retried on the next poll."""
            await self._save_state(_stream_key(login), stream["id"])
            await self._save_state(_notified_key(login), str(int(time.time())))
            logger.info("Announced Twitch stream %s of %s", stream["id"], login)
        except twitch_api.TwitchAPIError as e:
            logger.warning("Twitch stream check failed: %s", e)
        except Exception:
            logger.exception("Twitch stream check failed; will retry on the next poll")

    @check_stream.before_loop
    async def before_check_stream(self) -> None:
        """Waits for the DB tables and the bot connection, then checks the settings once;
        stops polling (with one warning) if they can't work."""
        await database.ready.wait()
        await self.bot.wait_until_ready()
        try:
            problem = await self._startup_problem()
        except Exception:
            logger.exception("Twitch notification startup check failed; polling anyway")
            return
        if problem:
            logger.warning("Twitch notifications are off: %s", problem)
            self.check_stream.stop()

    async def _startup_problem(self) -> str | None:
        """A setting that can't work (unknown login, missing or non-text channel), or None.
        If Twitch or Discord is just unreachable, only a warning is logged and polling continues."""
        login = config.TWITCH_STREAMER_LOGIN
        try:
            if await twitch_api.get_user(login) is None:
                return f"Twitch user {login!r} doesn't exist; check twitch.streamer_login in config.json"
        except twitch_api.TwitchAPIError as e:
            logger.warning("Couldn't check Twitch user %r at startup (%s); polling anyway", login, e)

        channel_id = config.TWITCH_NOTIFICATION_CHANNEL_ID
        try:
            channel = self.bot.get_channel(channel_id) or await self.bot.fetch_channel(channel_id)
        except (discord.NotFound, discord.Forbidden):
            return f"channel {channel_id} doesn't exist or the bot can't see it; check twitch.notification_channel_id"
        except discord.HTTPException as e:
            logger.warning("Couldn't check notification channel %s at startup (%s); polling anyway", channel_id, e)
            return None

        """Announcement channels are TextChannels too (is_news())."""
        if not isinstance(channel, discord.TextChannel):
            return (
                f"channel {channel_id} is a {getattr(channel, 'type', type(channel).__name__)} channel; "
                "twitch.notification_channel_id must be a text or announcement channel"
            )
        return None

    async def _skip_reason(self, stream: dict, login: str) -> str | None:
        """Why a new stream shouldn't be announced: it started too long ago, or the last
        notification was too recent (a dropped stream comes back with a new ID)."""
        age = stream_age_seconds(stream)
        if age is not None and age > config.TWITCH_MAX_STREAM_AGE_MINUTES * 60:
            return f"it started {int(age // 60)} minute(s) ago"

        last_notified = await database.get_state(_notified_key(login))
        if last_notified is not None:
            since = time.time() - float(last_notified)
            if since < config.TWITCH_RENOTIFY_COOLDOWN_MINUTES * 60:
                return f"the last notification was {int(since // 60)} minute(s) ago"
        return None

    async def _save_state(self, key: str, value: str) -> None:
        """Saves a state value; if that fails, retries once after a short pause."""
        try:
            await database.set_state(key, value)
        except Exception as e:
            logger.warning("Couldn't save %s (%s); retrying once", key, e)
            await asyncio.sleep(_SAVE_RETRY_DELAY_SECONDS)
            await database.set_state(key, value)

    def _log_send_failure(self, error: discord.HTTPException) -> None:
        """Logs the first failure, then at most once per _FAILURE_LOG_INTERVAL_SECONDS."""
        self._send_failures += 1
        now = time.time()
        if self._send_failures == 1 or now - self._failure_logged_at >= _FAILURE_LOG_INTERVAL_SECONDS:
            logger.warning(
                "Couldn't send the Twitch live notification (%d failed attempt(s) so far): %s",
                self._send_failures, error,
            )
            self._failure_logged_at = now

    def _log_send_recovery(self) -> None:
        if self._send_failures:
            logger.info("Twitch live notification sent after %d failed attempt(s)", self._send_failures)
        self._send_failures = 0

    async def _announce(self, stream: dict) -> None:
        """Sends the live embed to the notification channel, pinging the role if one is configured.
        If the avatar can't be fetched, the embed is sent without it."""
        channel_id = config.TWITCH_NOTIFICATION_CHANNEL_ID
        channel = self.bot.get_channel(channel_id) or await self.bot.fetch_channel(channel_id)
        try:
            user = await twitch_api.get_user(stream["user_login"])
        except twitch_api.TwitchAPIError as e:
            logger.warning("Couldn't fetch the streamer's avatar (%s); sending the notification without it", e)
            user = None
        embed = build_stream_embed(stream, user)

        role_id = config.TWITCH_PING_ROLE_ID
        if role_id is None:
            await channel.send(embed=embed)
            return
        await channel.send(
            content=f"<@&{role_id}>",
            embed=embed,
            allowed_mentions=discord.AllowedMentions(everyone=False, users=False, roles=[discord.Object(id=role_id)]),
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(TwitchNotificationsCog(bot))
