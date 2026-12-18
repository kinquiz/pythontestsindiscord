"""Settings API: read and update the editable part of config.json (applied without restart)."""
from fastapi import APIRouter, Body, Depends, HTTPException

from web import config_editor
from web.deps import require_login_api

router = APIRouter()

_VALID_CHANNEL_MODES = {"whitelist", "blacklist"}


@router.get("/config")
async def get_settings(user: str = Depends(require_login_api)):
    return await config_editor.get_settings()


@router.put("/config")
async def update_settings(patch: dict = Body(...), user: str = Depends(require_login_api)):
    """Validates and normalizes message_logging fields (400 on bad input), then saves."""
    message_logging = patch.get("message_logging")
    if "message_logging" in patch and not isinstance(message_logging, dict):
        raise HTTPException(status_code=400, detail="message_logging must be an object")
    if isinstance(message_logging, dict):
        if "retention_days" in message_logging:
            try:
                message_logging["retention_days"] = max(1, int(message_logging["retention_days"]))
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="retention_days must be a number")
        if "channel_mode" in message_logging and message_logging["channel_mode"] not in _VALID_CHANNEL_MODES:
            raise HTTPException(status_code=400, detail="channel_mode must be 'whitelist' or 'blacklist'")
        for key in ("channel_whitelist", "channel_blacklist"):
            if key in message_logging:
                try:
                    message_logging[key] = [int(c) for c in message_logging[key]]
                except (TypeError, ValueError):
                    raise HTTPException(status_code=400, detail=f"{key} must be a list of channel IDs")

    return await config_editor.update_settings(patch)
