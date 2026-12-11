"""Normalize callsigns and remove ignored ones from candidate lists.

Pure standard-library code apart from the optional channel-list reader, which
only reads the file it is given.
"""

from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Iterable, Sequence

from callsign_reader.callsign_parser import CALLSIGN_RE, Candidate

_CALLSIGN = re.compile(CALLSIGN_RE)
# Channel list frequencies are stored with a small offset (146.520064), so
# match within 1 kHz.
_FREQ_TOLERANCE_MHZ = 0.001


def normalize_call(raw: str) -> str:
    """Upper-case, drop spaces, and drop a trailing ``/suffix`` such as ``/P``."""
    text = raw.upper()
    slash = text.find("/")
    if slash != -1:
        text = text[:slash]
    return "".join(text.split())


def _calls_in(text: str) -> list[str]:
    found = []
    for token in re.split(r"[\s/]+", text.upper()):
        token = token.strip(".,;:()[]")
        if _CALLSIGN.fullmatch(token):
            found.append(token)
    return found


def base_call(raw: str) -> str:
    """Normalized callsign without a repeater module letter.

    ``KC0CVU B`` becomes ``KC0CVU``. If no token fits the callsign pattern the
    plain normalized form is returned.
    """
    found = _calls_in(raw)
    return found[0] if found else normalize_call(raw)


def build_ignore_list(
    own_calls: Iterable[str], repeater_call: str | None = None
) -> set[str]:
    """The given own calls plus the repeater's base call."""
    ignore: set[str] = set()
    ignore.update(normalize_call(c) for c in own_calls if c and c.strip())
    if repeater_call and repeater_call.strip():
        ignore.add(base_call(repeater_call))
    return ignore


def apply_ignore(
    candidates: Sequence[Candidate], ignore: Iterable[str]
) -> list[Candidate]:
    """Drop candidates whose normalized call is ignored; keep the original order."""
    normalized = {normalize_call(c) for c in ignore}
    return [c for c in candidates if normalize_call(c.call) not in normalized]


def repeater_call_for_frequency(
    channel_csv_path: str | Path, freq_mhz: float
) -> str | None:
    """Repeater base call for a frequency from an Icom channel-list CSV.

    Looks at channels whose frequency is within 1 kHz of ``freq_mhz``. Uses the
    ``RPT1 Call Sign`` column when set, otherwise callsigns in the ``Name``
    column. Returns None when the file is missing or unreadable, nothing
    matches, or the matching channels name different repeaters.
    """
    try:
        with open(channel_csv_path, newline="", encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
    except (OSError, UnicodeDecodeError, csv.Error):
        return None

    calls: set[str] = set()
    for row in rows:
        try:
            freq = float((row.get("Frequency") or "").strip())
        except ValueError:
            continue
        if abs(freq - freq_mhz) > _FREQ_TOLERANCE_MHZ:
            continue
        found = _calls_in(row.get("RPT1 Call Sign") or "") or _calls_in(
            row.get("Name") or ""
        )
        calls.update(found[:1])
    if len(calls) == 1:
        return next(iter(calls))
    return None
