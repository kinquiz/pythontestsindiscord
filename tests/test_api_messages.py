from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

import database
from web.routers import api_messages
from tests.helpers import make_guild, make_http_response

RECORD = {
    "message_id": 1,
    "guild_id": 100,
    "channel_id": 500,
    "author_id": 42,
    "content": "hello",
    "attachments": [],
    "created_at": 1_700_000_000,
    "edited_at": None,
    "deleted_at": 1_700_000_100,
}


@pytest.fixture
def db_mocks(monkeypatch):
    mocks = {
        "count_messages_filtered": AsyncMock(return_value=3),
        "search_messages": AsyncMock(return_value=[RECORD]),
        "get_message": AsyncMock(return_value=dict(RECORD)),
        "get_edit_history": AsyncMock(return_value=[{"old_content": "hi"}]),
    }
    for name, mock in mocks.items():
        monkeypatch.setattr(database, name, mock)
    return mocks


@pytest.fixture
def log_action_mock(monkeypatch):
    mock = AsyncMock()
    monkeypatch.setattr(api_messages, "log_action", mock)
    return mock


class TestToTs:
    def test_date_is_treated_as_utc(self):
        assert api_messages._to_ts("2024-01-01") == 1704067200

    def test_datetime(self):
        assert api_messages._to_ts("2024-01-01T00:01:00") == 1704067260

    def test_offset_datetime_is_converted_to_utc(self):
        assert api_messages._to_ts("2024-01-01T00:00:00+02:00") == 1704060000

    def test_date_only_end_includes_the_full_day(self):
        assert api_messages._to_ts("2024-01-01", end_of_day=True) == 1704153599

    @pytest.mark.parametrize("value", [None, "", "yesterday"])
    def test_empty_or_invalid(self, value):
        assert api_messages._to_ts(value) is None


class TestListMessages:
    def test_passes_filters_and_paginates(self, api_client, db_mocks):
        response = api_client.get(
            "/api/messages",
            params={"guild_id": 100, "q": "hi", "deleted_only": "true", "start_date": "2024-01-01", "page": 3, "page_size": 10},
        )

        assert response.status_code == 200
        assert response.json()["total"] == 3
        assert response.json()["page"] == 3
        kwargs = db_mocks["search_messages"].await_args.kwargs
        assert kwargs["guild_id"] == 100
        assert kwargs["query_text"] == "hi"
        assert kwargs["deleted_only"] is True
        assert kwargs["start_ts"] == 1704067200
        assert kwargs["end_ts"] is None
        assert (kwargs["limit"], kwargs["offset"]) == (10, 20)

    @pytest.mark.parametrize("page, page_size, expected", [(0, 0, (1, 1)), (-5, 1000, (1, 100))])
    def test_clamps_paging(self, api_client, db_mocks, page, page_size, expected):
        body = api_client.get("/api/messages", params={"page": page, "page_size": page_size}).json()
        assert (body["page"], body["page_size"]) == expected


class TestMessageDetail:
    def test_includes_edit_history(self, api_client, db_mocks):
        body = api_client.get("/api/messages/1").json()
        assert body["content"] == "hello"
        assert body["edit_history"] == [{"old_content": "hi"}]

    def test_not_found(self, api_client, db_mocks):
        db_mocks["get_message"].return_value = None
        assert api_client.get("/api/messages/1").status_code == 404


class TestRestoreMessage:
    @pytest.fixture
    def channel(self, fake_bot):
        channel = MagicMock()
        channel.name = "general"
        channel.guild = make_guild()
        channel.send = AsyncMock()
        fake_bot.get_channel.return_value = channel
        return channel

    def test_reposts_and_logs(self, api_client, db_mocks, channel, log_action_mock):
        response = api_client.post("/api/messages/1/restore")

        assert response.status_code == 200
        assert response.json() == {"restored": True, "channel_id": "500"}
        channel.send.assert_awaited_once()
        assert log_action_mock.await_args.kwargs["target_id"] == 42

    def test_message_not_found(self, api_client, db_mocks):
        db_mocks["get_message"].return_value = None
        assert api_client.post("/api/messages/1/restore").status_code == 404

    def test_channel_not_visible(self, api_client, db_mocks):
        response = api_client.post("/api/messages/1/restore")
        assert response.status_code == 404
        assert "channel" in response.json()["detail"]

    @pytest.mark.parametrize(
        "error, status",
        [
            (discord.Forbidden(make_http_response(403, "Forbidden"), "no perms"), 403),
            (discord.HTTPException(make_http_response(500, "Server Error"), "boom"), 502),
            (OSError("file vanished"), 502),
        ],
    )
    def test_send_errors(self, api_client, db_mocks, channel, log_action_mock, error, status):
        channel.send.side_effect = error
        assert api_client.post("/api/messages/1/restore").status_code == status
        log_action_mock.assert_not_awaited()

    def test_channel_without_guild_skips_mod_log(self, api_client, db_mocks, channel, log_action_mock):
        channel.guild = None
        assert api_client.post("/api/messages/1/restore").status_code == 200
        log_action_mock.assert_not_awaited()
