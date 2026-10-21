"""
Stats voice channels: every day at stats_channels.update_time (and at startup if the last
update was over an hour ago), replaces the number at the end of their names with the
current count (all members, Member role, Twitch followers).
"""
import asyncio
import datetime
import logging
import re
import time

import discord
from discord.ext import commands, tasks

import config
import database
import twitch_api

logger = logging.getLogger("bot.stats_channels")

"""
The count at the end of a channel name, e.g. the 19 in "〔👤〕All Members: 19".
Thousands separators (comma, dot, space, no-break spaces) are part of the number, so "1,234" matches whole.
"""
_TRAILING_NUMBER_RE = re.compile(r"\d{1,3}(?:[,.   ]\d{3})+$|\d+$")

"""bot_state key holding the unix time of the last update."""
LAST_UPDATED_KEY = "stats_channels_last_updated"
"""At startup, the channels are only updated if the last update is older than this."""
STARTUP_UPDATE_AFTER_SECONDS = 3600


def name_with_count(name: str, count: int) -> str | None:
    """`name` with its trailing number replaced by `count`, keeping the number's thousands separator
    (if it had one); None if the name doesn't end with a number."""
    match = _TRAILING_NUMBER_RE.search(name)
    if not match:
        return None
    separator = next((char for char in match.group() if not char.isdigit()), None)
    number = f"{count:,}".replace(",", separator) if separator else str(count)
    return name[: match.start()] + number


class StatsChannelsCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        """Guild ID -> task fetching its members, shared by both member counts during one update."""
        self._member_fetches: dict[int, asyncio.Future] = {}

    async def cog_load(self) -> None:
        self.update_stats_channels.change_interval(time=config.STATS_UPDATE_TIME)
        self.update_stats_channels.start()

    async def cog_unload(self) -> None:
        self.update_stats_channels.cancel()

    @tasks.loop(time=datetime.time(0, 0))
    async def update_stats_channels(self) -> None:
        """Daily at stats_channels.update_time (set from config in cog_load)."""
        await self._run_update()

    @update_stats_channels.before_loop
    async def before_update_stats_channels(self) -> None:
        """Waits for the DB and the bot, then runs the startup update unless the last one was under an hour ago."""
        await database.ready.wait()
        await self.bot.wait_until_ready()

        since_last = await self._seconds_since_last_update()
        if since_last is not None and since_last < STARTUP_UPDATE_AFTER_SECONDS:
            logger.info("Stats channels were updated %d minute(s) ago; skipping the startup update", since_last // 60)
            return
        await self._run_update()

    async def _seconds_since_last_update(self) -> int | None:
        """None if there's no saved update time (or it can't be read)."""
        try:
            last_updated = await database.get_state(LAST_UPDATED_KEY)
            return int(time.time()) - int(last_updated) if last_updated is not None else None
        except Exception:
            logger.exception("Couldn't read the last stats update time; updating now")
            return None

    async def _run_update(self) -> None:
        """Updates every configured channel concurrently, so a rate-limit wait on one channel
        doesn't delay the others, then saves the update time."""
        if not config.STATS_CHANNELS_ENABLED:
            return

        self._member_fetches = {}
        try:
            await asyncio.gather(
                self._update_channel(config.STATS_ALL_MEMBERS_CHANNEL_ID, self._count_all_members),
                self._update_channel(config.STATS_MEMBERS_CHANNEL_ID, self._count_role_members),
                self._update_channel(config.STATS_FOLLOWERS_CHANNEL_ID, self._count_followers),
            )
        finally:
            self._member_fetches = {}

        try:
            await database.set_state(LAST_UPDATED_KEY, str(int(time.time())))
        except Exception:
            logger.exception("Couldn't save the stats update time")

    async def _update_channel(self, channel_id: int | None, count_for) -> None:
        """Counts with `count_for(guild)` and renames the channel. Errors are logged, not raised,
        so one failing channel doesn't stop the others or the loop."""
        if channel_id is None:
            return
        try:
            channel = self.bot.get_channel(channel_id) or await self.bot.fetch_channel(channel_id)
            count = await count_for(channel.guild)
            if count is not None:
                await self._rename_with_count(channel, count)
        except (discord.HTTPException, twitch_api.TwitchAPIError) as e:
            logger.warning("Couldn't update stats channel %s: %s", channel_id, e)
        except Exception:
            logger.exception("Unexpected error while updating stats channel %s", channel_id)

    async def _rename_with_count(self, channel: discord.abc.GuildChannel, count: int) -> None:
        """Renames only if the name actually changes (Discord allows 2 renames per 10 minutes per channel)."""
        new_name = name_with_count(channel.name, count)
        if new_name is None:
            logger.warning("Stats channel %r (%s) doesn't end with a number; skipping", channel.name, channel.id)
            return
        if new_name == channel.name:
            logger.info("Stats channel %r is up to date", channel.name)
            return

        old_name = channel.name
        await channel.edit(name=new_name, reason="Daily stats update")
        logger.info("Renamed stats channel %s: %r -> %r", channel.id, old_name, new_name)

    async def _fetch_members(self, guild: discord.Guild) -> list[discord.Member]:
        """Every member from the API, not just the cache (needs the Server Members intent).
        Fetched once per update; concurrent callers await the same request."""
        if guild.id not in self._member_fetches:
            self._member_fetches[guild.id] = asyncio.ensure_future(self._load_members(guild))
        return await self._member_fetches[guild.id]

    @staticmethod
    async def _load_members(guild: discord.Guild) -> list[discord.Member]:
        return [member async for member in guild.fetch_members(limit=None)]

    async def _counted_members(self, guild: discord.Guild) -> list[discord.Member]:
        """Fetched members without bots, unless stats_channels.count_bots is on (applies to both member counts)."""
        members = await self._fetch_members(guild)
        if config.STATS_COUNT_BOTS:
            return members
        return [member for member in members if not member.bot]

    async def _count_all_members(self, guild: discord.Guild) -> int:
        return len(await self._counted_members(guild))

    async def _count_role_members(self, guild: discord.Guild) -> int | None:
        if config.STATS_MEMBER_ROLE_ID is None:
            logger.warning("stats_channels.member_role_id is not set in config.json; skipping the Members channel")
            return None
        members = await self._counted_members(guild)
        return sum(1 for member in members if member.get_role(config.STATS_MEMBER_ROLE_ID) is not None)

    async def _count_followers(self, guild: discord.Guild) -> int | None:
        if not twitch_api.is_configured() or not config.TWITCH_STREAMER_LOGIN:
            logger.warning("Twitch credentials or twitch.streamer_login are missing; skipping the Followers channel")
            return None
        broadcaster_id = await twitch_api.get_broadcaster_id(config.TWITCH_STREAMER_LOGIN)
        return await twitch_api.get_follower_count(broadcaster_id)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(StatsChannelsCog(bot))
