"""SQLite run history: per-recording results and duplicate-upload checks."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import TracebackType

from callsign_reader.filtering import normalize_call

STATUSES = ("added", "skipped", "flagged", "failed")

_FREQ_TOLERANCE_MHZ = 1e-6
_NEAR_FREQ_TOLERANCE_MHZ = 0.001 + 1e-9  # 1 kHz

_SCHEMA = """
CREATE TABLE IF NOT EXISTS history (
    recording TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('added', 'skipped', 'flagged', 'failed')),
    call TEXT,
    time_utc TEXT,
    frequency_mhz REAL,
    mode TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (recording, content_hash)
)
"""


@dataclass(frozen=True)
class HistoryEntry:
    recording: str
    content_hash: str
    status: str
    call: str | None
    time_utc: datetime | None
    frequency_mhz: float | None
    mode: str | None
    updated_at: datetime


def _normalize_call(call: str | None) -> str | None:
    if call is None:
        return None
    return normalize_call(call) or None  # same rules as filtering (drops /P)


def _to_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _iso(value: datetime | None) -> str | None:
    return None if value is None else _to_utc(value).isoformat()


def _parse(value: str | None) -> datetime | None:
    return None if value is None else datetime.fromisoformat(value)


class History:
    """Run history stored in SQLite. Use ``":memory:"`` for tests."""

    def __init__(self, path: str | Path) -> None:
        self._conn = sqlite3.connect(str(path))
        self._conn.execute(_SCHEMA)
        self._conn.commit()

    def record(
        self,
        recording: str,
        content_hash: str,
        status: str,
        call: str | None = None,
        time_utc: datetime | None = None,
        frequency_mhz: float | None = None,
        mode: str | None = None,
        updated_at: datetime | None = None,
    ) -> None:
        """Insert or update the row for (recording, content_hash)."""
        if status not in STATUSES:
            raise ValueError(f"invalid status: {status!r}")
        stamp = _iso(updated_at or datetime.now(timezone.utc))
        self._conn.execute(
            """
            INSERT INTO history
                (recording, content_hash, status, call, time_utc,
                 frequency_mhz, mode, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (recording, content_hash) DO UPDATE SET
                status = excluded.status,
                call = excluded.call,
                time_utc = excluded.time_utc,
                frequency_mhz = excluded.frequency_mhz,
                mode = excluded.mode,
                updated_at = excluded.updated_at
            """,
            (
                recording,
                content_hash,
                status,
                _normalize_call(call),
                _iso(time_utc),
                frequency_mhz,
                mode,
                stamp,
            ),
        )
        self._conn.commit()

    def get(self, recording: str, content_hash: str) -> HistoryEntry | None:
        row = self._conn.execute(
            "SELECT recording, content_hash, status, call, time_utc,"
            " frequency_mhz, mode, updated_at FROM history"
            " WHERE recording = ? AND content_hash = ?",
            (recording, content_hash),
        ).fetchone()
        if row is None:
            return None
        return HistoryEntry(
            recording=row[0],
            content_hash=row[1],
            status=row[2],
            call=row[3],
            time_utc=_parse(row[4]),
            frequency_mhz=row[5],
            mode=row[6],
            updated_at=_parse(row[7]),  # type: ignore[arg-type]
        )

    def was_added(self, content_hash: str) -> bool:
        """True if any recording with this content hash has status added."""
        row = self._conn.execute(
            "SELECT 1 FROM history WHERE content_hash = ? AND status = 'added' LIMIT 1",
            (content_hash,),
        ).fetchone()
        return row is not None

    def already_uploaded(
        self, call: str, time_utc: datetime, frequency_mhz: float
    ) -> bool:
        """True if an added row has the same call, UTC time, and frequency."""
        rows = self._conn.execute(
            "SELECT frequency_mhz FROM history"
            " WHERE status = 'added' AND call = ? AND time_utc = ?",
            (_normalize_call(call), _iso(time_utc)),
        ).fetchall()
        return any(
            r[0] is not None and abs(r[0] - frequency_mhz) <= _FREQ_TOLERANCE_MHZ
            for r in rows
        )

    def contact_logged_near(
        self, call: str, time_utc: datetime, frequency_mhz: float,
        within: timedelta,
    ) -> bool:
        """True if an added row has the same normalized call on the same
        frequency (within 1 kHz) and a UTC time no more than ``within`` from
        ``time_utc``. Catches one conversation logged from another recording."""
        rows = self._conn.execute(
            "SELECT time_utc, frequency_mhz FROM history"
            " WHERE status = 'added' AND call = ?",
            (_normalize_call(call),),
        ).fetchall()
        target = _to_utc(time_utc)
        for stamp, freq in rows:
            if stamp is None or freq is None:
                continue
            if abs(freq - frequency_mhz) > _NEAR_FREQ_TOLERANCE_MHZ:
                continue
            if abs(_to_utc(datetime.fromisoformat(stamp)) - target) <= within:
                return True
        return False

    def counts(self) -> dict[str, int]:
        """Row count per status; every status is present."""
        result = {status: 0 for status in STATUSES}
        for status, n in self._conn.execute(
            "SELECT status, COUNT(*) FROM history GROUP BY status"
        ):
            result[status] = n
        return result

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "History":
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()
