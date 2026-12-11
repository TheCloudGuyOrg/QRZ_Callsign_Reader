"""Group recordings into contact sessions (pure, no I/O)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Sequence

from callsign_reader.callsign_parser import Candidate

FREQ_TOLERANCE_MHZ = 0.001  # 1 kHz


@dataclass(frozen=True)
class SessionItem:
    """One eligible recording with its candidates."""

    path: Path
    start_local: datetime
    freq_mhz: float
    mode: str
    candidates: tuple[Candidate, ...] = ()


@dataclass(frozen=True)
class ContactSession:
    recordings: tuple[SessionItem, ...]
    candidates: tuple[Candidate, ...]

    @property
    def start_local(self) -> datetime:
        return self.recordings[0].start_local

    @property
    def freq_mhz(self) -> float:
        return self.recordings[0].freq_mhz

    @property
    def mode(self) -> str:
        return self.recordings[0].mode


def _build(group: list[SessionItem]) -> ContactSession:
    merged = tuple(c for item in group for c in item.candidates)
    return ContactSession(recordings=tuple(group), candidates=merged)


def group_sessions(items: Sequence[SessionItem], gap: timedelta) -> list[ContactSession]:
    """Chain-group items on the same frequency (within 1 kHz).

    An item joins a group when it starts no more than ``gap`` after the
    group's latest item. Sessions are sorted by start time.
    """
    groups: list[list[SessionItem]] = []
    for item in sorted(items, key=lambda i: (i.start_local, str(i.path))):
        for group in groups:
            last = group[-1]
            if (
                abs(last.freq_mhz - item.freq_mhz) <= FREQ_TOLERANCE_MHZ + 1e-9
                and item.start_local - last.start_local <= gap
            ):
                group.append(item)
                break
        else:
            groups.append([item])
    sessions = [_build(g) for g in groups]
    sessions.sort(key=lambda s: s.start_local)
    return sessions
