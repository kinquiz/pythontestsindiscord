"""FastAPI dependencies: auth guards, bot access and a stand-in moderator for dashboard actions."""
from fastapi import HTTPException, Request, status

from web.auth import current_user


def get_bot(request: Request):
    """The running bot instance stored on app.state."""
    return request.app.state.bot


class AuthRedirect(Exception):
    """Raised by require_login; web/app.py turns it into a redirect to /login."""


async def require_login(request: Request) -> str:
    """Page guard: returns the logged-in user or redirects to /login."""
    user = current_user(request)
    if user is None:
        raise AuthRedirect()
    return user


async def require_login_api(request: Request) -> str:
    """API guard: like require_login, but responds with JSON 401 instead of a redirect."""
    user = current_user(request)
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    return user


class DashboardActor:
    """User-like object (id, mention, str) representing the dashboard operator as `moderator`."""

    def __init__(self, username: str):
        self.id = "web-dashboard"
        self.mention = f"🖥️ Dashboard ({username})"

    def __str__(self) -> str:
        return self.mention
