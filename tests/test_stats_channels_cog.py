from unittest.mock import AsyncMock, MagicMock

import pytest

import config
from cogs import stats_channels_cog
from tests.helpers import make_http_response

twitch_api = stats_channels_cog.twitch_api

pytestmark = pytest.mark.usefixtures("db")

ALL_ID, MEMBERS_ID, FOLLOWERS_ID, ROLE_ID = 11, 12, 13, 99


@pytest.fixture(autouse=True)
def stats_config(monkeypatch):
    monkeypatch.setattr(config, "STATS_CHANNELS_ENABLED", True)
    monkeypatch.setattr(config, "STATS_ALL_MEMBERS_CHANNEL_ID", ALL_ID)
    monkeypatch.setattr(config, "STATS_MEMBERS_CHANNEL_ID", MEMBERS_ID)
    monkeypatch.setattr(config, "STATS_FOLLOWERS_CHANNEL_ID", FOLLOWERS_ID)
    monkeypatch.setattr(config, "STATS_MEMBER_ROLE_ID", ROLE_ID)
    monkeypatch.setattr(config, "STATS_COUNT_BOTS", False)
    monkeypatch.setattr(config, "TWITCH_STREAMER_LOGIN", "streamer")


@pytest.fixture
def twitch(monkeypatch):
    monkeypatch.setattr(twitch_api, "is_configured", lambda: True)
    monkeypatch.setattr(twitch_api, "get_broadcaster_id", AsyncMock(return_value="42"))
    monkeypatch.setattr(twitch_api, "get_follower_count", AsyncMock(return_value=55))
    return twitch_api


def make_stats_member(bot=False, has_role=False):
    member = MagicMock()
    member.bot = bot
    member.get_role.side_effect = lambda role_id: MagicMock() if has_role and role_id == ROLE_ID else None
    return member


def make_guild_with_members(members):
    guild = MagicMock()
    guild.id = 1

    async def fetch_members(limit=None):
        for member in members:
            yield member

    guild.fetch_members = MagicMock(side_effect=fetch_members)
    return guild


def make_channel(channel_id, name, guild):
    channel = MagicMock()
    channel.id = channel_id
    channel.name = name
    channel.guild = guild
    channel.edit = AsyncMock()
    return channel


@pytest.fixture
def members():
    return [
        make_stats_member(has_role=True),
        make_stats_member(has_role=True),
        make_stats_member(),
        make_stats_member(bot=True),
    ]


@pytest.fixture
def channels(members):
    guild = make_guild_with_members(members)
    return {
        ALL_ID: make_channel(ALL_ID, "〔👤〕All Members: 19", guild),
        MEMBERS_ID: make_channel(MEMBERS_ID, "〔👤〕Members: 16", guild),
        FOLLOWERS_ID: make_channel(FOLLOWERS_ID, "〔⭐〕Followers: 50", guild),
    }


@pytest.fixture
def cog(channels):
    bot = MagicMock()
    bot.get_channel.side_effect = channels.get
    bot.fetch_channel = AsyncMock()
    return stats_channels_cog.StatsChannelsCog(bot)


def new_name(channel):
    return channel.edit.await_args.kwargs["name"]


class TestNameWithCount:
    def test_replaces_only_trailing_number(self):
        assert stats_channels_cog.name_with_count("〔👤〕All Members: 19", 120) == "〔👤〕All Members: 120"
        assert stats_channels_cog.name_with_count("Top 10 fans: 3", 4) == "Top 10 fans: 4"

    def test_no_trailing_number(self):
        assert stats_channels_cog.name_with_count("〔👤〕All Members", 5) is None


class TestUpdateStatsChannels:
    async def test_updates_all_three(self, cog, channels, twitch):
        await cog.update_stats_channels()

        assert new_name(channels[ALL_ID]) == "〔👤〕All Members: 3"
        assert new_name(channels[MEMBERS_ID]) == "〔👤〕Members: 2"
        assert new_name(channels[FOLLOWERS_ID]) == "〔⭐〕Followers: 55"
        twitch.get_follower_count.assert_awaited_once_with("42")

    async def test_members_fetched_once_per_run(self, cog, channels, twitch):
        await cog.update_stats_channels()
        assert channels[ALL_ID].guild.fetch_members.call_count == 1

    async def test_counts_bots_when_enabled(self, cog, channels, twitch, monkeypatch):
        monkeypatch.setattr(config, "STATS_COUNT_BOTS", True)
        await cog.update_stats_channels()
        assert new_name(channels[ALL_ID]) == "〔👤〕All Members: 4"

    async def test_unchanged_name_is_not_renamed(self, cog, channels, twitch):
        channels[ALL_ID].name = "〔👤〕All Members: 3"
        await cog.update_stats_channels()
        channels[ALL_ID].edit.assert_not_awaited()

    async def test_name_without_number_is_skipped(self, cog, channels, twitch):
        channels[ALL_ID].name = "All Members"
        await cog.update_stats_channels()
        channels[ALL_ID].edit.assert_not_awaited()

    async def test_disabled(self, cog, channels, twitch, monkeypatch):
        monkeypatch.setattr(config, "STATS_CHANNELS_ENABLED", False)
        await cog.update_stats_channels()
        for channel in channels.values():
            channel.edit.assert_not_awaited()

    async def test_unset_channel_and_role_are_skipped(self, cog, channels, twitch, monkeypatch):
        monkeypatch.setattr(config, "STATS_ALL_MEMBERS_CHANNEL_ID", None)
        monkeypatch.setattr(config, "STATS_MEMBER_ROLE_ID", None)
        await cog.update_stats_channels()

        channels[ALL_ID].edit.assert_not_awaited()
        channels[MEMBERS_ID].edit.assert_not_awaited()
        channels[FOLLOWERS_ID].edit.assert_awaited_once()

    async def test_missing_twitch_config_skips_followers(self, cog, channels, twitch, monkeypatch):
        monkeypatch.setattr(twitch_api, "is_configured", lambda: False)
        await cog.update_stats_channels()

        channels[FOLLOWERS_ID].edit.assert_not_awaited()
        channels[ALL_ID].edit.assert_awaited_once()

    async def test_twitch_error_doesnt_stop_member_channels(self, cog, channels, twitch):
        twitch.get_follower_count.side_effect = twitch_api.TwitchAPIError("down")
        await cog.update_stats_channels()

        channels[ALL_ID].edit.assert_awaited_once()
        channels[MEMBERS_ID].edit.assert_awaited_once()
        channels[FOLLOWERS_ID].edit.assert_not_awaited()

    async def test_forbidden_rename_doesnt_stop_others(self, cog, channels, twitch):
        channels[ALL_ID].edit.side_effect = stats_channels_cog.discord.Forbidden(make_http_response(), "Missing Permissions")
        await cog.update_stats_channels()

        channels[MEMBERS_ID].edit.assert_awaited_once()
        channels[FOLLOWERS_ID].edit.assert_awaited_once()

    async def test_unexpected_error_is_logged_not_raised(self, cog, channels, twitch):
        channels[ALL_ID].edit.side_effect = RuntimeError("boom")
        await cog.update_stats_channels()
        channels[MEMBERS_ID].edit.assert_awaited_once()

    async def test_uncached_channel_is_fetched(self, cog, channels, twitch, monkeypatch):
        monkeypatch.setattr(config, "STATS_MEMBERS_CHANNEL_ID", None)
        monkeypatch.setattr(config, "STATS_FOLLOWERS_CHANNEL_ID", None)
        cog.bot.get_channel.side_effect = lambda channel_id: None
        cog.bot.fetch_channel.return_value = channels[ALL_ID]

        await cog.update_stats_channels()

        cog.bot.fetch_channel.assert_awaited_once_with(ALL_ID)
        channels[ALL_ID].edit.assert_awaited_once()
