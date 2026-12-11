"""Timestamp parsing, formatting, and UTC conversion.

All datetimes here are naive. Local radio time and UTC are told apart by
context, not by tzinfo.
"""

from __future__ import annotations

from datetime import datetime, timedelta

FILENAME_FORMAT = "%Y%m%d_%H%M%S"
LOG_DATE_FORMAT = "%m/%d/%Y %H:%M:%S"


def parse_filename_time(text: str) -> datetime:
    """Parse ``YYYYMMDD_HHMMSS``. Raises ValueError on any other shape."""
    digits = text[:8] + text[9:]
    if len(text) != 15 or text[8] != "_" or not (digits.isascii() and digits.isdigit()):
        raise ValueError(f"not a YYYYMMDD_HHMMSS timestamp: {text!r}")
    return datetime.strptime(text, FILENAME_FORMAT)


def format_filename_time(dt: datetime) -> str:
    return dt.strftime(FILENAME_FORMAT)


def parse_log_date(text: str) -> datetime:
    """Parse ``MM/DD/YYYY HH:MM:SS``. Raises ValueError on any other shape."""
    text = text.strip()
    parts = text.split(" ")
    if len(parts) != 2 or len(parts[0]) != 10 or len(parts[1]) != 8:
        raise ValueError(f"not a MM/DD/YYYY HH:MM:SS date: {text!r}")
    return datetime.strptime(text, LOG_DATE_FORMAT)


def format_log_date(dt: datetime) -> str:
    return dt.strftime(LOG_DATE_FORMAT)


def to_utc(local: datetime, offset: timedelta) -> datetime:
    """Convert radio local time to UTC.

    ``offset`` is local minus UTC (Mountain Standard Time is -7 hours), so
    UTC is ``local - offset``.
    """
    return local - offset


def from_utc(utc: datetime, offset: timedelta) -> datetime:
    """Inverse of :func:`to_utc`."""
    return utc + offset
