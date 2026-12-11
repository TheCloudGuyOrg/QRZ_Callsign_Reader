"""Pair a recording with a log row by time.

All times are naive datetimes in the radio's local clock. Nothing here
touches the network.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal, Mapping, Sequence

from callsign_reader.logparser import LogRow
from callsign_reader.scanner import Recording


@dataclass(frozen=True)
class MatchResult:
    """kind "single": rows holds the chosen row.
    kind "ambiguous": rows holds every row within `tie` of the best
    difference, for the operator to choose from.
    kind "none": no row is in the window; ask for frequency and mode.

    Frequency, mode and exact time come from the chosen row
    (row.frequency_mhz, row.mode, row.time_local).
    """
    kind: Literal["single", "ambiguous", "none"]
    rows: tuple[LogRow, ...] = field(default_factory=tuple)

    @property
    def row(self) -> LogRow | None:
        """The chosen row when kind is "single", else None."""
        return self.rows[0] if self.kind == "single" else None


def match(rec_start: datetime, rows: Sequence[LogRow], window: timedelta,
          tie: timedelta = timedelta(seconds=10)) -> MatchResult:
    """Find the log row nearest in time to `rec_start` within `window`.

    A row is a candidate when its absolute time difference is <= window.
    Candidates whose difference is within `tie` of the best difference are
    all returned as ambiguous when there is more than one.
    """
    candidates = [(abs(r.time_local - rec_start), r) for r in rows]
    candidates = [(d, r) for d, r in candidates if d <= window]
    if not candidates:
        return MatchResult("none")
    best = min(d for d, _ in candidates)
    close = [(d, r) for d, r in candidates if d - best <= tie]
    close.sort(key=lambda dr: (dr[0], dr[1].time_local,
                               dr[1].source_file, dr[1].line))
    chosen = tuple(r for _, r in close)
    if len(chosen) == 1:
        return MatchResult("single", chosen)
    return MatchResult("ambiguous", chosen)


FREQ_TOLERANCE_MHZ = 0.001  # 1 kHz
_FREQ_EPS = 1e-9            # absorbs float error at exactly 1 kHz


def is_eligible(rec_start: datetime, rec_freq_mhz: float,
                rows: Sequence[LogRow], window: timedelta) -> bool:
    """True when some TX row on the same frequency (within 1 kHz) lies
    within `window` of `rec_start`. RX and unknown rows never count."""
    return any(
        r.direction == "TX"
        and abs(r.frequency_mhz - rec_freq_mhz) <= FREQ_TOLERANCE_MHZ + _FREQ_EPS
        and abs(r.time_local - rec_start) <= window
        for r in rows)


def associate_voicetx(eligible_starts: Mapping[Path, datetime],
                      tx_clips: Sequence[Recording],
                      window: timedelta) -> dict[Path, list[Recording]]:
    """Map each eligible recording path to the VoiceTx clips whose start is
    within `window` of the recording start. A clip may be associated with
    several eligible recordings."""
    return {
        path: [c for c in tx_clips if abs(c.start_local - start) <= window]
        for path, start in eligible_starts.items()}


def unassociated_clips(tx_clips: Sequence[Recording],
                       associations: Mapping[Path, Sequence[Recording]]
                       ) -> list[Recording]:
    """VoiceTx clips not associated with any eligible recording."""
    used = {c.path for clips in associations.values() for c in clips}
    return [c for c in tx_clips if c.path not in used]


def split_eligible(recordings: Sequence[Recording],
                   freq_of: Mapping[Path, float],
                   rows: Sequence[LogRow], window: timedelta
                   ) -> tuple[list[Recording], list[Recording], int]:
    """Split recordings into (eligible, excluded, excluded_count).

    `freq_of` maps each recording path to its frequency in MHz. A recording
    with no known frequency is excluded.
    """
    eligible: list[Recording] = []
    excluded: list[Recording] = []
    for rec in recordings:
        f = freq_of.get(rec.path)
        if f is not None and is_eligible(rec.start_local, f, rows, window):
            eligible.append(rec)
        else:
            excluded.append(rec)
    return eligible, excluded, len(excluded)
