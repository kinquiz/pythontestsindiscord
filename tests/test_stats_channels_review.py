"""Review tests for the stats channels Cog: edge cases, errors and the daily timer (Discord/Twitch mocked)."""
import asyncio
import datetime
import time
from unittest.mock import AsyncMock, MagicMock
from zoneinfo import ZoneInfo

import discord
import pytest

import config
from cogs import stats_channels_cog
from tests.helpers import make_http_response
from tests.test_stats_channels_cog import (
    ALL_ID, FOLLOWERS_ID, MEMBERS_ID, ROLE_ID, make_channel, make_guild_with_members, make_stats_member, new_name,
    stats_config,  # noqa: F401 (autouse fixture)
)

database = stats_channels_cog.database
twitch_api = stats_channels_cog.twitch_api

pytestmark = pytest.mark.usefixtures("db")


@pytest.fixture
def twitch(monkeypatch):
    monkeypatch.setattr(twitch_api, "is_configured", lambda: True)
    monkeypatch.setattr(twitch_api, "get_broadcaster_id", AsyncMock(return_value="42"))
    monkeypatch.setattr(twitch_api, "get_follower_count", AsyncMock(return_value=55))
    return twitch_api


def make_cog(channels: dict):
    bot = MagicMock()
    bot.get_channel.side_effect = channels.get
    bot.fetch_channel = AsyncMock(side_effect=discord.NotFound(make_http_response(404, "Not Found"), "Unknown Channel"))
    bot.wait_until_ready = AsyncMock()
    return stats_channels_cog.StatsChannelsCog(bot)


def make_setup(members):
    guild = make_guild_with_members(members)
    channels = {
        ALL_ID: make_channel(ALL_ID, "〔👤〕All Members: 19", guild),
        MEMBERS_ID: make_channel(MEMBERS_ID, "〔👤〕Members: 16", guild),
        FOLLOWERS_ID: make_channel(FOLLOWERS_ID, "〔⭐〕Followers: 50", guild),
    }
    return guild, channels, make_cog(channels)


async def save_last_update(seconds_ago: int) -> None:
    await database.set_state(stats_channels_cog.LAST_UPDATED_KEY, str(int(time.time()) - seconds_ago))


class TestCounting:
    async def test_counts_come_from_fetch_not_cache(self, twitch):
        members = [make_stats_member(has_role=True), make_stats_member()]
        guild, channels, cog = make_setup(members)
        """The cache disagrees with the API on purpose."""
        guild.members = []
        guild.member_count = 999

        await cog.update_stats_channels()

        guild.fetch_members.assert_called_once_with(limit=None)
        assert new_name(channels[ALL_ID]) == "〔👤〕All Members: 2"
        assert new_name(channels[MEMBERS_ID]) == "〔👤〕Members: 1"

    @pytest.mark.parametrize("count_bots, expected", [(False, 2), (True, 4)])
    async def test_bots_follow_config(self, twitch, monkeypatch, count_bots, expected):
        monkeypatch.setattr(config, "STATS_COUNT_BOTS", count_bots)
        members = [make_stats_member(), make_stats_member(), make_stats_member(bot=True), make_stats_member(bot=True)]
        _, channels, cog = make_setup(members)

        await cog.update_stats_channels()

        assert new_name(channels[ALL_ID]) == f"〔👤〕All Members: {expected}"

    @pytest.mark.parametrize("count_bots, expected", [(False, 1), (True, 2)])
    async def test_role_count_follows_count_bots(self, twitch, monkeypatch, count_bots, expected):
        monkeypatch.setattr(config, "STATS_COUNT_BOTS", count_bots)
        members = [make_stats_member(has_role=True), make_stats_member(bot=True, has_role=True)]
        _, channels, cog = make_setup(members)

        await cog.update_stats_channels()

        assert new_name(channels[MEMBERS_ID]) == f"〔👤〕Members: {expected}"

    async def test_role_check_uses_configured_role_id(self, twitch):
        member = make_stats_member(has_role=True)
        _, channels, cog = make_setup([member])

        await cog.update_stats_channels()

        member.get_role.assert_called_with(ROLE_ID)

    async def test_empty_guild(self, twitch):
        _, channels, cog = make_setup([])
        await cog.update_stats_channels()
        assert new_name(channels[ALL_ID]) == "〔👤〕All Members: 0"
        assert new_name(channels[MEMBERS_ID]) == "〔👤〕Members: 0"


class TestNames:
    @pytest.mark.parametrize(
        "name, count, expected",
        [
            ("〔👤〕All Members: 19", 20, "〔👤〕All Members: 20"),
            ("〔👤〕Members: 16", 5, "〔👤〕Members: 5"),
            ("〔⭐〕Followers: 55", 1000, "〔⭐〕Followers: 1000"),
            ("〔👤〕All Members: 0", 0, "〔👤〕All Members: 0"),
            ("Stats 2024: 5", 6, "Stats 2024: 6"),
            ("Members:7", 8, "Members:8"),
        ],
    )
    def test_only_trailing_number_changes(self, name, count, expected):
        assert stats_channels_cog.name_with_count(name, count) == expected

    @pytest.mark.parametrize("name", ["〔👤〕All Members", "〔👤〕All Members: ", "19 members", ""])
    def test_names_without_trailing_number(self, name):
        assert stats_channels_cog.name_with_count(name, 1) is None

    @pytest.mark.parametrize(
        "name, count, expected",
        [
            ("〔⭐〕Followers: 1,234", 1235, "〔⭐〕Followers: 1,235"),
            ("〔⭐〕Followers: 1.234.567", 1234568, "〔⭐〕Followers: 1.234.568"),
            ("〔⭐〕Followers: 2 500", 2501, "〔⭐〕Followers: 2 501"),
            ("〔⭐〕Followers: 2 500", 12500, "〔⭐〕Followers: 12 500"),
            ("〔⭐〕Followers: 2 500", 2500, "〔⭐〕Followers: 2 500"),
            ("〔⭐〕Followers: 1,234", 999, "〔⭐〕Followers: 999"),
            ("〔⭐〕Followers: 999", 1000, "〔⭐〕Followers: 1000"),
        ],
    )
    def test_thousands_separators_replace_the_whole_number(self, name, count, expected):
        assert stats_channels_cog.name_with_count(name, count) == expected

    def test_separated_number_unchanged_isnt_renamed(self):
        assert stats_channels_cog.name_with_count("Followers: 1,234", 1234) == "Followers: 1,234"

    async def test_no_rename_when_count_unchanged(self, twitch):
        _, channels, cog = make_setup([make_stats_member() for _ in range(19)])
        channels[MEMBERS_ID].name = "〔👤〕Members: 0"
        channels[FOLLOWERS_ID].name = "〔⭐〕Followers: 55"

        await cog.update_stats_channels()

        channels[ALL_ID].edit.assert_not_awaited()
        channels[MEMBERS_ID].edit.assert_not_awaited()
        channels[FOLLOWERS_ID].edit.assert_not_awaited()

    async def test_second_run_with_same_counts_doesnt_rename(self, twitch):
        _, channels, cog = make_setup([make_stats_member()])

        async def apply_rename(name, reason):
            channels[ALL_ID].name = name

        channels[ALL_ID].edit.side_effect = apply_rename
        await cog.update_stats_channels()
        await cog.update_stats_channels()

        channels[ALL_ID].edit.assert_awaited_once()

    async def test_rename_has_audit_log_reason(self, twitch):
        _, channels, cog = make_setup([make_stats_member()])
        await cog.update_stats_channels()
        assert channels[ALL_ID].edit.await_args.kwargs["reason"] == "Daily stats update"


class TestErrors:
    async def test_deleted_channel_is_logged_and_others_continue(self, twitch, caplog):
        _, channels, cog = make_setup([make_stats_member()])
        del channels[ALL_ID]

        await cog.update_stats_channels()

        cog.bot.fetch_channel.assert_awaited_once_with(ALL_ID)
        channels[MEMBERS_ID].edit.assert_awaited_once()
        channels[FOLLOWERS_ID].edit.assert_awaited_once()
        assert f"Couldn't update stats channel {ALL_ID}" in caplog.text

    async def test_invalid_id_forbidden_fetch(self, twitch, caplog, monkeypatch):
        _, channels, cog = make_setup([make_stats_member()])
        monkeypatch.setattr(config, "STATS_ALL_MEMBERS_CHANNEL_ID", 123)
        cog.bot.fetch_channel.side_effect = discord.Forbidden(make_http_response(), "Missing Access")

        await cog.update_stats_channels()

        assert "Couldn't update stats channel 123" in caplog.text
        channels[MEMBERS_ID].edit.assert_awaited_once()

    async def test_missing_manage_channels(self, twitch, caplog):
        _, channels, cog = make_setup([make_stats_member()])
        for channel in channels.values():
            channel.edit.side_effect = discord.Forbidden(make_http_response(), "Missing Permissions")

        await cog.update_stats_channels()

        for channel in channels.values():
            channel.edit.assert_awaited_once()
        assert caplog.text.count("Missing Permissions") == 3

    async def test_fetch_members_failure(self, twitch, caplog):
        guild, channels, cog = make_setup([])
        guild.fetch_members.side_effect = discord.HTTPException(make_http_response(500, "Server Error"), "boom")

        await cog.update_stats_channels()

        channels[ALL_ID].edit.assert_not_awaited()
        channels[MEMBERS_ID].edit.assert_not_awaited()
        channels[FOLLOWERS_ID].edit.assert_awaited_once()

    async def test_twitch_timeout_skips_only_followers(self, twitch):
        twitch.get_follower_count.side_effect = twitch_api.TwitchAPIError("GET timed out")
        _, channels, cog = make_setup([make_stats_member()])

        await cog.update_stats_channels()

        channels[FOLLOWERS_ID].edit.assert_not_awaited()
        channels[ALL_ID].edit.assert_awaited_once()

    async def test_unknown_streamer_login(self, twitch, caplog):
        twitch.get_broadcaster_id.side_effect = twitch_api.TwitchAPIError("Twitch user 'nobody' not found")
        _, channels, cog = make_setup([])

        await cog.update_stats_channels()

        assert "not found" in caplog.text
        channels[FOLLOWERS_ID].edit.assert_not_awaited()


class TestIndependentRenames:
    async def test_slow_rename_doesnt_delay_the_others(self, twitch):
        """A rename stuck in a rate-limit wait must not hold up the other channels."""
        _, channels, cog = make_setup([make_stats_member()])
        rate_limit_over = asyncio.Event()

        async def rate_limited_edit(name, reason):
            await rate_limit_over.wait()

        channels[ALL_ID].edit.side_effect = rate_limited_edit
        update = asyncio.ensure_future(cog.update_stats_channels())
        for _ in range(20):
            await asyncio.sleep(0)

        channels[MEMBERS_ID].edit.assert_awaited_once()
        channels[FOLLOWERS_ID].edit.assert_awaited_once()
        assert not update.done()

        rate_limit_over.set()
        await update

    async def test_members_fetched_once_for_concurrent_counts(self, twitch):
        guild, channels, cog = make_setup([make_stats_member(has_role=True)])
        await cog.update_stats_channels()
        assert guild.fetch_members.call_count == 1


class TestSchedule:
    async def test_update_saves_time(self, twitch):
        _, _, cog = make_setup([make_stats_member()])
        await cog.update_stats_channels()

        saved = await database.get_state(stats_channels_cog.LAST_UPDATED_KEY)
        assert abs(int(saved) - time.time()) < 5

    async def test_disabled_update_doesnt_save_time(self, twitch, monkeypatch):
        monkeypatch.setattr(config, "STATS_CHANNELS_ENABLED", False)
        _, _, cog = make_setup([])
        await cog.update_stats_channels()
        assert await database.get_state(stats_channels_cog.LAST_UPDATED_KEY) is None

    @pytest.mark.parametrize("seconds_ago, updates", [(None, True), (3601, True), (3599, False), (60, False)])
    async def test_startup_update_only_after_an_hour(self, twitch, seconds_ago, updates):
        _, channels, cog = make_setup([make_stats_member()])
        if seconds_ago is not None:
            await save_last_update(seconds_ago)

        await cog.before_update_stats_channels()

        assert channels[ALL_ID].edit.await_count == (1 if updates else 0)

    async def test_corrupt_saved_time_updates_at_startup(self, twitch):
        _, channels, cog = make_setup([make_stats_member()])
        await database.set_state(stats_channels_cog.LAST_UPDATED_KEY, "not a number")

        await cog.before_update_stats_channels()

        channels[ALL_ID].edit.assert_awaited_once()

    async def test_runs_daily_at_configured_time(self, twitch, monkeypatch):
        update_time = datetime.time(3, 30, tzinfo=ZoneInfo("Europe/Helsinki"))
        monkeypatch.setattr(config, "STATS_UPDATE_TIME", update_time)
        _, channels, cog = make_setup([make_stats_member()])
        await save_last_update(60)

        await cog.cog_load()
        loop = cog.update_stats_channels
        """before_loop reads the DB in a thread, so wait (up to 2 s) until the loop has scheduled its first run."""
        for _ in range(200):
            if loop.next_iteration is not None:
                break
            await asyncio.sleep(0.01)

        assert loop.is_running()
        assert loop.time == [update_time]
        """Recently updated, so nothing ran at startup, and the first scheduled run is still ahead."""
        assert loop.current_loop == 0
        channels[ALL_ID].edit.assert_not_awaited()
        next_run = loop.next_iteration.astimezone(update_time.tzinfo)
        assert (next_run.hour, next_run.minute) == (3, 30)
        assert datetime.timedelta(0) < loop.next_iteration - discord.utils.utcnow() <= datetime.timedelta(hours=24)

        await cog.cog_unload()
        await asyncio.sleep(0)
        assert not loop.is_running()

    async def test_scheduled_run_updates_channels(self, twitch):
        _, channels, cog = make_setup([make_stats_member()])
        await save_last_update(60)

        """What the loop runs at the scheduled time."""
        await cog.update_stats_channels()

        channels[ALL_ID].edit.assert_awaited_once()

    async def test_no_second_timer(self, twitch):
        _, _, cog = make_setup([])
        await save_last_update(60)
        await cog.cog_load()
        task = cog.update_stats_channels.get_task()

        with pytest.raises(RuntimeError):
            cog.update_stats_channels.start()
        assert cog.update_stats_channels.get_task() is task

        await cog.cog_unload()

    def test_no_listeners_that_restart_on_reconnect(self):
        """The loop is started only from cog_load (once per extension load), never from on_ready/on_resumed."""
        assert stats_channels_cog.StatsChannelsCog(MagicMock()).get_listeners() == []

    async def test_timer_per_cog_instance(self):
        first = stats_channels_cog.StatsChannelsCog(MagicMock())
        second = stats_channels_cog.StatsChannelsCog(MagicMock())
        assert first.update_stats_channels is not second.update_stats_channels
