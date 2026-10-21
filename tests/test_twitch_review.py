"""Review tests for the Twitch client, live notifications and the stream embed (Discord/Twitch mocked)."""
import asyncio
import logging
import re
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import aiohttp
import discord
import pytest

import config
import database
import twitch_api
from cogs import twitch_notifications_cog
from tests.helpers import make_http_response, sent_embed
from tests.test_twitch_notifications_cog import started_minutes_ago
from utils.stream_embeds import build_stream_embed

STATE_KEY = "twitch_last_stream_id:streamer"
CHANNEL_ID = 700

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


@pytest.fixture(autouse=True)
def twitch_config(monkeypatch):
    monkeypatch.setattr(config, "TWITCH_CLIENT_ID", "client-id")
    monkeypatch.setattr(config, "TWITCH_CLIENT_SECRET", "client-secret")
    monkeypatch.setattr(config, "TWITCH_NOTIFICATIONS_ENABLED", True)
    monkeypatch.setattr(config, "TWITCH_STREAMER_LOGIN", "streamer")
    monkeypatch.setattr(config, "TWITCH_NOTIFICATION_CHANNEL_ID", CHANNEL_ID)
    monkeypatch.setattr(config, "TWITCH_PING_ROLE_ID", None)
    monkeypatch.setattr(config, "TWITCH_POLL_INTERVAL_SECONDS", 90)
    monkeypatch.setattr(config, "TWITCH_RENOTIFY_COOLDOWN_MINUTES", 15)
    monkeypatch.setattr(config, "TWITCH_MAX_STREAM_AGE_MINUTES", 30)
    monkeypatch.setattr(twitch_api, "_access_token", None)
    monkeypatch.setattr(twitch_api, "_token_expires_at", 0.0)
    monkeypatch.setattr(twitch_api, "_broadcaster_ids", {})


def token_response(token="token-1", expires_in=3600):
    return 200, {"access_token": token, "expires_in": expires_in}


"""--- Fake aiohttp session for _send (no network) ---"""


class FakeResponse:
    def __init__(self, status, body):
        self.status = status
        self.body = body

    async def json(self, content_type=None):
        if isinstance(self.body, Exception):
            raise self.body
        return self.body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FakeSession:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    def __call__(self, **kwargs):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        if self.error:
            raise self.error
        return self.response


class TestSend:
    @pytest.mark.parametrize(
        "error", [asyncio.TimeoutError(), aiohttp.ClientConnectionError("refused"), aiohttp.ClientPayloadError("cut")]
    )
    async def test_network_errors_become_twitch_errors(self, monkeypatch, error):
        monkeypatch.setattr(aiohttp, "ClientSession", FakeSession(error=error))
        with pytest.raises(twitch_api.TwitchAPIError):
            await twitch_api._send("GET", "https://api.twitch.tv/helix/streams")

    @pytest.mark.parametrize("body", [None, ValueError("not json"), ["unexpected", "list"], "text"])
    async def test_empty_or_unexpected_body_becomes_empty_dict(self, monkeypatch, body):
        monkeypatch.setattr(aiohttp, "ClientSession", FakeSession(FakeResponse(502, body)))
        assert await twitch_api._send("GET", "https://api.twitch.tv/helix/streams") == (502, {})

    async def test_secret_is_sent_in_body_not_url(self, monkeypatch):
        session = FakeSession(FakeResponse(200, {"access_token": "t", "expires_in": 100}))
        monkeypatch.setattr(aiohttp, "ClientSession", session)

        await twitch_api.get_app_token()

        method, url, kwargs = session.calls[0]
        assert method == "POST" and "client_secret" not in url
        assert kwargs["data"]["client_secret"] == "client-secret"
        assert kwargs["data"]["grant_type"] == "client_credentials"


class TestTokenAndHelix:
    async def test_concurrent_callers_share_one_token_request(self, monkeypatch):
        monkeypatch.setattr(twitch_api, "_token_lock", asyncio.Lock())

        async def slow_token(*args, **kwargs):
            await asyncio.sleep(0.01)
            return token_response("shared")

        send = AsyncMock(side_effect=slow_token)
        monkeypatch.setattr(twitch_api, "_send", send)

        tokens = await asyncio.gather(*(twitch_api.get_app_token() for _ in range(5)))

        assert tokens == ["shared"] * 5
        assert send.await_count == 1

    async def test_headers(self, monkeypatch):
        send = AsyncMock(side_effect=[token_response("abc"), (200, {"data": []})])
        monkeypatch.setattr(twitch_api, "_send", send)

        await twitch_api.get_stream("streamer")

        headers = send.await_args.kwargs["headers"]
        assert headers == {"Client-Id": "client-id", "Authorization": "Bearer abc"}
        assert send.await_args.kwargs["params"] == {"user_login": "streamer"}

    async def test_429_raises_without_retry(self, monkeypatch):
        send = AsyncMock(side_effect=[token_response(), (429, {"message": "Too Many Requests"})])
        monkeypatch.setattr(twitch_api, "_send", send)

        with pytest.raises(twitch_api.TwitchAPIError, match="429"):
            await twitch_api.get_follower_count("42")
        assert send.await_count == 2

    async def test_token_endpoint_unreachable(self, monkeypatch):
        monkeypatch.setattr(twitch_api, "_send", AsyncMock(side_effect=twitch_api.TwitchAPIError("timeout")))
        with pytest.raises(twitch_api.TwitchAPIError):
            await twitch_api.get_stream("streamer")

    async def test_failed_token_request_is_not_cached(self, monkeypatch):
        monkeypatch.setattr(twitch_api, "_send", AsyncMock(side_effect=[(500, {}), token_response("ok")]))
        with pytest.raises(twitch_api.TwitchAPIError):
            await twitch_api.get_app_token()
        assert await twitch_api.get_app_token() == "ok"

    async def test_follower_total_zero(self, monkeypatch):
        monkeypatch.setattr(twitch_api, "_send", AsyncMock(side_effect=[token_response(), (200, {"total": 0})]))
        assert await twitch_api.get_follower_count("42") == 0

    @pytest.mark.parametrize("total", [None, "55", 5.5, True, [], {}])
    async def test_follower_total_wrong_type(self, monkeypatch, total):
        monkeypatch.setattr(twitch_api, "_send", AsyncMock(side_effect=[token_response(), (200, {"total": total})]))
        with pytest.raises(twitch_api.TwitchAPIError, match="^Unexpected follower count in response$"):
            await twitch_api.get_follower_count("42")

    @pytest.mark.parametrize("data", [{"id": "1"}, "live", None, ["stream"], [None]])
    async def test_stream_data_wrong_type(self, monkeypatch, data):
        monkeypatch.setattr(twitch_api, "_send", AsyncMock(side_effect=[token_response(), (200, {"data": data})]))
        with pytest.raises(twitch_api.TwitchAPIError, match="^Unexpected response from /streams$"):
            await twitch_api.get_stream("streamer")

    async def test_user_data_wrong_type(self, monkeypatch):
        monkeypatch.setattr(twitch_api, "_send", AsyncMock(side_effect=[token_response(), (200, {"data": "x"})]))
        with pytest.raises(twitch_api.TwitchAPIError, match="^Unexpected response from /users$"):
            await twitch_api.get_user("streamer")

    async def test_missing_data_is_an_error(self, monkeypatch):
        monkeypatch.setattr(twitch_api, "_send", AsyncMock(side_effect=[token_response(), (200, {})]))
        with pytest.raises(twitch_api.TwitchAPIError):
            await twitch_api.get_stream("streamer")

    async def test_unknown_login_for_streams_looks_offline(self, monkeypatch):
        """Helix returns an empty list for a login that doesn't exist; the Cog checks the login at startup."""
        monkeypatch.setattr(twitch_api, "_send", AsyncMock(side_effect=[token_response(), (200, {"data": []})]))
        assert await twitch_api.get_stream("no_such_user_xyz") is None


"""--- Notifications ---"""


@pytest.fixture
def channel():
    channel = MagicMock(spec=discord.TextChannel)
    channel.send = AsyncMock()
    return channel


@pytest.fixture
def stream_api(monkeypatch):
    monkeypatch.setattr(twitch_api, "get_stream", AsyncMock(return_value=dict(LIVE_STREAM)))
    monkeypatch.setattr(twitch_api, "get_user", AsyncMock(return_value={"profile_image_url": "https://img/a.png"}))
    return twitch_api


def make_notifications_cog(channel):
    bot = MagicMock()
    bot.get_channel.side_effect = lambda channel_id: channel if channel_id == CHANNEL_ID else None
    bot.fetch_channel = AsyncMock(side_effect=discord.NotFound(make_http_response(404, "Not Found"), "Unknown Channel"))
    bot.wait_until_ready = AsyncMock()
    return twitch_notifications_cog.TwitchNotificationsCog(bot)


def fake_clock(monkeypatch, start: float) -> list[float]:
    """Replaces the Cog's clock; returns a one-item list to move time forward."""
    now = [start]
    monkeypatch.setattr(twitch_notifications_cog, "time", SimpleNamespace(time=lambda: now[0]))
    return now


@pytest.mark.usefixtures("db")
class TestNotifications:
    async def test_offline_online_offline_online_same_id(self, channel, stream_api):
        """Twitch keeps the stream ID when a broadcast briefly drops and resumes."""
        cog = make_notifications_cog(channel)
        for stream in (None, dict(LIVE_STREAM), None, dict(LIVE_STREAM)):
            stream_api.get_stream.return_value = stream
            await cog.check_stream()
        channel.send.assert_awaited_once()

    async def test_dropped_stream_with_new_id_isnt_announced_twice(self, channel, stream_api):
        cog = make_notifications_cog(channel)
        for stream in (dict(LIVE_STREAM), None, dict(LIVE_STREAM, id="stream-2", started_at=started_minutes_ago(0))):
            stream_api.get_stream.return_value = stream
            await cog.check_stream()
        channel.send.assert_awaited_once()

    async def test_already_live_after_restart_with_saved_id(self, channel, stream_api):
        await database.set_state(STATE_KEY, "stream-1")
        await make_notifications_cog(channel).check_stream()
        channel.send.assert_not_awaited()

    async def test_saved_id_survives_new_db_connection(self, channel, stream_api):
        await make_notifications_cog(channel).check_stream()
        """database.py opens a new connection per call, so this reads what was committed to disk."""
        assert await database.get_state(STATE_KEY) == "stream-1"

    async def test_first_start_mid_stream_too_old_isnt_announced(self, channel, stream_api, caplog):
        caplog.set_level(logging.INFO)
        stream_api.get_stream.return_value = dict(LIVE_STREAM, started_at=started_minutes_ago(120))

        await make_notifications_cog(channel).check_stream()

        channel.send.assert_not_awaited()
        assert await database.get_state(STATE_KEY) == "stream-1"
        assert "started 120 minute(s) ago" in caplog.text

    @pytest.mark.parametrize("stream_type", ["", "rerun", None])
    async def test_non_live_type_is_ignored(self, channel, stream_api, stream_type):
        stream_api.get_stream.return_value = dict(LIVE_STREAM, type=stream_type)
        await make_notifications_cog(channel).check_stream()
        channel.send.assert_not_awaited()

    async def test_notification_channel_deleted(self, stream_api, caplog):
        cog = make_notifications_cog(None)
        await cog.check_stream()

        cog.bot.fetch_channel.assert_awaited_once_with(CHANNEL_ID)
        assert "Couldn't send the Twitch live notification" in caplog.text
        assert await database.get_state(STATE_KEY) is None

    async def test_twitch_unavailable_then_recovers(self, channel, stream_api, caplog):
        cog = make_notifications_cog(channel)
        stream_api.get_stream.side_effect = [twitch_api.TwitchAPIError("timed out"), dict(LIVE_STREAM)]

        await cog.check_stream()
        await cog.check_stream()

        assert "timed out" in caplog.text
        channel.send.assert_awaited_once()

    async def test_avatar_failure_sends_embed_without_avatar(self, channel, stream_api, caplog):
        stream_api.get_user.side_effect = twitch_api.TwitchAPIError("users endpoint down")

        await make_notifications_cog(channel).check_stream()

        channel.send.assert_awaited_once()
        embed = sent_embed(channel.send)
        assert embed.thumbnail.url is None and embed.author.icon_url is None
        assert embed.title == "Speedrun"
        assert "without it" in caplog.text
        assert await database.get_state(STATE_KEY) == "stream-1"

    async def test_role_ping_doesnt_allow_everyone_or_users(self, channel, stream_api, monkeypatch):
        monkeypatch.setattr(config, "TWITCH_PING_ROLE_ID", 800)
        await make_notifications_cog(channel).check_stream()

        mentions = channel.send.await_args.kwargs["allowed_mentions"]
        assert mentions.everyone is False and mentions.users is False
        assert [role.id for role in mentions.roles] == [800]


@pytest.mark.usefixtures("db")
class TestSaveRetry:
    @pytest.fixture(autouse=True)
    def no_retry_delay(self, monkeypatch):
        monkeypatch.setattr(twitch_notifications_cog, "_SAVE_RETRY_DELAY_SECONDS", 0)

    def flaky_set_state(self, monkeypatch, failures: int) -> AsyncMock:
        """set_state that fails `failures` times, then writes to the real test DB."""
        real_set_state = database.set_state
        remaining = [failures]

        async def set_state(key, value):
            if remaining[0]:
                remaining[0] -= 1
                raise RuntimeError("database is locked")
            await real_set_state(key, value)

        mock = AsyncMock(side_effect=set_state)
        monkeypatch.setattr(database, "set_state", mock)
        return mock

    async def test_one_failed_save_is_retried_and_doesnt_duplicate(self, channel, stream_api, monkeypatch, caplog):
        flaky = self.flaky_set_state(monkeypatch, failures=1)
        cog = make_notifications_cog(channel)

        await cog.check_stream()
        await cog.check_stream()

        channel.send.assert_awaited_once()
        assert await database.get_state(STATE_KEY) == "stream-1"
        assert "retrying once" in caplog.text
        """Stream ID: 1 failure + 1 retry; notification time: 1 call."""
        assert flaky.await_count == 3

    async def test_two_failed_saves_are_logged_not_raised(self, channel, stream_api, monkeypatch, caplog):
        self.flaky_set_state(monkeypatch, failures=2)

        await make_notifications_cog(channel).check_stream()

        assert "Twitch stream check failed; will retry on the next poll" in caplog.text
        assert await database.get_state(STATE_KEY) is None


@pytest.mark.usefixtures("db")
class TestSendFailureLogging:
    async def test_logged_once_then_hourly(self, stream_api, monkeypatch, caplog):
        caplog.set_level(logging.INFO)
        """No started_at, so the stream never becomes "too old" while the fake clock moves."""
        stream_api.get_stream.return_value = dict(LIVE_STREAM, started_at=None)
        channel = MagicMock(spec=discord.TextChannel)
        channel.send = AsyncMock(side_effect=discord.Forbidden(make_http_response(), "Missing Permissions"))
        cog = make_notifications_cog(channel)
        now = fake_clock(monkeypatch, time.time())

        for _ in range(3):
            await cog.check_stream()
            now[0] += 90
        assert caplog.text.count("Couldn't send the Twitch live notification") == 1

        now[0] += 3600
        await cog.check_stream()
        assert caplog.text.count("Couldn't send the Twitch live notification") == 2
        assert "(4 failed attempt(s) so far)" in caplog.text

        channel.send.side_effect = None
        await cog.check_stream()
        assert "sent after 4 failed attempt(s)" in caplog.text
        assert cog._send_failures == 0

    async def test_retries_stop_once_stream_is_too_old(self, stream_api, monkeypatch):
        channel = MagicMock(spec=discord.TextChannel)
        channel.send = AsyncMock(side_effect=discord.Forbidden(make_http_response(), "Missing Permissions"))
        cog = make_notifications_cog(channel)
        now = fake_clock(monkeypatch, time.time())

        await cog.check_stream()
        now[0] += 31 * 60
        await cog.check_stream()
        await cog.check_stream()

        assert channel.send.await_count == 1
        assert await database.get_state(STATE_KEY) == "stream-1"


@pytest.mark.usefixtures("db")
class TestStartupCheck:
    @pytest.fixture
    def cog(self, channel, stream_api, monkeypatch):
        cog = make_notifications_cog(channel)
        monkeypatch.setattr(cog.check_stream, "stop", MagicMock())
        return cog

    async def test_valid_settings_keep_polling(self, cog, caplog):
        await cog.before_check_stream()
        cog.check_stream.stop.assert_not_called()
        assert "Twitch notifications are off" not in caplog.text

    async def test_announcement_channel_is_accepted(self, cog, channel):
        channel.is_news.return_value = True
        await cog.before_check_stream()
        cog.check_stream.stop.assert_not_called()

    async def test_unknown_login_stops_with_one_warning(self, cog, stream_api, caplog):
        stream_api.get_user.return_value = None

        await cog.before_check_stream()

        cog.check_stream.stop.assert_called_once()
        assert caplog.text.count("doesn't exist; check twitch.streamer_login") == 1

    async def test_twitch_unreachable_keeps_polling(self, cog, stream_api, caplog):
        stream_api.get_user.side_effect = twitch_api.TwitchAPIError("timed out")

        await cog.before_check_stream()

        cog.check_stream.stop.assert_not_called()
        assert "Couldn't check Twitch user 'streamer' at startup" in caplog.text

    @pytest.mark.parametrize(
        "channel_type, spec",
        [
            (discord.ChannelType.category, discord.CategoryChannel),
            (discord.ChannelType.voice, discord.VoiceChannel),
            (discord.ChannelType.forum, discord.ForumChannel),
        ],
    )
    async def test_non_text_channel_stops_with_one_warning(self, stream_api, monkeypatch, caplog, channel_type, spec):
        wrong_channel = MagicMock(spec=spec)
        wrong_channel.type = channel_type
        cog = make_notifications_cog(wrong_channel)
        monkeypatch.setattr(cog.check_stream, "stop", MagicMock())

        await cog.before_check_stream()

        cog.check_stream.stop.assert_called_once()
        assert f"is a {channel_type} channel" in caplog.text
        assert caplog.text.count("Twitch notifications are off") == 1

    @pytest.mark.parametrize(
        "error", [discord.NotFound(make_http_response(404, "Not Found"), "Unknown Channel"),
                  discord.Forbidden(make_http_response(), "Missing Access")]
    )
    async def test_missing_channel_stops(self, stream_api, monkeypatch, caplog, error):
        cog = make_notifications_cog(None)
        cog.bot.fetch_channel.side_effect = error
        monkeypatch.setattr(cog.check_stream, "stop", MagicMock())

        await cog.before_check_stream()

        cog.check_stream.stop.assert_called_once()
        assert "doesn't exist or the bot can't see it" in caplog.text

    async def test_discord_server_error_keeps_polling(self, stream_api, monkeypatch):
        cog = make_notifications_cog(None)
        cog.bot.fetch_channel.side_effect = discord.HTTPException(make_http_response(500, "Server Error"), "boom")
        monkeypatch.setattr(cog.check_stream, "stop", MagicMock())

        await cog.before_check_stream()

        cog.check_stream.stop.assert_not_called()

    async def test_bad_settings_stop_the_real_loop_before_any_poll(self, stream_api, caplog):
        """End to end: the loop ends after the startup check and Twitch is never polled."""
        stream_api.get_user.return_value = None
        cog = make_notifications_cog(MagicMock(spec=discord.TextChannel))

        await cog.cog_load()
        for _ in range(200):
            if not cog.check_stream.is_running():
                break
            await asyncio.sleep(0.01)

        assert not cog.check_stream.is_running()
        stream_api.get_stream.assert_not_awaited()
        assert caplog.text.count("Twitch notifications are off") == 1


@pytest.mark.usefixtures("db")
class TestNotificationTimer:
    async def test_interval_from_config_and_no_duplicate_timer(self, monkeypatch, channel, stream_api):
        monkeypatch.setattr(config, "TWITCH_POLL_INTERVAL_SECONDS", 120)
        stream_api.get_stream.return_value = None
        cog = make_notifications_cog(channel)

        await cog.cog_load()
        loop = cog.check_stream
        for _ in range(200):
            if loop.current_loop > 0 or stream_api.get_stream.await_count:
                break
            await asyncio.sleep(0.01)

        assert loop.is_running() and loop.seconds == 120
        stream_api.get_stream.assert_awaited_once()
        with pytest.raises(RuntimeError):
            loop.start()

        await cog.cog_unload()
        await asyncio.sleep(0)
        assert not loop.is_running()

    async def test_not_started_when_misconfigured(self, monkeypatch, channel, caplog):
        caplog.set_level(logging.INFO)
        monkeypatch.setattr(config, "TWITCH_CLIENT_SECRET", None)
        cog = make_notifications_cog(channel)

        await cog.cog_load()

        assert not cog.check_stream.is_running()
        assert "Twitch notifications are off" in caplog.text

    def test_no_reconnect_listeners(self):
        assert twitch_notifications_cog.TwitchNotificationsCog(MagicMock()).get_listeners() == []


class TestStreamAge:
    def test_twitch_format(self):
        age = twitch_notifications_cog.stream_age_seconds({"started_at": started_minutes_ago(10)})
        assert 590 <= age <= 610

    def test_offset_format(self):
        assert twitch_notifications_cog.stream_age_seconds({"started_at": "2000-01-01T00:00:00+00:00"}) > 0

    @pytest.mark.parametrize("started_at", [None, "", "soon", 5])
    def test_invalid(self, started_at):
        assert twitch_notifications_cog.stream_age_seconds({"started_at": started_at}) is None


"""--- Embed ---"""


class TestStreamEmbed:
    def test_full_embed(self):
        embed = build_stream_embed(dict(LIVE_STREAM), {"profile_image_url": "https://img/a.png"})

        assert embed.title == "Speedrun"
        assert embed.url == "https://www.twitch.tv/streamer"
        assert embed.author.name == "Streamer" and embed.author.icon_url == "https://img/a.png"
        assert embed.thumbnail.url == "https://img/a.png"
        assert "{width}" not in embed.image.url and "{height}" not in embed.image.url

    def test_preview_url_has_current_time(self):
        before = int(time.time())
        embed = build_stream_embed(dict(LIVE_STREAM), None)
        after = int(time.time())

        match = re.fullmatch(
            r"https://static-cdn\.jtvnw\.net/previews-ttv/live_user_streamer-1280x720\.jpg\?t=(\d+)", embed.image.url
        )
        assert match and before <= int(match.group(1)) <= after

    def test_preview_url_changes_over_time(self, monkeypatch):
        from utils import stream_embeds

        monkeypatch.setattr(stream_embeds, "time", SimpleNamespace(time=lambda: 1000))
        first = build_stream_embed(dict(LIVE_STREAM), None).image.url
        monkeypatch.setattr(stream_embeds, "time", SimpleNamespace(time=lambda: 1090))
        second = build_stream_embed(dict(LIVE_STREAM), None).image.url

        assert first.endswith("?t=1000") and second.endswith("?t=1090")

    @pytest.mark.parametrize("title", ["", None])
    def test_empty_title(self, title):
        embed = build_stream_embed(dict(LIVE_STREAM, title=title), None)
        assert embed.title == "Live on Twitch"

    @pytest.mark.parametrize("game_name", ["", None])
    def test_missing_category(self, game_name):
        embed = build_stream_embed(dict(LIVE_STREAM, game_name=game_name), None)
        assert embed.fields[0].name == "Category" and embed.fields[0].value == "—"

    def test_missing_category_key(self):
        stream = dict(LIVE_STREAM)
        del stream["game_name"]
        assert build_stream_embed(stream, None).fields[0].value == "—"

    def test_missing_thumbnail_and_avatar(self):
        embed = build_stream_embed(dict(LIVE_STREAM, thumbnail_url=""), {"profile_image_url": ""})
        assert embed.image.url is None
        assert embed.thumbnail.url is None
        assert embed.author.icon_url is None

    def test_long_title_fits_embed_limit(self):
        """Twitch titles are at most 140 characters, well under Discord's 256."""
        embed = build_stream_embed(dict(LIVE_STREAM, title="x" * 140), None)
        assert len(embed.title) == 140

    def test_embed_is_valid_for_discord(self):
        embed = build_stream_embed(dict(LIVE_STREAM), {"profile_image_url": "https://img/a.png"})
        assert len(embed) <= 6000
        assert embed.to_dict()["url"] == "https://www.twitch.tv/streamer"

    def test_localized_display_name_uses_login_for_link(self):
        embed = build_stream_embed(dict(LIVE_STREAM, user_name="ストリーマー"), None)
        assert embed.url == "https://www.twitch.tv/streamer"
        assert "ストリーマー" in embed.description
