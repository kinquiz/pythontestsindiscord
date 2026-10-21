import time
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

import config
from cogs import twitch_notifications_cog
from tests.helpers import make_http_response, sent_embed

twitch_api = twitch_notifications_cog.twitch_api
database = twitch_notifications_cog.database

CHANNEL_ID, ROLE_ID = 700, 800


def started_minutes_ago(minutes: float) -> str:
    """started_at in Twitch's format (UTC with a Z suffix)."""
    started = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    return started.strftime("%Y-%m-%dT%H:%M:%SZ")


LIVE_STREAM = {
    "id": "stream-1",
    "user_login": "streamer",
    "user_name": "Streamer",
    "type": "live",
    "title": "Speedrun",
    "game_name": "Celeste",
    "started_at": started_minutes_ago(2),
    "thumbnail_url": "https://static-cdn.jtvnw.net/previews-ttv/live_user_streamer-{width}x{height}.jpg",
}
USER = {"id": "42", "login": "streamer", "display_name": "Streamer", "profile_image_url": "https://img/avatar.png"}


@pytest.fixture(autouse=True)
def twitch_config(monkeypatch):
    monkeypatch.setattr(config, "TWITCH_NOTIFICATIONS_ENABLED", True)
    monkeypatch.setattr(config, "TWITCH_STREAMER_LOGIN", "streamer")
    monkeypatch.setattr(config, "TWITCH_NOTIFICATION_CHANNEL_ID", CHANNEL_ID)
    monkeypatch.setattr(config, "TWITCH_PING_ROLE_ID", None)
    monkeypatch.setattr(config, "TWITCH_RENOTIFY_COOLDOWN_MINUTES", 15)
    monkeypatch.setattr(config, "TWITCH_MAX_STREAM_AGE_MINUTES", 30)
    monkeypatch.setattr(twitch_api, "is_configured", lambda: True)


@pytest.fixture
def twitch(monkeypatch):
    monkeypatch.setattr(twitch_api, "get_stream", AsyncMock(return_value=dict(LIVE_STREAM)))
    monkeypatch.setattr(twitch_api, "get_user", AsyncMock(return_value=USER))
    return twitch_api


@pytest.fixture
def channel():
    channel = MagicMock()
    channel.send = AsyncMock()
    return channel


@pytest.fixture
def cog(channel):
    bot = MagicMock()
    bot.get_channel.side_effect = lambda channel_id: channel if channel_id == CHANNEL_ID else None
    return twitch_notifications_cog.TwitchNotificationsCog(bot)


pytestmark = pytest.mark.usefixtures("db")


class TestCheckStream:
    async def test_announces_new_stream_once(self, cog, channel, twitch):
        await cog.check_stream()
        await cog.check_stream()

        channel.send.assert_awaited_once()
        embed = sent_embed(channel.send)
        assert embed.title == "Speedrun"
        assert embed.url == "https://www.twitch.tv/streamer"
        assert embed.fields[0].value == "Celeste"
        assert embed.image.url.startswith("https://static-cdn.jtvnw.net/previews-ttv/live_user_streamer-1280x720.jpg")
        assert embed.thumbnail.url == "https://img/avatar.png"
        assert "content" not in channel.send.await_args.kwargs

    async def test_restart_doesnt_announce_again(self, cog, channel, twitch):
        await cog.check_stream()
        restarted = twitch_notifications_cog.TwitchNotificationsCog(cog.bot)
        await restarted.check_stream()
        channel.send.assert_awaited_once()

    async def test_new_stream_after_cooldown_is_announced(self, cog, channel, twitch):
        await cog.check_stream()
        twitch.get_stream.return_value = None
        await cog.check_stream()
        await database.set_state("twitch_last_notified_at:streamer", str(int(time.time()) - 16 * 60))
        twitch.get_stream.return_value = dict(LIVE_STREAM, id="stream-2")
        await cog.check_stream()

        assert channel.send.await_count == 2

    async def test_new_stream_within_cooldown_is_marked_not_announced(self, cog, channel, twitch):
        """A dropped stream that comes back with a new ID within 15 minutes isn't announced again, ever."""
        await cog.check_stream()
        twitch.get_stream.return_value = dict(LIVE_STREAM, id="stream-2")
        await cog.check_stream()
        await database.set_state("twitch_last_notified_at:streamer", str(int(time.time()) - 16 * 60))
        await cog.check_stream()

        channel.send.assert_awaited_once()
        assert await database.get_state("twitch_last_stream_id:streamer") == "stream-2"

    async def test_zero_cooldown_announces_every_new_stream(self, cog, channel, twitch, monkeypatch):
        monkeypatch.setattr(config, "TWITCH_RENOTIFY_COOLDOWN_MINUTES", 0)
        await cog.check_stream()
        twitch.get_stream.return_value = dict(LIVE_STREAM, id="stream-2")
        await cog.check_stream()
        assert channel.send.await_count == 2

    async def test_old_stream_is_marked_not_announced(self, cog, channel, twitch):
        twitch.get_stream.return_value = dict(LIVE_STREAM, started_at=started_minutes_ago(31))
        await cog.check_stream()

        channel.send.assert_not_awaited()
        assert await database.get_state("twitch_last_stream_id:streamer") == "stream-1"

    async def test_stream_just_under_max_age_is_announced(self, cog, channel, twitch):
        twitch.get_stream.return_value = dict(LIVE_STREAM, started_at=started_minutes_ago(29))
        await cog.check_stream()
        channel.send.assert_awaited_once()

    @pytest.mark.parametrize("started_at", [None, "", "yesterday", 12345])
    async def test_missing_or_invalid_started_at_counts_as_fresh(self, cog, channel, twitch, started_at):
        twitch.get_stream.return_value = dict(LIVE_STREAM, started_at=started_at)
        await cog.check_stream()
        channel.send.assert_awaited_once()

    async def test_saves_notification_time(self, cog, channel, twitch):
        await cog.check_stream()
        saved = await database.get_state("twitch_last_notified_at:streamer")
        assert abs(int(saved) - time.time()) < 5

    async def test_offline_does_nothing(self, cog, channel, twitch):
        twitch.get_stream.return_value = None
        await cog.check_stream()
        channel.send.assert_not_awaited()

    async def test_pings_configured_role(self, cog, channel, twitch, monkeypatch):
        monkeypatch.setattr(config, "TWITCH_PING_ROLE_ID", ROLE_ID)
        await cog.check_stream()

        kwargs = channel.send.await_args.kwargs
        assert kwargs["content"] == f"<@&{ROLE_ID}>"
        assert [role.id for role in kwargs["allowed_mentions"].roles] == [ROLE_ID]
        assert kwargs["allowed_mentions"].everyone is False

    async def test_failed_send_is_retried_next_poll(self, cog, channel, twitch):
        channel.send.side_effect = [discord.Forbidden(make_http_response(), "Missing Permissions"), None]

        await cog.check_stream()
        assert await twitch_notifications_cog.database.get_state("twitch_last_stream_id:streamer") is None

        await cog.check_stream()
        assert await twitch_notifications_cog.database.get_state("twitch_last_stream_id:streamer") == "stream-1"
        assert channel.send.await_count == 2

    async def test_twitch_error_is_logged_not_raised(self, cog, channel, twitch):
        twitch.get_stream.side_effect = twitch_api.TwitchAPIError("down")
        await cog.check_stream()
        channel.send.assert_not_awaited()

    async def test_missing_avatar_still_announces(self, cog, channel, twitch):
        twitch.get_user.return_value = None
        await cog.check_stream()

        embed = sent_embed(channel.send)
        assert embed.thumbnail.url is None


class TestDisabledReason:
    def test_all_configured(self):
        assert twitch_notifications_cog.disabled_reason() is None

    @pytest.mark.parametrize(
        "name, value",
        [
            ("TWITCH_NOTIFICATIONS_ENABLED", False),
            ("TWITCH_STREAMER_LOGIN", None),
            ("TWITCH_NOTIFICATION_CHANNEL_ID", None),
        ],
    )
    def test_missing_setting(self, monkeypatch, name, value):
        monkeypatch.setattr(config, name, value)
        assert twitch_notifications_cog.disabled_reason() is not None

    def test_missing_credentials(self, monkeypatch):
        monkeypatch.setattr(twitch_api, "is_configured", lambda: False)
        assert "TWITCH_CLIENT_ID" in twitch_notifications_cog.disabled_reason()
