"""Turn transcripts into callsign candidates.

Pure standard-library code. It must not import the AWS SDK or any other
third-party package (Requirement 7.7).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal, Sequence

CALLSIGN_RE = r"[A-Z]{1,2}\d[A-Z]{1,4}|[A-Z]\d[A-Z]\d[A-Z]{1,4}|\d[A-Z]\d[A-Z]{1,4}"
_CALLSIGN = re.compile(CALLSIGN_RE)

Source = Literal["log", "transcript", "voicetx", "manual"]


@dataclass(frozen=True)
class Candidate:
    call: str
    source: Source
    confidence: float | None


@dataclass(frozen=True)
class Transcript:
    """One transcription result: alternative (text, confidence) pairs."""

    alternatives: list[tuple[str, float | None]] = field(default_factory=list)


NATO_WORDS: dict[str, str] = {
    "alfa": "A", "alpha": "A", "bravo": "B", "charlie": "C", "delta": "D",
    "echo": "E", "foxtrot": "F", "golf": "G", "hotel": "H", "india": "I",
    "juliet": "J", "juliett": "J", "kilo": "K", "lima": "L", "mike": "M",
    "november": "N", "oscar": "O", "papa": "P", "quebec": "Q", "romeo": "R",
    "sierra": "S", "tango": "T", "uniform": "U", "victor": "V",
    "whiskey": "W", "whisky": "W", "xray": "X", "x-ray": "X",
    "yankee": "Y", "zulu": "Z",
}

# "oh" is deliberately not mapped.
NUMBER_WORDS: dict[str, str] = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
    "niner": "9",
}

_TOKEN_SPLIT = re.compile(r"[^a-z0-9]+")


def _token_chars(token: str) -> str | None:
    """Characters a token contributes to a run, or None if it ends the run."""
    if token in NATO_WORDS:
        return NATO_WORDS[token]
    if token in NUMBER_WORDS:
        return NUMBER_WORDS[token]
    if len(token) == 1:
        return token.upper()
    # Glued form such as "w1aw": letters and digits with at least one digit.
    # Plain multi-letter words ("the", "this") are ordinary words.
    if any(c.isdigit() for c in token):
        return token.upper()
    return None


def _runs(text: str) -> list[str]:
    runs: list[str] = []
    current: list[str] = []
    for token in _TOKEN_SPLIT.split(text.lower()):
        if not token:
            continue
        chars = _token_chars(token)
        if chars is None:
            if current:
                runs.append("".join(current))
                current = []
        else:
            current.append(chars)
    if current:
        runs.append("".join(current))
    return runs


def extract_candidates(
    transcripts: Sequence[Transcript], source: Source = "transcript"
) -> list[Candidate]:
    """Return a Candidate for every pattern-matching run in every alternative.

    Order follows the transcripts, their alternatives, then speech order.
    """
    found: list[Candidate] = []
    for transcript in transcripts:
        for text, confidence in transcript.alternatives:
            for run in _runs(text):
                if _CALLSIGN.fullmatch(run):
                    found.append(Candidate(run, source, confidence))
    return found
