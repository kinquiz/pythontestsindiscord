"""Parses short human duration strings like '10m', '1h', '7d' into timedeltas."""
import re
from datetime import timedelta

_DURATION_RE = re.compile(r"^(\d+)\s*([smhd])$")
_UNITS = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}


def parse_duration(duration: str) -> timedelta | None:
    """Returns the timedelta for strings like "10m" (units s/m/h/d), or None if invalid."""
    match = _DURATION_RE.fullmatch(duration.strip().lower())
    if not match:
        return None
    amount, unit = match.groups()
    return timedelta(**{_UNITS[unit]: int(amount)})
