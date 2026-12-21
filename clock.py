"""Detroit-local clock with an Android system-timezone fallback."""
from __future__ import annotations

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

TIME_ZONE_NAME = "America/Detroit"

try:
    _LOCAL_ZONE = ZoneInfo(TIME_ZONE_NAME)
except ZoneInfoNotFoundError:
    # Some Android/Termux Python builds omit the tzdata package and do not
    # expose the system zoneinfo directory through Python's default TZPATH.
    # Android's libc still knows the device timezone and its DST rules.
    _LOCAL_ZONE = None


def _from_utc(instant: datetime) -> datetime:
    if _LOCAL_ZONE is not None:
        return instant.astimezone(_LOCAL_ZONE)
    return instant.astimezone()


def now() -> datetime:
    """Return the current instant expressed in Detroit/device-local time."""
    return _from_utc(datetime.now(timezone.utc))


def utc_now() -> datetime:
    """Return the current timezone-aware UTC instant."""
    return datetime.now(timezone.utc)


def local_date() -> date:
    """Return today's date in Detroit/device-local time."""
    return now().date()


def from_timestamp(timestamp: float) -> datetime:
    """Convert an epoch timestamp to Detroit/device-local time."""
    if _LOCAL_ZONE is not None:
        return datetime.fromtimestamp(timestamp, tz=timezone.utc).astimezone(_LOCAL_ZONE)
    # Calling astimezone for each timestamp lets the OS apply the correct
    # historical daylight-saving offset rather than reusing today's offset.
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).astimezone()


def status() -> dict[str, str | bool]:
    """Return the live clock status for the CLI/system status panel."""
    current = now()
    fallback = _LOCAL_ZONE is None
    return {
        "local_datetime": current.isoformat(timespec="seconds"),
        "local_date": current.date().isoformat(),
        "timezone": TIME_ZONE_NAME if not fallback else "device-local (expected America/Detroit)",
        "utc_offset": current.strftime("%z"),
        "dst_active": bool(current.dst() and current.dst().total_seconds()),
        "clock_source": (
            "device system clock (UTC instant converted with IANA timezone rules)"
            if not fallback else
            "Android device system timezone (OS applies local daylight-saving rules; Python tzdata unavailable)"
        ),
        "utc_datetime": utc_now().isoformat(timespec="seconds"),
    }


def format_status() -> str:
    """Render a compact human-readable system status panel."""
    current = now()
    dst = "active" if current.dst() and current.dst().total_seconds() else "inactive"
    timezone_label = TIME_ZONE_NAME if _LOCAL_ZONE is not None else "device-local (expected America/Detroit)"
    clock_source = (
        "device system clock + IANA timezone database"
        if _LOCAL_ZONE is not None else
        "Android device timezone (OS rules; Python tzdata unavailable)"
    )
    return "\\n".join((
        "POD2M4B SYSTEM STATUS",
        f"Local date: {current.date().isoformat()}",
        f"Local time: {current.strftime('%I:%M:%S %p %Z')} (UTC{current.strftime('%z')})",
        f"Timezone: {timezone_label}",
        f"Daylight saving time: {dst}",
        f"Clock source: {clock_source}",
    ))
