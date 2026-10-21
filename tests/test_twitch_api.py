from unittest.mock import AsyncMock

import pytest

import config
import twitch_api


@pytest.fixture(autouse=True)
def twitch_config(monkeypatch):
    monkeypatch.setattr(config, "TWITCH_CLIENT_ID", "client-id")
    monkeypatch.setattr(config, "TWITCH_CLIENT_SECRET", "client-secret")
    monkeypatch.setattr(twitch_api, "_access_token", None)
    monkeypatch.setattr(twitch_api, "_token_expires_at", 0.0)
    monkeypatch.setattr(twitch_api, "_broadcaster_ids", {})


def token_response(token="token-1", expires_in=3600):
    return 200, {"access_token": token, "expires_in": expires_in}


def mock_send(monkeypatch, *responses):
    send = AsyncMock(side_effect=list(responses))
    monkeypatch.setattr(twitch_api, "_send", send)
    return send


def auth_header(call):
    return call.kwargs["headers"]["Authorization"]


class TestToken:
    async def test_missing_credentials(self, monkeypatch):
        monkeypatch.setattr(config, "TWITCH_CLIENT_SECRET", None)
        assert not twitch_api.is_configured()
        with pytest.raises(twitch_api.TwitchAPIError):
            await twitch_api.get_app_token()

    async def test_cached_until_expiry(self, monkeypatch):
        send = mock_send(monkeypatch, token_response("token-1"), token_response("token-2"))

        assert await twitch_api.get_app_token() == "token-1"
        assert await twitch_api.get_app_token() == "token-1"
        assert send.await_count == 1

        monkeypatch.setattr(twitch_api, "_token_expires_at", 0.0)
        assert await twitch_api.get_app_token() == "token-2"

    async def test_expiry_margin(self, monkeypatch):
        """A token that expires within the margin is treated as expired right away."""
        mock_send(monkeypatch, token_response("short", expires_in=30), token_response("fresh"))

        assert await twitch_api.get_app_token() == "short"
        assert await twitch_api.get_app_token() == "fresh"

    async def test_failed_token_request(self, monkeypatch):
        mock_send(monkeypatch, (400, {"message": "invalid client secret"}))
        with pytest.raises(twitch_api.TwitchAPIError, match="invalid client secret"):
            await twitch_api.get_app_token()


class TestHelix:
    async def test_401_refreshes_token_and_retries_once(self, monkeypatch):
        send = mock_send(
            monkeypatch,
            token_response("old"),
            (401, {"message": "Invalid OAuth token"}),
            token_response("new"),
            (200, {"total": 55, "data": []}),
        )

        assert await twitch_api.get_follower_count("123") == 55
        assert auth_header(send.await_args_list[1]) == "Bearer old"
        assert auth_header(send.await_args_list[3]) == "Bearer new"

    async def test_second_401_raises(self, monkeypatch):
        mock_send(
            monkeypatch,
            token_response("old"),
            (401, {}),
            token_response("new"),
            (401, {"message": "still invalid"}),
        )
        with pytest.raises(twitch_api.TwitchAPIError, match="401"):
            await twitch_api.get_follower_count("123")

    async def test_error_status_raises(self, monkeypatch):
        mock_send(monkeypatch, token_response(), (500, {"message": "oops"}))
        with pytest.raises(twitch_api.TwitchAPIError, match="500"):
            await twitch_api.get_stream("streamer")

    async def test_follower_count_without_total(self, monkeypatch):
        mock_send(monkeypatch, token_response(), (200, {"data": []}))
        with pytest.raises(twitch_api.TwitchAPIError):
            await twitch_api.get_follower_count("123")

    async def test_follower_count_sends_broadcaster_id(self, monkeypatch):
        send = mock_send(monkeypatch, token_response(), (200, {"total": 7, "data": []}))

        assert await twitch_api.get_follower_count("123") == 7
        assert send.await_args.kwargs["params"] == {"broadcaster_id": "123"}

    async def test_get_stream_offline_and_live(self, monkeypatch):
        mock_send(monkeypatch, token_response(), (200, {"data": []}), (200, {"data": [{"id": "9", "type": "live"}]}))

        assert await twitch_api.get_stream("streamer") is None
        assert (await twitch_api.get_stream("streamer"))["id"] == "9"


class TestBroadcasterId:
    async def test_cached_per_login(self, monkeypatch):
        send = mock_send(monkeypatch, token_response(), (200, {"data": [{"id": "42", "login": "streamer"}]}))

        assert await twitch_api.get_broadcaster_id("streamer") == "42"
        assert await twitch_api.get_broadcaster_id("streamer") == "42"
        assert send.await_count == 2

    async def test_unknown_login(self, monkeypatch):
        mock_send(monkeypatch, token_response(), (200, {"data": []}))
        with pytest.raises(twitch_api.TwitchAPIError, match="not found"):
            await twitch_api.get_broadcaster_id("nobody")
