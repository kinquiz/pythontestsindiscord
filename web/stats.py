"""In-memory runtime stats for the Overview page (uptime, command usage); reset on restart."""
import time
from collections import deque

BOT_START_TIME: float | None = None

"""Recent command timestamps, capped to bound memory."""
_command_timestamps: deque[float] = deque(maxlen=5000)


def mark_started() -> None:
    global BOT_START_TIME
    BOT_START_TIME = time.time()


def uptime_seconds() -> float:
    if BOT_START_TIME is None:
        return 0.0
    return time.time() - BOT_START_TIME


def record_command_use() -> None:
    _command_timestamps.append(time.time())


def commands_run_today() -> int:
    """Commands recorded since local midnight (matches hourly_history's local-time labels)."""
    now = time.time()
    local_now = time.localtime(now)
    start_of_day = time.mktime((local_now.tm_year, local_now.tm_mon, local_now.tm_mday, 0, 0, 0, 0, 0, -1))
    return sum(1 for t in _command_timestamps if t >= start_of_day)


def hourly_history(hours: int = 24) -> list[dict]:
    """Hourly command counts for the last `hours` hours, oldest first, labeled "HH:00"."""
    now = time.time()
    buckets = [0] * hours
    for t in _command_timestamps:
        age_hours = (now - t) / 3600
        if 0 <= age_hours < hours:
            idx = hours - 1 - int(age_hours)
            if 0 <= idx < hours:
                buckets[idx] += 1

    return [
        {"label": time.strftime("%H:00", time.localtime(now - (hours - 1 - i) * 3600)), "count": count}
        for i, count in enumerate(buckets)
    ]
