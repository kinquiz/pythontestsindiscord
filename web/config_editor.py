"""
Reads/writes the editable part of config.json for the Settings page and hot-reloads
the config module (code reads config.X at call time, so no restart is needed).
Secrets and storage paths are intentionally not editable here.
"""
import asyncio
import importlib
import json

import config

"""Top-level config.json keys the dashboard may change; all others are preserved as-is."""
_EDITABLE_TOP_LEVEL_KEYS = {"command_prefix", "log_channel_name", "message_logging"}

"""Serializes read-modify-write of config.json (e.g. double-clicked Save)."""
_write_lock = asyncio.Lock()


def _config_path():
    return config.BASE_DIR / "config.json"


def _read_raw_sync() -> dict:
    with open(_config_path(), "r", encoding="utf-8") as f:
        return json.load(f)


def _write_raw_sync(data: dict) -> None:
    """Writes config.json and reloads the config module."""
    with open(_config_path(), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    importlib.reload(config)


async def _read_raw() -> dict:
    """File I/O runs in a thread so it doesn't block the shared event loop."""
    return await asyncio.to_thread(_read_raw_sync)


async def _write_raw(data: dict) -> None:
    await asyncio.to_thread(_write_raw_sync, data)


async def get_settings() -> dict:
    """The editable settings with defaults filled in."""
    raw = await _read_raw()
    return {
        "command_prefix": raw.get("command_prefix", "!"),
        "log_channel_name": raw.get("log_channel_name", "logs"),
        "message_logging": raw.get("message_logging", {}),
    }


async def update_settings(patch: dict) -> dict:
    """Applies allowed keys from `patch` (message_logging is merged, not replaced) and returns the new settings."""
    async with _write_lock:
        raw = await _read_raw()
        for key, value in patch.items():
            if key not in _EDITABLE_TOP_LEVEL_KEYS:
                continue
            if key == "message_logging" and isinstance(value, dict):
                raw.setdefault("message_logging", {}).update(value)
            else:
                raw[key] = value
        await _write_raw(raw)
    return await get_settings()
