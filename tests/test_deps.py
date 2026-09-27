from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from web.deps import AuthRedirect, DashboardActor, get_bot, require_login, require_login_api


def make_request(session=None, bot=None):
    app = SimpleNamespace(state=SimpleNamespace(bot=bot))
    return SimpleNamespace(session=session or {}, app=app)


def test_get_bot_returns_app_state_bot():
    bot = object()
    assert get_bot(make_request(bot=bot)) is bot


async def test_require_login_returns_user():
    assert await require_login(make_request({"user": "admin"})) == "admin"


async def test_require_login_redirects_anonymous():
    with pytest.raises(AuthRedirect):
        await require_login(make_request())


async def test_require_login_api_returns_user():
    assert await require_login_api(make_request({"user": "admin"})) == "admin"


async def test_require_login_api_rejects_anonymous_with_401():
    with pytest.raises(HTTPException) as exc_info:
        await require_login_api(make_request())
    assert exc_info.value.status_code == 401


def test_dashboard_actor_looks_like_a_user():
    actor = DashboardActor("admin")

    assert actor.id == "web-dashboard"
    assert "admin" in actor.mention
    assert str(actor) == actor.mention
