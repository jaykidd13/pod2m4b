"""Authoritative America/Detroit wall clock for POD2M4B runtime timestamps."""
from __future__ import annotations

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

TIME_ZONE_NAME = "America/Detroit"
_LOCAL_ZONE = ZoneInfo(TIME_ZONE_NAME)


def now() -> datetime:
    """Return the current instant expressed in the product's local timezone."""
    return datetime.now(timezone.utc).astimezone(_LOCAL_ZONE)


def utc_now() -> datetime:
    """Return the current timezone-aware UTC instant."""
    return datetime.now(timezone.utc)


def local_date() -> date:
    """Return today's date in America/Detroit, including DST transitions."""
    return now().date()


def from_timestamp(timestamp: float) -> datetime:
    """Convert an epoch timestamp to America/Detroit."""
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).astimezone(_LOCAL_ZONE)


def status() -> dict[str, str | bool]:
    """Return the live clock status for the CLI/system status panel."""
    current = now()
    return {
        "local_datetime": current.isoformat(timespec="seconds"),
        "local_date": current.date().isoformat(),
        "timezone": TIME_ZONE_NAME,
        "utc_offset": current.strftime("%z"),
        "dst_active": bool(current.dst() and current.dst().total_seconds()),
        "clock_source": "device system clock (UTC instant converted with IANA timezone rules)",
        "utc_datetime": utc_now().isoformat(timespec="seconds"),
    }


def format_status() -> str:
    """Render a compact human-readable system status panel."""
    current = now()
    dst = "active" if current.dst() and current.dst().total_seconds() else "inactive"
    return "\n".join((
        "POD2M4B SYSTEM STATUS",
        f"Local date: {current.date().isoformat()}",
        f"Local time: {current.strftime('%I:%M:%S %p %Z')} (UTC{current.strftime('%z')})",
        f"Timezone: {TIME_ZONE_NAME}",
        f"Daylight saving time: {dst}",
        "Clock source: device system clock + IANA timezone database",
    ))
