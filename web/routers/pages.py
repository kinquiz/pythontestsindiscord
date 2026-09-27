"""HTML routes: login/logout and page shells (data is loaded client-side from /api/* by dashboard.js)."""
from fastapi import APIRouter, Depends, Form, Request, status
from fastapi.responses import RedirectResponse

from web import auth
from web.deps import require_login
from web.templating import templates

router = APIRouter()


@router.get("/login")
async def login_page(request: Request):
    if auth.current_user(request) is not None:
        return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    return templates.TemplateResponse(request, "login.html", {"error": None})


@router.post("/login")
async def login_submit(request: Request, username: str = Form(...), password: str = Form(...)):
    """Logs in with rate limiting: 429 when limited, 401 on bad credentials, redirect to / on success."""
    client_ip = request.client.host if request.client else "unknown"

    if auth.is_rate_limited(client_ip):
        return templates.TemplateResponse(
            request,
            "login.html",
            {"error": "Too many failed attempts. Try again in a few minutes."},
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        )

    if not auth.verify_credentials(username, password):
        auth.record_failed_login(client_ip)
        return templates.TemplateResponse(
            request,
            "login.html",
            {"error": "Invalid username or password."},
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    auth.clear_failed_logins(client_ip)
    auth.login(request, username)
    return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/logout")
async def logout(request: Request):
    auth.logout(request)
    return RedirectResponse(url="/login", status_code=status.HTTP_303_SEE_OTHER)


def _page(name: str, active: str):
    """Creates a login-protected handler that renders template `name` with `active` sidebar item."""
    async def handler(request: Request, user: str = Depends(require_login)):
        return templates.TemplateResponse(request, name, {"user": user, "active": active})

    return handler


router.add_api_route("/", _page("overview.html", "overview"), methods=["GET"])
router.add_api_route("/overview", _page("overview.html", "overview"), methods=["GET"])
router.add_api_route("/servers", _page("servers.html", "servers"), methods=["GET"])
router.add_api_route("/messages", _page("messages.html", "messages"), methods=["GET"])
router.add_api_route("/moderation", _page("moderation.html", "moderation"), methods=["GET"])
router.add_api_route("/settings", _page("settings.html", "settings"), methods=["GET"])
router.add_api_route("/users", _page("users.html", "users"), methods=["GET"])
