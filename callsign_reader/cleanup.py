"""Cleanup selection and guarded deletion (Req 16.3 to 16.7).

Selection is pure: it takes paths and outcomes and returns a plan. Deletion
refuses every path that does not resolve to a place inside the configured
recordings, VoiceTx or logs folders.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Mapping, Sequence


# Outcomes after which a recording may be deleted. "no callsign found" is left
# out on purpose: those recordings stay so the audio can be re-checked. They
# become final only when the operator reviews the session (--review-all) and
# skips or adds it.
FINAL_OUTCOMES = frozenset({"added", "skipped", "excluded"})


def is_final(outcome: str) -> bool:
    """True when a recording with this outcome may be deleted by cleanup."""
    return outcome in FINAL_OUTCOMES


@dataclass
class CleanupPlan:
    recordings: list[Path] = field(default_factory=list)  # final + their copies
    clips: list[Path] = field(default_factory=list)       # VoiceTx clips + copies
    logs: list[Path] = field(default_factory=list)        # log CSVs + copies
    kept_recordings: int = 0
    all_final: bool = False

    @property
    def all_paths(self) -> list[Path]:
        return self.recordings + self.clips + self.logs


def build_plan(
    *, recordings: Sequence[Path], final: set[Path],
    voice_copies: Mapping[Path, Sequence[Path]],
    clips: Sequence[Path], clip_copies: Iterable[Path], logs: Sequence[Path],
) -> CleanupPlan:
    """Choose what may be deleted.

    ``recordings`` is every Recording in the run, ``final`` the subset with a
    final outcome. Clips and logs go only when every recording is final, and
    only when the run had at least one recording.
    """
    plan = CleanupPlan()
    chosen: list[Path] = []
    for rec in recordings:
        if rec in final:
            chosen.append(rec)
            chosen.extend(voice_copies.get(rec, ()))
        else:
            plan.kept_recordings += 1
    plan.recordings = list(dict.fromkeys(chosen))
    plan.all_final = bool(recordings) and plan.kept_recordings == 0
    if plan.all_final:
        plan.clips = list(dict.fromkeys([*clips, *clip_copies]))
        plan.logs = list(dict.fromkeys(logs))
    return plan


def log_files(folder: Path, skip_names: Iterable[str] = ()) -> list[Path]:
    """CSV files directly in ``folder``, the same set the log parser reads,
    minus files the parser could not use (named in ``skip_names``)."""
    skip = set(skip_names)
    return sorted(
        p for p in Path(folder).iterdir()
        if p.is_file() and p.suffix.lower() == ".csv"
        and not p.name.startswith(".") and p.name not in skip)


def is_inside(path: Path, roots: Iterable[Path]) -> bool:
    """True when ``path``, with symlinks resolved, lies inside a root."""
    try:
        real = Path(path).resolve()
    except (OSError, RuntimeError):
        return False
    for root in roots:
        try:
            base = Path(root).resolve()
        except (OSError, RuntimeError):
            continue
        if real != base and base in real.parents:
            return True
    return False


def delete_paths(
    paths: Iterable[Path], roots: Sequence[Path], out: Callable[[str], None],
) -> int:
    """Delete files that are inside ``roots``. Returns the number deleted."""
    deleted = 0
    for p in paths:
        if not is_inside(p, roots):
            out(f"Refused (outside the configured folders): {p}")
            continue
        try:
            if p.is_dir():
                out(f"Refused (not a file): {p}")
                continue
            p.unlink()
            deleted += 1
        except FileNotFoundError:
            continue
        except OSError as exc:
            out(f"Could not delete {p.name}: {exc.strerror or type(exc).__name__}")
    return deleted
