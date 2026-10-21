"""
Twitch Helix client shared by the stats channels and live notification Cogs.

Uses an app access token (client credentials flow): cached until shortly before
it expires and refreshed automatically on expiry or a 401 response.
"""
import asyncio
import logging
import time

import aiohttp

import config

logger = logging.getLogger("bot.twitch")

TOKEN_URL = "https://id.twitch.tv/oauth2/token"
HELIX_URL = "https://api.twitch.tv/helix"

"""Refresh the token this many seconds before Twitch says it expires."""
_TOKEN_EXPIRY_MARGIN_SECONDS = 60
_REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=10)

_access_token: str | None = None
_token_expires_at: float = 0.0
"""Serializes token fetches so concurrent callers don't each request a new one."""
_token_lock = asyncio.Lock()

"""Login -> broadcaster ID; a login's ID doesn't change, so it's cached until restart."""
_broadcaster_ids: dict[str, str] = {}


class TwitchAPIError(Exception):
    """Missing credentials, a network error or a non-2xx response from Twitch."""


def is_configured() -> bool:
    """True if TWITCH_CLIENT_ID and TWITCH_CLIENT_SECRET are both set in .env."""
    return bool(config.TWITCH_CLIENT_ID and config.TWITCH_CLIENT_SECRET)


async def _send(
    method: str, url: str, params: dict | None = None, data: dict | None = None, headers: dict | None = None
) -> tuple[int, dict]:
    """Sends one request and returns (status, JSON body); the body is {} if it's empty or not JSON.
    Network errors and timeouts are raised as TwitchAPIError."""
    try:
        async with aiohttp.ClientSession(timeout=_REQUEST_TIMEOUT) as session:
            async with session.request(method, url, params=params, data=data, headers=headers) as response:
                try:
                    body = await response.json(content_type=None)
                except ValueError:
                    body = None
                return response.status, body if isinstance(body, dict) else {}
    except (aiohttp.ClientError, asyncio.TimeoutError) as e:
        raise TwitchAPIError(f"{method} {url} failed: {e!r}") from e


def _invalidate_token(token: str) -> None:
    """Drops the cached token if it's still `token` (another caller may have refreshed it already)."""
    global _access_token
    if _access_token == token:
        _access_token = None


async def get_app_token() -> str:
    """The cached app access token; fetches a new one if there is none or it's about to expire."""
    global _access_token, _token_expires_at
    if not is_configured():
        raise TwitchAPIError("TWITCH_CLIENT_ID and/or TWITCH_CLIENT_SECRET are not set in .env")

    async with _token_lock:
        if _access_token and time.time() < _token_expires_at:
            return _access_token

        status, body = await _send(
            "POST",
            TOKEN_URL,
            data={
                "client_id": config.TWITCH_CLIENT_ID,
                "client_secret": config.TWITCH_CLIENT_SECRET,
                "grant_type": "client_credentials",
            },
        )
        if status != 200 or "access_token" not in body:
            raise TwitchAPIError(f"Token request failed ({status}): {body.get('message', 'no details')}")

        _access_token = body["access_token"]
        _token_expires_at = time.time() + int(body.get("expires_in", 0)) - _TOKEN_EXPIRY_MARGIN_SECONDS
        logger.info("Fetched a new Twitch app access token")
        return _access_token


async def _helix_get(path: str, params: dict) -> dict:
    """GETs a Helix endpoint; on a 401 refreshes the token and retries once."""
    for attempt in range(2):
        token = await get_app_token()
        headers = {"Client-Id": config.TWITCH_CLIENT_ID, "Authorization": f"Bearer {token}"}
        status, body = await _send("GET", f"{HELIX_URL}{path}", params=params, headers=headers)

        if status == 401 and attempt == 0:
            logger.warning("Twitch rejected the access token (401); refreshing it")
            _invalidate_token(token)
            continue
        if not 200 <= status < 300:
            raise TwitchAPIError(f"GET {path} failed ({status}): {body.get('message', 'no details')}")
        return body


def _data_list(body: dict, path: str) -> list[dict]:
    """The "data" list of a Helix response; raises TwitchAPIError if it's missing or has the wrong shape."""
    data = body.get("data")
    if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
        raise TwitchAPIError(f"Unexpected response from {path}")
    return data


async def get_user(login: str) -> dict | None:
    """The Twitch user (id, login, display_name, profile_image_url, ...), or None if there's no such login."""
    data = _data_list(await _helix_get("/users", {"login": login}), "/users")
    return data[0] if data else None


async def get_broadcaster_id(login: str) -> str:
    """The user ID for a login; raises TwitchAPIError if the login doesn't exist."""
    if login not in _broadcaster_ids:
        user = await get_user(login)
        if user is None:
            raise TwitchAPIError(f"Twitch user {login!r} not found")
        _broadcaster_ids[login] = user["id"]
    return _broadcaster_ids[login]


async def get_follower_count(broadcaster_id: str) -> int:
    """Total followers; an app token is enough for `total` (the follower list itself needs a user token)."""
    body = await _helix_get("/channels/followers", {"broadcaster_id": broadcaster_id})
    total = body.get("total")
    if isinstance(total, bool) or not isinstance(total, int):
        raise TwitchAPIError("Unexpected follower count in response")
    return total


async def get_stream(login: str) -> dict | None:
    """The live stream (id, title, game_name, thumbnail_url, ...), or None if the streamer is offline."""
    data = _data_list(await _helix_get("/streams", {"user_login": login}), "/streams")
    return data[0] if data else None
