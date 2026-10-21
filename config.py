"""Configuration constants: secrets from .env, non-secret settings from config.json."""
import datetime
import ipaddress
import json
import logging
import os
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("bot.config")

BASE_DIR = Path(__file__).resolve().parent

BOT_TOKEN = os.getenv("BOT_TOKEN")
GUILD_ID = os.getenv("GUILD_ID") or None


def _require_int_env(name: str) -> int | None:
    """Returns an optional env var as int (None if unset); raises RuntimeError if it isn't numeric."""
    raw = os.getenv(name)
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        raise RuntimeError(f"{name} is set to {raw!r} in .env, which isn't a valid integer.") from None


"""Role allowed to run admin commands (see utils/checks.py)."""
ADMIN_ROLE_ID = _require_int_env("ADMIN_ROLE_ID")

with open(BASE_DIR / "config.json", "r", encoding="utf-8") as f:
    _config = json.load(f)

COMMAND_PREFIX = _config.get("command_prefix", "!")
LOG_CHANNEL_NAME = _config.get("log_channel_name", "logs")


def _parse_hex_color(value, default: str) -> int:
    """Parses a hex color string like "0x5865F2"; falls back to `default` on invalid input."""
    try:
        return int(value, 16)
    except (TypeError, ValueError):
        logger.warning("Invalid color %r in config.json; falling back to %s", value, default)
        return int(default, 16)


EMBED_COLOR = _parse_hex_color(_config.get("embed_color", "0x5865F2"), "0x5865F2")
SUCCESS_COLOR = _parse_hex_color(_config.get("success_color", "0x2ECC71"), "0x2ECC71")
ERROR_COLOR = _parse_hex_color(_config.get("error_color", "0xE74C3C"), "0xE74C3C")

"""Storage paths; env vars override config.json (used by Docker's /data volume)."""
DB_PATH = os.getenv("DB_PATH", str(BASE_DIR / _config.get("db_path", "bot.db")))

_attachments_dir = Path(os.getenv("ATTACHMENTS_DIR", _config.get("attachments_dir", "attachments")))
ATTACHMENTS_DIR = _attachments_dir if _attachments_dir.is_absolute() else BASE_DIR / _attachments_dir

_message_logging = _config.get("message_logging", {})
MESSAGE_LOGGING_ENABLED = _message_logging.get("enabled", True)
LOG_BOT_MESSAGES = _message_logging.get("log_bot_messages", False)
DOWNLOAD_ATTACHMENTS = _message_logging.get("download_attachments", True)
MESSAGE_RETENTION_DAYS = _message_logging.get("retention_days", 7)
"""CHANNEL_LOG_MODE is "whitelist" or "blacklist"."""
CHANNEL_LOG_MODE = _message_logging.get("channel_mode", "blacklist")
CHANNEL_WHITELIST = {int(c) for c in _message_logging.get("channel_whitelist", [])}
CHANNEL_BLACKLIST = {int(c) for c in _message_logging.get("channel_blacklist", [])}


def should_log_channel(channel_id: int) -> bool:
    """Whether messages in this channel are logged under the current whitelist/blacklist mode."""
    if CHANNEL_LOG_MODE == "whitelist":
        return channel_id in CHANNEL_WHITELIST
    return channel_id not in CHANNEL_BLACKLIST


"""
--- Validation for the stats channels and Twitch settings ---

Each parser logs a warning and falls back to the default on an invalid value instead of raising,
so a typo in config.json can't stop the bot from starting. `name` is the dotted key for the warning.
"""


def _invalid(name: str, expected: str, value, default):
    logger.warning("config.json: %s must be %s, got %r; using %r", name, expected, value, default)
    return default


def _section(name: str) -> dict:
    """A top-level config.json section ({} if missing or not an object)."""
    section = _config.get(name, {})
    if not isinstance(section, dict):
        return _invalid(name, "an object", section, {})
    return section


def _parse_bool(name: str, value, default: bool) -> bool:
    """Accepts true/false and the strings "true"/"false" (any case)."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in ("true", "false"):
        return value.strip().lower() == "true"
    return _invalid(name, "true or false", value, default)


def _parse_int(name: str, value, default: int, minimum: int | None = None) -> int:
    """Accepts whole numbers (5 or 5.0, not "5" or true); values below `minimum` are raised to it."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, int):
        return _invalid(name, "a whole number", value, default)
    if minimum is not None and value < minimum:
        return _invalid(name, f"at least {minimum}", value, minimum)
    return value


def _parse_time(name: str, value, default: datetime.time) -> datetime.time:
    """Parses "HH:MM" (24-hour clock)."""
    try:
        hour, minute = (int(part) for part in value.strip().split(":"))
        return datetime.time(hour, minute)
    except (AttributeError, TypeError, ValueError):
        return _invalid(name, 'a time like "00:00"', value, default)


def _parse_timezone(name: str, value, default: str) -> datetime.tzinfo:
    """IANA time zone like "Europe/Helsinki"; UTC if even the default isn't available on this system."""
    for candidate in (value, default):
        try:
            return ZoneInfo(candidate)
        except (ZoneInfoNotFoundError, TypeError, ValueError):
            if candidate == value:
                _invalid(name, "a time zone like \"Europe/Helsinki\"", value, default)
    logger.warning("config.json: time zone %r isn't available on this system; using UTC", default)
    return datetime.timezone.utc


def _optional_id(value, name: str = "ID") -> int | None:
    """Discord ID from config.json (whole number or string of digits); None if empty or invalid."""
    if value is None or value == "":
        return None
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return _invalid(name, "a Discord ID", value, None)


def _optional_login(name: str, value) -> str | None:
    """Twitch login, lowercased; None if empty or not a string."""
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        return _invalid(name, "a Twitch login", value, None)
    return value.strip().lower() or None


"""Stats voice channels whose names end with a live count (see cogs/stats_channels_cog.py)."""
_stats_channels = _section("stats_channels")
STATS_CHANNELS_ENABLED = _parse_bool("stats_channels.enabled", _stats_channels.get("enabled", True), True)
STATS_ALL_MEMBERS_CHANNEL_ID = _optional_id(
    _stats_channels.get("all_members_channel_id"), "stats_channels.all_members_channel_id"
)
STATS_MEMBERS_CHANNEL_ID = _optional_id(_stats_channels.get("members_channel_id"), "stats_channels.members_channel_id")
STATS_FOLLOWERS_CHANNEL_ID = _optional_id(
    _stats_channels.get("followers_channel_id"), "stats_channels.followers_channel_id"
)
STATS_MEMBER_ROLE_ID = _optional_id(_stats_channels.get("member_role_id"), "stats_channels.member_role_id")
STATS_COUNT_BOTS = _parse_bool("stats_channels.count_bots", _stats_channels.get("count_bots", False), False)
"""Daily update time in the configured time zone (tz-aware, as tasks.loop(time=...) expects)."""
STATS_UPDATE_TIME = _parse_time(
    "stats_channels.update_time", _stats_channels.get("update_time", "00:00"), datetime.time(0, 0)
).replace(tzinfo=_parse_timezone(
    "stats_channels.timezone", _stats_channels.get("timezone", "Europe/Helsinki"), "Europe/Helsinki"
))

"""
Twitch: app credentials come only from .env; the streamer and notification
settings come from config.json (see twitch_api.py and cogs/twitch_notifications_cog.py).
"""
TWITCH_CLIENT_ID = os.getenv("TWITCH_CLIENT_ID") or None
TWITCH_CLIENT_SECRET = os.getenv("TWITCH_CLIENT_SECRET") or None

_twitch = _section("twitch")
TWITCH_STREAMER_LOGIN = _optional_login("twitch.streamer_login", _twitch.get("streamer_login"))
TWITCH_NOTIFICATIONS_ENABLED = _parse_bool(
    "twitch.notifications_enabled", _twitch.get("notifications_enabled", True), True
)
TWITCH_NOTIFICATION_CHANNEL_ID = _optional_id(
    _twitch.get("notification_channel_id"), "twitch.notification_channel_id"
)
TWITCH_PING_ROLE_ID = _optional_id(_twitch.get("ping_role_id"), "twitch.ping_role_id")
"""Helix is polled at most once a minute."""
TWITCH_POLL_INTERVAL_SECONDS = _parse_int(
    "twitch.poll_interval_seconds", _twitch.get("poll_interval_seconds", 90), 90, minimum=60
)
"""A new stream within this many minutes of the last notification isn't announced (e.g. after a dropped stream)."""
TWITCH_RENOTIFY_COOLDOWN_MINUTES = _parse_int(
    "twitch.renotify_cooldown_minutes", _twitch.get("renotify_cooldown_minutes", 15), 15, minimum=0
)
"""A stream that started longer ago than this is marked as announced without a notification."""
TWITCH_MAX_STREAM_AGE_MINUTES = _parse_int(
    "twitch.max_stream_age_minutes", _twitch.get("max_stream_age_minutes", 30), 30, minimum=1
)


"""
Web dashboard. Host/port come from config.json (env can override);
credentials and the session key come only from .env and aren't editable via the dashboard.
"""
_dashboard = _config.get("dashboard", {})
DASHBOARD_ENABLED = _dashboard.get("enabled", True)
DASHBOARD_HOST = os.getenv("DASHBOARD_HOST", _dashboard.get("host", "0.0.0.0"))
DASHBOARD_PORT = int(os.getenv("DASHBOARD_PORT") or _dashboard.get("port", 8080))

DASHBOARD_USERNAME = os.getenv("DASHBOARD_USERNAME", "admin")
DASHBOARD_PASSWORD_HASH = os.getenv("DASHBOARD_PASSWORD_HASH") or None
DASHBOARD_SECRET_KEY = os.getenv("DASHBOARD_SECRET_KEY") or None

"""
Dashboard IP allowlist (see web/ip_allowlist.py). ALLOWED_IPS in .env (comma-separated)
takes priority over config.json's dashboard.allowed_ips; the default is LAN-only.
Entries are CIDRs or bare IPs.
"""
_DEFAULT_ALLOWED_IPS = ["127.0.0.1/32", "::1/128", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"]

_allowed_ips_env = os.getenv("ALLOWED_IPS")
if _allowed_ips_env is not None:
    ALLOWED_IPS = [entry.strip() for entry in _allowed_ips_env.split(",") if entry.strip()]
else:
    _configured_allowed_ips = _dashboard.get("allowed_ips", _DEFAULT_ALLOWED_IPS)
    if isinstance(_configured_allowed_ips, list):
        ALLOWED_IPS = _configured_allowed_ips
    else:
        """A non-list (e.g. a bare string) would be iterated char by char, so use the default instead."""
        logger.warning(
            "config.json's dashboard.allowed_ips must be a list, got %r; using the built-in default instead",
            _configured_allowed_ips,
        )
        ALLOWED_IPS = _DEFAULT_ALLOWED_IPS


def _parse_networks(raw_entries: list[str]) -> list:
    """Converts allowlist entries to ip_network objects, skipping (and logging) invalid ones."""
    networks = []
    for entry in raw_entries:
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except (ValueError, TypeError):
            logger.warning("Skipping invalid ALLOWED_IPS entry: %r", entry)
    return networks


"""An empty list means the middleware denies everyone (fail closed)."""
ALLOWED_IP_NETWORKS = _parse_networks(ALLOWED_IPS)
