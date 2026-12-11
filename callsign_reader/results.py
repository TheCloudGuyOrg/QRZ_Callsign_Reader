"""Results file: one CSV row per reviewed recording (Req 16.2)."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

NO_CALLSIGN = "no callsign found"  # outcome for a session with no candidate
HEADER = ["recording", "time_utc", "frequency_mhz", "mode", "callsign", "outcome"]
TRANSCRIPT_HEADER = [
    "recording", "source", "alternative_index", "text", "confidence", "error"]
_FORMULA_PREFIXES = ("=", "+", "-", "@")


@dataclass(frozen=True)
class ResultRow:
    recording: str
    time_utc: Optional[datetime]
    frequency_mhz: Optional[float]
    mode: Optional[str]
    callsign: Optional[str]
    outcome: str


@dataclass(frozen=True)
class TranscriptRow:
    """One transcript alternative, or a clip with no transcript or an error."""
    recording: str
    source: str  # "voice" or "voicetx"
    alternative_index: Optional[int] = None
    text: str = ""
    confidence: Optional[float] = None
    error: str = ""


def _safe(value: str) -> str:
    """Neutralize CSV formula injection by prefixing a single quote."""
    if value.startswith(_FORMULA_PREFIXES) or value[:1] in ("\t", "\r"):
        return "'" + value
    return value


def _text(value: object) -> str:
    return "" if value is None else str(value)


def _iso_utc(value: Optional[datetime]) -> str:
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _open_new(results_dir: Path, prefix: str, now: Optional[datetime]):
    """Create <prefix>_<stamp>.csv without overwriting; return (handle, path)."""
    results_dir = Path(results_dir)
    results_dir.mkdir(parents=True, exist_ok=True)
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%d_%H%M%S")
    path = results_dir / f"{prefix}_{stamp}.csv"
    n = 0
    while True:
        try:
            return open(path, "x", newline="", encoding="utf-8"), path
        except FileExistsError:
            n += 1
            path = results_dir / f"{prefix}_{stamp}_{n}.csv"


def write_results(
    rows: Iterable[ResultRow], results_dir: Path, now: Optional[datetime] = None
) -> Path:
    """Write results/callsigns_<YYYYMMDD_HHMMSS>.csv and return its path.

    Never overwrites: an existing name gets a numeric suffix (_1, _2, ...).
    """
    handle, path = _open_new(results_dir, "callsigns", now)
    with handle:
        writer = csv.writer(handle)
        writer.writerow(HEADER)
        for r in rows:
            writer.writerow(
                [
                    _safe(_text(r.recording)),
                    _iso_utc(r.time_utc),
                    _safe(_text(r.frequency_mhz)),
                    _safe(_text(r.mode)),
                    _safe(_text(r.callsign)),
                    _safe(_text(r.outcome)),
                ]
            )
    return path


def write_transcripts(
    rows: Iterable[TranscriptRow], results_dir: Path,
    now: Optional[datetime] = None,
) -> Path:
    """Write results/transcripts_<YYYYMMDD_HHMMSS>.csv and return its path.

    Same folder logic, no-overwrite suffix and formula neutralization as
    write_results (Req 18.9).
    """
    handle, path = _open_new(results_dir, "transcripts", now)
    with handle:
        writer = csv.writer(handle)
        writer.writerow(TRANSCRIPT_HEADER)
        for r in rows:
            writer.writerow([
                _safe(_text(r.recording)),
                _safe(_text(r.source)),
                _text(r.alternative_index),
                _safe(_text(r.text)),
                _text(r.confidence),
                _safe(_text(r.error)),
            ])
    return path
