"""FastAPI app factory for the dashboard; uses the shared bot instance and database, runs in the bot's event loop."""
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

import config
from web.deps import AuthRedirect
from web.ip_allowlist import IPAllowlistMiddleware
from web.routers import api_config, api_guilds, api_messages, api_moderation, api_stats, api_users, pages

WEB_DIR = Path(__file__).resolve().parent

SESSION_COOKIE_NAME = "dashboard_session"
SESSION_MAX_AGE_SECONDS = 12 * 3600


def create_app(bot) -> FastAPI:
    """Builds the dashboard app: sessions, IP allowlist, static files and routers.
    Docs routes are disabled since they aren't behind the auth dependency."""
    app = FastAPI(title="Discord Bot Dashboard", docs_url=None, redoc_url=None)
    app.state.bot = bot

    """Strict same-site cookie; plain HTTP by default (put a TLS proxy in front for remote access)."""
    app.add_middleware(
        SessionMiddleware,
        secret_key=config.DASHBOARD_SECRET_KEY,
        session_cookie=SESSION_COOKIE_NAME,
        max_age=SESSION_MAX_AGE_SECONDS,
        same_site="strict",
        https_only=False,
    )

    """Added last so it's the outermost layer and rejects IPs before anything else runs."""
    app.add_middleware(IPAllowlistMiddleware, allowed_networks=config.ALLOWED_IP_NETWORKS)

    @app.exception_handler(AuthRedirect)
    async def _auth_redirect_handler(request: Request, exc: AuthRedirect):
        return RedirectResponse(url="/login", status_code=302)

    app.mount("/static", StaticFiles(directory=str(WEB_DIR / "static")), name="static")

    app.include_router(pages.router)
    app.include_router(api_stats.router, prefix="/api")
    app.include_router(api_guilds.router, prefix="/api")
    app.include_router(api_messages.router, prefix="/api")
    app.include_router(api_moderation.router, prefix="/api")
    app.include_router(api_users.router, prefix="/api")
    app.include_router(api_config.router, prefix="/api")

    return app
