from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from cogs import moderation_cog
from tests.helpers import make_http_response, make_interaction, make_member, sent_embed


@pytest.fixture
def cog():
    return moderation_cog.ModerationCog(MagicMock())


@pytest.fixture
def log_action_mock(monkeypatch):
    mock = AsyncMock()
    monkeypatch.setattr(moderation_cog, "log_action", mock)
    return mock


@pytest.fixture
def allow_moderation(monkeypatch):
    monkeypatch.setattr(moderation_cog, "can_moderate", lambda actor, target: True)


@pytest.fixture
def db_mocks(monkeypatch):
    monkeypatch.setattr(moderation_cog.database, "add_warning", AsyncMock(return_value=7))
    monkeypatch.setattr(moderation_cog.database, "get_warnings", AsyncMock(return_value=[]))
    return moderation_cog.database


def make_target():
    target = make_member(2)

    async def timeout(delta, reason=None):
        target.timed_out_until = datetime.now(timezone.utc) + delta if delta else None

    target.timeout.side_effect = timeout
    return target


class TestMute:
    async def test_mutes_for_given_duration(self, cog, log_action_mock, allow_moderation):
        interaction, target = make_interaction(), make_target()

        await cog.mute.callback(cog, interaction, target, "1h", "spam")

        assert target.timeout.await_args.args[0] == timedelta(hours=1)
        assert sent_embed(interaction.response.send_message).title == "✅ Member Muted"
        assert log_action_mock.await_args.kwargs["extra"] == {"Duration": "1h"}

    async def test_invalid_duration(self, cog, log_action_mock, allow_moderation):
        interaction, target = make_interaction(), make_target()

        await cog.mute.callback(cog, interaction, target, "forever", None)

        target.timeout.assert_not_awaited()
        assert sent_embed(interaction.response.send_message).title == "❌ Invalid Duration"

    @pytest.mark.parametrize("duration, allowed", [("28d", True), ("29d", False)])
    async def test_max_duration_is_28_days(self, cog, log_action_mock, allow_moderation, duration, allowed):
        target = make_target()
        await cog.mute.callback(cog, make_interaction(), target, duration, None)
        assert target.timeout.await_count == (1 if allowed else 0)

    async def test_refuses_equal_or_higher_role(self, cog, log_action_mock, monkeypatch):
        monkeypatch.setattr(moderation_cog, "can_moderate", lambda actor, target: False)
        target = make_target()

        await cog.mute.callback(cog, make_interaction(), target, "10m", None)

        target.timeout.assert_not_awaited()


class TestUnmute:
    async def test_not_muted(self, cog, log_action_mock):
        interaction, target = make_interaction(), make_target()

        await cog.unmute.callback(cog, interaction, target)

        target.timeout.assert_not_awaited()
        assert sent_embed(interaction.response.send_message).title == "❌ Not Muted"

    async def test_removes_timeout(self, cog, log_action_mock):
        target = make_target()
        target.timed_out_until = datetime.now(timezone.utc)

        await cog.unmute.callback(cog, make_interaction(), target)

        assert target.timeout.await_args.args[0] is None
        assert log_action_mock.await_args.args[1] == "Unmute"


class TestWarn:
    async def test_stores_warning_logs_without_persisting_and_dms(self, cog, log_action_mock, allow_moderation, db_mocks):
        interaction, target = make_interaction(), make_member(2)

        await cog.warn.callback(cog, interaction, target, None)

        db_mocks.add_warning.assert_awaited_once_with(interaction.guild.id, 2, interaction.user.id, "No reason provided")
        assert "(#7)" in sent_embed(interaction.response.send_message).description
        assert log_action_mock.await_args.kwargs["persist"] is False
        target.send.assert_awaited_once()

    async def test_closed_dms_are_ignored(self, cog, log_action_mock, allow_moderation, db_mocks):
        target = make_member(2)
        target.send.side_effect = discord.Forbidden(make_http_response(), "Cannot send messages to this user")

        await cog.warn.callback(cog, make_interaction(), target, "rude")

        db_mocks.add_warning.assert_awaited_once()

    async def test_refuses_equal_or_higher_role(self, cog, log_action_mock, db_mocks, monkeypatch):
        monkeypatch.setattr(moderation_cog, "can_moderate", lambda actor, target: False)

        await cog.warn.callback(cog, make_interaction(), make_member(2), "rude")

        db_mocks.add_warning.assert_not_awaited()


class TestWarnings:
    async def test_no_warnings(self, cog, db_mocks):
        interaction = make_interaction()

        await cog.warnings.callback(cog, interaction, make_member(2))

        assert sent_embed(interaction.response.send_message).title == "✅ No Warnings"

    async def test_lists_at_most_ten(self, cog, db_mocks):
        db_mocks.get_warnings.return_value = [
            {"id": i, "reason": f"r{i}", "timestamp": 1_700_000_000, "moderator_id": 1} for i in range(15)
        ]
        interaction = make_interaction()

        await cog.warnings.callback(cog, interaction, make_member(2))

        embed = sent_embed(interaction.response.send_message)
        assert embed.title.startswith("⚠️ Warnings for")
        assert len(embed.description.splitlines()) == 10
