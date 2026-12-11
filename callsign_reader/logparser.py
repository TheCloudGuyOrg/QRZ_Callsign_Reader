"""Read radio contact logs (CSV, two layouts) into one normalized row format.

Times are kept as the radio's local clock time (naive datetimes). UTC
conversion happens elsewhere. Nothing here touches the network.
"""
from __future__ import annotations

import csv
import hashlib
import math
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal

LOG_DATE_FORMAT = "%m/%d/%Y %H:%M:%S"

# Columns that must be present, by layout. Matching is on trimmed names.
LAYOUT_A_COLUMNS = ("TX/RX", "Date", "Frequency", "Mode",
                    "RPT Call Sign", "TX Call Sign", "RX Call Sign")
LAYOUT_B_COLUMNS = ("Frequency", "Mode", "Caller", "Called",
                    "Rx RPT1", "Received date")

_COPY_SUFFIX_RE = re.compile(r" \d+$")


@dataclass(frozen=True)
class LogRow:
    time_local: datetime      # naive, radio local time
    frequency_mhz: float
    mode: str                 # "DV", "FM", ...
    direction: Literal["TX", "RX", "unknown"]
    repeater_call: str | None
    station_calls: tuple[str, ...]
    source_file: str
    line: int


@dataclass(frozen=True)
class LogWarning:
    file: str
    line: int | None          # None when the whole file is affected
    message: str

    def __str__(self) -> str:
        where = self.file if self.line is None else f"{self.file}:{self.line}"
        return f"{where}: {self.message}"


@dataclass
class ParseResult:
    rows: list[LogRow] = field(default_factory=list)
    warnings: list[LogWarning] = field(default_factory=list)
    skipped_copies: list[str] = field(default_factory=list)  # file names


def clean_call(raw: str | None) -> str | None:
    """Trim whitespace, drop one-character fragments, return None if empty.

    "KC0CVU C" -> "KC0CVU"; "       U" -> None.
    """
    if raw is None:
        return None
    tokens = [t for t in raw.split() if len(t) > 1]
    if not tokens:
        return None
    return " ".join(tokens)


def _normalize_header(header: list[str]) -> list[str]:
    names = [h.strip() for h in header]
    if names:
        names[0] = names[0].lstrip("\ufeff").strip()
    return names


def detect_layout(header: list[str]) -> Literal["A", "B"] | None:
    names = set(_normalize_header(header))
    if all(c in names for c in LAYOUT_A_COLUMNS):
        return "A"
    if all(c in names for c in LAYOUT_B_COLUMNS):
        return "B"
    return None


def _parse_date(text: str) -> datetime:
    return datetime.strptime(text.strip(), LOG_DATE_FORMAT)


def _parse_frequency(text: str) -> float:
    value = float(text.strip())
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"invalid frequency {text!r}")
    return value


def _calls(*raw: str) -> tuple[str, ...]:
    out = []
    for r in raw:
        c = clean_call(r)
        if c is not None:
            out.append(c)
    return tuple(out)


def _parse_file(path: Path, result: ParseResult) -> None:
    name = path.name
    try:
        with path.open("r", encoding="utf-8-sig", errors="replace",
                       newline="") as fh:
            reader = csv.reader(fh)
            header = next(reader, None)
            layout = detect_layout(header) if header else None
            if layout is None:
                result.warnings.append(
                    LogWarning(name, None, "unknown CSV header, file skipped"))
                return
            index: dict[str, int] = {}
            for i, col in enumerate(_normalize_header(header)):
                index.setdefault(col, i)

            def get(row: list[str], col: str) -> str:
                i = index[col]
                return row[i] if i < len(row) else ""

            for row in reader:
                line = reader.line_num
                if not any(cell.strip() for cell in row):
                    continue
                date_col = "Date" if layout == "A" else "Received date"
                try:
                    when = _parse_date(get(row, date_col))
                except ValueError:
                    result.warnings.append(LogWarning(
                        name, line,
                        f"bad date {get(row, date_col)!r}, row skipped"))
                    continue
                try:
                    freq = _parse_frequency(get(row, "Frequency"))
                except ValueError:
                    result.warnings.append(LogWarning(
                        name, line,
                        f"bad frequency {get(row, 'Frequency')!r}, row skipped"))
                    continue
                mode = get(row, "Mode").strip()
                if layout == "A":
                    d = get(row, "TX/RX").strip().upper()
                    direction = d if d in ("TX", "RX") else "unknown"
                    repeater = clean_call(get(row, "RPT Call Sign"))
                    stations = _calls(get(row, "TX Call Sign"),
                                      get(row, "RX Call Sign"))
                else:
                    direction = "unknown"
                    repeater = clean_call(get(row, "Rx RPT1"))
                    stations = _calls(get(row, "Caller"), get(row, "Called"))
                result.rows.append(LogRow(
                    time_local=when, frequency_mhz=freq, mode=mode,
                    direction=direction,  # type: ignore[arg-type]
                    repeater_call=repeater, station_calls=stations,
                    source_file=name, line=line))
    except (OSError, csv.Error) as exc:
        result.warnings.append(LogWarning(name, None, f"cannot read file: {exc}"))


def _sort_key(path: Path) -> tuple[bool, str]:
    # Originals first, so a " 2" copy is the one that gets skipped.
    return (bool(_COPY_SUFFIX_RE.search(path.stem)), path.name)


def parse_logs(folder: Path) -> ParseResult:
    """Read every .csv file directly in `folder` (not subfolders)."""
    result = ParseResult()
    folder = Path(folder)
    files = sorted((p for p in folder.iterdir()
                    if p.is_file() and p.suffix.lower() == ".csv"
                    and not p.name.startswith(".")), key=_sort_key)
    seen: dict[str, str] = {}
    for path in files:
        try:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError as exc:
            result.warnings.append(
                LogWarning(path.name, None, f"cannot read file: {exc}"))
            continue
        if digest in seen:
            result.skipped_copies.append(path.name)
            continue
        seen[digest] = path.name
        _parse_file(path, result)
    result.rows.sort(key=lambda r: (r.time_local, r.source_file, r.line))
    return result
