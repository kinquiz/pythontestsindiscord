import pytest

import database

pytestmark = pytest.mark.usefixtures("db")

GUILD, OTHER_GUILD = 1, 2


async def log(message_id, author_id=10, channel_id=100, guild_id=GUILD, content="hi", attachments=None, created_at=1000):
    await database.log_message(
        message_id=message_id,
        guild_id=guild_id,
        channel_id=channel_id,
        author_id=author_id,
        content=content,
        attachments=attachments or [],
        created_at=created_at,
    )


def test_chunked():
    assert list(database._chunked([1, 2, 3, 4, 5], size=2)) == [[1, 2], [3, 4], [5]]
    assert list(database._chunked([], size=2)) == []


async def test_init_db_is_idempotent_and_sets_ready():
    await database.init_db()
    assert database.ready.is_set()


class TestWarnings:
    async def test_add_and_get(self):
        first = await database.add_warning(GUILD, 5, 9, "spam")
        second = await database.add_warning(GUILD, 5, 9, "flood")

        warnings = await database.get_warnings(GUILD, 5)

        assert {w["id"] for w in warnings} == {first, second}
        assert warnings[0]["moderator_id"] == 9

    async def test_get_warnings_is_scoped_to_guild_and_user(self):
        await database.add_warning(GUILD, 5, 9, "a")
        await database.add_warning(OTHER_GUILD, 5, 9, "b")
        await database.add_warning(GUILD, 6, 9, "c")

        assert [w["reason"] for w in await database.get_warnings(GUILD, 5)] == ["a"]

    async def test_get_and_delete_single_warning(self):
        warning_id = await database.add_warning(GUILD, 5, 9, "spam")

        assert (await database.get_warning(warning_id))["reason"] == "spam"
        assert await database.delete_warning(warning_id) is True
        assert await database.get_warning(warning_id) is None
        assert await database.delete_warning(warning_id) is False

    async def test_clear_warnings(self):
        await database.add_warning(GUILD, 5, 9, "a")
        await database.add_warning(GUILD, 5, 9, "b")

        assert await database.clear_warnings(GUILD, 5) == 2
        assert await database.clear_warnings(GUILD, 5) == 0

    async def test_search_and_count_with_filters_and_paging(self):
        for i in range(5):
            await database.add_warning(GUILD, 5, 9, f"w{i}")
        await database.add_warning(GUILD, 6, 8, "other")

        assert await database.count_warnings() == 6
        assert await database.count_warnings(guild_id=GUILD) == 6
        assert await database.count_warnings(user_id=5) == 5
        assert await database.count_warnings(moderator_id=8) == 1
        assert [w["reason"] for w in await database.search_warnings(moderator_id=8)] == ["other"]
        assert len(await database.search_warnings(guild_id=GUILD, limit=2)) == 2
        assert len(await database.search_warnings(user_id=5, limit=10, offset=4)) == 1
        assert await database.search_warnings(guild_id=OTHER_GUILD) == []


class TestMessages:
    async def test_log_and_get_decodes_attachments(self):
        await log(1, attachments=[{"filename": "a.png", "path": None}])

        message = await database.get_message(1)

        assert message["content"] == "hi"
        assert message["attachments"] == [{"filename": "a.png", "path": None}]
        assert message["edited_at"] is None
        assert message["deleted_at"] is None

    async def test_get_unknown_message(self):
        assert await database.get_message(404) is None

    async def test_duplicate_log_does_not_overwrite(self):
        await log(1, content="original")
        await database.mark_deleted(1, 2000)
        await log(1, content="redelivered")

        message = await database.get_message(1)
        assert message["content"] == "original"
        assert message["deleted_at"] == 2000

    async def test_record_edit_updates_content_and_history(self):
        await log(1, content="v1")

        assert await database.record_edit(1, "v1", "v2", 1100) is True
        assert await database.record_edit(1, "v2", "v3", 1200) is True

        message = await database.get_message(1)
        assert message["content"] == "v3"
        assert message["edited_at"] == 1200
        history = await database.get_edit_history(1)
        assert [h["old_content"] for h in history] == ["v1", "v2"]

    async def test_record_edit_for_unknown_message(self):
        assert await database.record_edit(404, "a", "b", 1) is False
        assert await database.get_edit_history(404) == []

    async def test_mark_deleted(self):
        await log(1)
        assert await database.mark_deleted(1, 5000) is True
        assert await database.mark_deleted(404, 5000) is False

    async def test_mark_deleted_bulk(self):
        await log(1)
        await log(2)
        await log(3)

        await database.mark_deleted_bulk([1, 3, 404], 5000)

        assert (await database.get_message(1))["deleted_at"] == 5000
        assert (await database.get_message(2))["deleted_at"] is None
        assert (await database.get_message(3))["deleted_at"] == 5000

    async def test_last_deleted_message_per_channel(self):
        await log(1, channel_id=100)
        await log(2, channel_id=100)
        await log(3, channel_id=200)
        await database.mark_deleted(1, 3000)
        await database.mark_deleted(2, 2000)
        await database.mark_deleted(3, 9000)

        assert (await database.get_last_deleted_message(100))["message_id"] == 1
        assert await database.get_last_deleted_message(300) is None

    async def test_purge_older_than(self):
        await log(1, created_at=100, attachments=[{"path": "/tmp/a"}])
        await log(2, created_at=5000)
        await database.record_edit(1, "hi", "edited", 150)

        purged = await database.purge_older_than(1000)

        assert purged == [{"message_id": 1, "attachments": [{"path": "/tmp/a"}]}]
        assert await database.get_message(1) is None
        assert await database.get_edit_history(1) == []
        assert await database.get_message(2) is not None

    async def test_purge_older_than_with_nothing_to_purge(self):
        assert await database.purge_older_than(1000) == []

    async def test_purge_handles_more_rows_than_sqlite_variable_limit(self):
        for message_id in range(database._SQLITE_MAX_VARIABLES + 5):
            await log(message_id, created_at=1)

        purged = await database.purge_older_than(1000)

        assert len(purged) == database._SQLITE_MAX_VARIABLES + 5
        assert await database.count_messages() == 0

    async def test_purge_user_messages_is_scoped(self):
        await log(1, author_id=10, guild_id=GUILD)
        await log(2, author_id=10, guild_id=OTHER_GUILD)
        await log(3, author_id=11, guild_id=GUILD)

        purged = await database.purge_user_messages(GUILD, 10)

        assert [p["message_id"] for p in purged] == [1]
        assert await database.count_messages() == 2
        assert await database.purge_user_messages(GUILD, 10) == []

    async def test_count_messages(self):
        await log(1, guild_id=GUILD)
        await log(2, guild_id=OTHER_GUILD)

        assert await database.count_messages() == 2
        assert await database.count_messages(GUILD) == 1


class TestSearchMessages:
    @pytest.fixture(autouse=True)
    async def seed(self, db):
        await log(1, author_id=10, channel_id=100, content="hello world", created_at=1000)
        await log(2, author_id=11, channel_id=100, content="goodbye", created_at=2000)
        await log(3, author_id=10, channel_id=200, content="Hello again", created_at=3000)
        await log(4, author_id=12, channel_id=300, guild_id=OTHER_GUILD, content="hello elsewhere", created_at=4000)
        await database.mark_deleted(2, 2500)

    @pytest.mark.parametrize(
        "filters, expected_ids",
        [
            ({}, [4, 3, 2, 1]),
            ({"guild_id": GUILD}, [3, 2, 1]),
            ({"channel_id": 100}, [2, 1]),
            ({"author_id": 10}, [3, 1]),
            ({"query_text": "hello", "guild_id": GUILD}, [3, 1]),
            ({"deleted_only": True}, [2]),
            ({"start_ts": 2000, "end_ts": 3000}, [3, 2]),
            ({"query_text": ""}, [4, 3, 2, 1]),
            ({"query_text": "missing"}, []),
        ],
    )
    async def test_filters(self, filters, expected_ids):
        items = await database.search_messages(**filters)

        assert [m["message_id"] for m in items] == expected_ids
        assert await database.count_messages_filtered(**filters) == len(expected_ids)

    async def test_pagination(self):
        page = await database.search_messages(limit=2, offset=1)
        assert [m["message_id"] for m in page] == [3, 2]


class TestLoggedUsers:
    @pytest.fixture(autouse=True)
    async def seed(self, db):
        await log(1, author_id=10, created_at=100)
        await log(2, author_id=11, created_at=200)
        await log(3, author_id=11, created_at=300)
        await log(4, author_id=12, guild_id=OTHER_GUILD)

    async def test_most_active_first(self):
        users = await database.list_logged_users(GUILD)

        assert [(u["author_id"], u["message_count"], u["last_seen"]) for u in users] == [(11, 2, 300), (10, 1, 100)]
        assert await database.count_logged_users(GUILD) == 2

    async def test_numeric_search_filters_by_id(self):
        users = await database.list_logged_users(GUILD, search=" 10 ")
        assert [u["author_id"] for u in users] == [10]
        assert await database.count_logged_users(GUILD, search="10") == 1

    async def test_non_numeric_search_is_ignored(self):
        assert len(await database.list_logged_users(GUILD, search="alice")) == 2

    async def test_pagination(self):
        assert [u["author_id"] for u in await database.list_logged_users(GUILD, limit=1, offset=1)] == [10]


class TestModActions:
    async def test_log_search_and_count(self):
        await database.log_mod_action(GUILD, "Kick", "1", 5, "spam", 100)
        await database.log_mod_action(GUILD, "Ban", "web-dashboard", 6, None, 200)
        await database.log_mod_action(OTHER_GUILD, "Kick", "1", 7, None, 300)

        assert [a["timestamp"] for a in await database.search_mod_actions()] == [300, 200, 100]
        assert [a["target_id"] for a in await database.search_mod_actions(guild_id=GUILD, action="Kick")] == [5]
        assert [a["action"] for a in await database.search_mod_actions(target_id=7)] == ["Kick"]
        assert len(await database.search_mod_actions(limit=1, offset=2)) == 1
        assert await database.count_mod_actions(guild_id=GUILD) == 2
        assert await database.count_mod_actions(action="Kick") == 2
        assert await database.count_mod_actions(target_id=6) == 1

        dashboard_actions = await database.search_mod_actions(moderator_id="web-dashboard")
        assert [a["action"] for a in dashboard_actions] == ["Ban"]

    async def test_numeric_moderator_id_matches_text_column(self):
        await database.log_mod_action(GUILD, "Kick", "1", 5, None, 100)
        assert await database.count_mod_actions(moderator_id=1) == 1
        assert len(await database.search_mod_actions(moderator_id=1)) == 1

    async def test_log_returns_increasing_ids(self):
        first = await database.log_mod_action(GUILD, "Kick", "1", None, None, 1)
        second = await database.log_mod_action(GUILD, "Kick", "1", None, None, 2)
        assert second > first


class TestBotState:
    async def test_missing_key_is_none(self):
        assert await database.get_state("nothing") is None

    async def test_set_then_overwrite(self):
        await database.set_state("twitch_last_stream_id:streamer", "111")
        await database.set_state("twitch_last_stream_id:streamer", "222")
        assert await database.get_state("twitch_last_stream_id:streamer") == "222"
