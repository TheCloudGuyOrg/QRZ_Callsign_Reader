"""Recording scanner: find WAV files, drop duplicate copies, read start time and length."""
from __future__ import annotations

import hashlib
import re
import wave
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

_COPY_RE = re.compile(r"^(?P<base>.+) (?P<n>\d+)$")
_TIME_RE = re.compile(r"^(?P<d>\d{8})_(?P<t>\d{6})[A-Za-z]?(?: \d+)?$")


@dataclass(frozen=True)
class Recording:
    path: Path
    start_local: datetime  # naive, radio local time
    length_s: float
    estimated: bool


@dataclass(frozen=True)
class NameConflict:
    """A copy-suffix name whose content differs from the original. Kept as a Recording."""
    path: Path
    original: Path


@dataclass(frozen=True)
class Unsupported:
    path: Path
    reason: str


@dataclass(frozen=True)
class ScanResult:
    recordings: tuple[Recording, ...] = ()
    duplicates: tuple[Path, ...] = ()
    name_conflicts: tuple[NameConflict, ...] = ()
    unsupported: tuple[Unsupported, ...] = ()

    @property
    def recordings_found(self) -> int:
        return len(self.recordings)

    @property
    def duplicates_skipped(self) -> int:
        return len(self.duplicates)


def parse_filename_time(name: str) -> datetime | None:
    """Parse `YYYYMMDD_HHMMSS` (optional letter suffix, optional ` N` copy suffix, optional .wav)."""
    stem = name[:-4] if name.lower().endswith(".wav") else name
    m = _TIME_RE.match(stem)
    if not m:
        return None
    try:
        return datetime.strptime(m["d"] + m["t"], "%Y%m%d%H%M%S")
    except ValueError:
        return None


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _copy_original(path: Path) -> Path | None:
    """Return the path of the file this name is a copy-suffix of, if that file exists."""
    m = _COPY_RE.match(path.stem)
    if not m:
        return None
    candidate = path.with_name(m["base"] + path.suffix)
    if candidate != path and candidate.is_file():
        return candidate
    return None


def is_duplicate(copy: Path, original: Path) -> bool:
    """True only when `copy` has a copy-suffix name for `original` and identical content."""
    m = _COPY_RE.match(copy.stem)
    if not m or copy.parent != original.parent:
        return False
    if m["base"] + copy.suffix != original.name:
        return False
    return _sha256(copy) == _sha256(original)


def _wav_length(path: Path) -> float:
    """Length in seconds from the header. Raises ValueError if not 16-bit PCM."""
    try:
        with wave.open(str(path), "rb") as w:
            if w.getsampwidth() != 2:
                raise ValueError(f"{w.getsampwidth() * 8}-bit audio, need 16-bit PCM")
            rate = w.getframerate()
            if rate <= 0:
                raise ValueError("invalid sample rate")
            return w.getnframes() / rate
    except (wave.Error, EOFError) as e:
        raise ValueError(f"not 16-bit PCM WAV ({e})") from e


def scan(folder: Path) -> ScanResult:
    """Scan one folder tree (Voice or VoiceTx) for recordings."""
    folder = Path(folder)
    files = sorted(p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() == ".wav")

    recordings: list[Recording] = []
    duplicates: list[Path] = []
    conflicts: list[NameConflict] = []
    unsupported: list[Unsupported] = []

    for path in files:
        original = _copy_original(path)
        if original is not None:
            if is_duplicate(path, original):
                duplicates.append(path)
                continue
            conflicts.append(NameConflict(path, original))

        try:
            length = _wav_length(path)
        except (ValueError, OSError) as e:
            unsupported.append(Unsupported(path, str(e)))
            continue

        start = parse_filename_time(path.name)
        estimated = start is None
        if start is None:
            start = datetime.fromtimestamp(path.stat().st_mtime) - timedelta(seconds=length)
        recordings.append(Recording(path, start, length, estimated))

    return ScanResult(
        recordings=tuple(recordings),
        duplicates=tuple(duplicates),
        name_conflicts=tuple(conflicts),
        unsupported=tuple(unsupported),
    )
