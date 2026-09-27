"""Configuration constants: secrets from .env, non-secret settings from config.json."""
import ipaddress
import json
import logging
import os
from pathlib import Path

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
