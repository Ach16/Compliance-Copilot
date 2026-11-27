"""Date and timestamp helpers."""

from __future__ import annotations

from datetime import datetime, timezone


def utc_now() -> datetime:
    """Return the current timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


def utc_now_iso() -> str:
    """Return the current UTC timestamp formatted as an ISO-8601 string."""
    return utc_now().isoformat()


def parse_iso_date(value: str) -> datetime:
    """Parse an ISO-8601 date or datetime string into a timezone-aware datetime."""
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def format_display_date(value: datetime | str) -> str:
    """Format a datetime or ISO-8601 string for UI display."""
    dt = parse_iso_date(value) if isinstance(value, str) else value
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
