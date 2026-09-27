from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import config
from discord import app_commands
from utils.checks import ADMIN_ONLY_COMMANDS, AdminRoleRequired, can_moderate, is_admin
from tests.helpers import make_guild, make_member


class TestCanModerate:
    def setup_method(self):
        self.guild = make_guild(owner_id=1)

    def test_nobody_can_moderate_the_owner(self):
        actor = make_member(2, guild=self.guild, top_role=100)
        owner = make_member(1, guild=self.guild, top_role=0)
        assert can_moderate(actor, owner) is False

    def test_owner_can_moderate_anyone(self):
        owner = make_member(1, guild=self.guild, top_role=0)
        target = make_member(2, guild=self.guild, top_role=100)
        assert can_moderate(owner, target) is True

    def test_higher_role_can_moderate_lower(self):
        actor = make_member(2, guild=self.guild, top_role=5)
        target = make_member(3, guild=self.guild, top_role=4)
        assert can_moderate(actor, target) is True

    @pytest.mark.parametrize("target_role", [5, 6])
    def test_equal_or_higher_role_cannot_be_moderated(self, target_role):
        actor = make_member(2, guild=self.guild, top_role=5)
        target = make_member(3, guild=self.guild, top_role=target_role)
        assert can_moderate(actor, target) is False


class TestIsAdmin:
    ADMIN_ROLE = 777

    @pytest.fixture(autouse=True)
    def admin_role(self, monkeypatch):
        monkeypatch.setattr(config, "ADMIN_ROLE_ID", self.ADMIN_ROLE)

    def _interaction(self, member, guild):
        return SimpleNamespace(guild=guild, user=member)

    def test_no_guild(self):
        assert is_admin(SimpleNamespace(guild=None, user=make_member())) is False

    def test_non_member_user(self):
        assert is_admin(SimpleNamespace(guild=make_guild(), user=MagicMock())) is False

    def test_owner(self):
        guild = make_guild(owner_id=5)
        assert is_admin(self._interaction(make_member(5, guild=guild), guild)) is True

    def test_administrator_permission(self):
        guild = make_guild()
        assert is_admin(self._interaction(make_member(2, guild=guild, administrator=True), guild)) is True

    def test_admin_role(self):
        guild = make_guild()
        member = make_member(2, guild=guild, roles=[SimpleNamespace(id=1), SimpleNamespace(id=self.ADMIN_ROLE)])
        assert is_admin(self._interaction(member, guild)) is True

    def test_regular_member(self):
        guild = make_guild()
        member = make_member(2, guild=guild, roles=[SimpleNamespace(id=1)])
        assert is_admin(self._interaction(member, guild)) is False

    def test_role_check_disabled_when_admin_role_not_configured(self, monkeypatch):
        monkeypatch.setattr(config, "ADMIN_ROLE_ID", None)
        guild = make_guild()
        member = make_member(2, guild=guild, roles=[SimpleNamespace(id=None)])
        assert is_admin(self._interaction(member, guild)) is False


def test_admin_role_required_is_a_check_failure():
    error = AdminRoleRequired("ban")
    assert isinstance(error, app_commands.CheckFailure)
    assert error.command_name == "ban"
    assert "/ban" in str(error)


def test_warnings_command_is_not_admin_only():
    assert "warnings" not in ADMIN_ONLY_COMMANDS
    assert {"kick", "ban", "purge-user-logs"} <= ADMIN_ONLY_COMMANDS
