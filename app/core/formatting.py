"""Locale-aware presentation of durations, dates and stored timestamps."""

from __future__ import annotations

from datetime import date, datetime

from app.localization import tr


def format_duration_hms(seconds: float) -> str:
    total = max(0, int(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours > 0:
        return f"{hours}{tr('units.hour')} {minutes:02d}{tr('units.minute')}"
    return f"{minutes}{tr('units.minute')} {secs:02d}{tr('units.second')}"


def format_clock(seconds: float) -> str:
    """Digits only (mm:ss or hh:mm:ss) for running counters."""
    total = max(0, int(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


def format_long_date(value: date) -> str:
    return tr(
        "dates.long", weekday=tr(f"days.{value.weekday()}"), day=value.day,
        month=tr(f"months.{value.month}"), year=value.year,
    )


def format_timestamp(value: str | None, *, seconds: bool = False) -> str:
    """Show a stored ISO timestamp in local time; UTC values are converted."""
    if not value:
        return "-"
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return value
    if moment.tzinfo is not None:
        moment = moment.astimezone()
    return moment.strftime("%Y-%m-%d %H:%M:%S" if seconds else "%Y-%m-%d %H:%M")
