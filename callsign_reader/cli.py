"""Command-line entry point: wires every module into one run.

Every network edge (Transcribe, lookup, QRZ) and every prompt is injectable,
so tests run with fakes. Nothing is sent anywhere until the operator confirms.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional, Sequence

from . import presend
from .audio import AudioError, to_mono_16bit
from .callsign_parser import CALLSIGN_RE, Candidate, extract_candidates
from .cleanup import build_plan, delete_paths, log_files
from .config import Config, ConfigError, load_config
from .filtering import (
    apply_ignore, base_call, build_ignore_list, normalize_call,
    repeater_call_for_frequency,
)
from .history import History
from .logparser import LogRow, parse_logs
from .lookup_types import LookupResult
from .matcher import (
    FREQ_TOLERANCE_MHZ, associate_voicetx, match, split_eligible,
    unassociated_clips,
)
from .qrz import QrzKeyError, UploadResult, get_api_key
from .ranking import rank
from .review import ConsolePrompter, ReviewView, default_call, run_review
from .results import ResultRow, write_results
from .scanner import Recording, _copy_original, scan
from .timeutil import to_utc
from .transcriber import transcribe_all

DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / "config.toml"
HISTORY_NAME = "history.db"
RESULTS_DIR_NAME = "results"
_CALLSIGN = re.compile(CALLSIGN_RE)
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"

Ask = Callable[[str], str]
ChooseRow = Callable[[Recording, Sequence[LogRow]], Optional[LogRow]]
AskFreqMode = Callable[[Recording], Optional[tuple]]


# ---------------------------------------------------------------- helpers

def safe_input(prompt: str) -> str:
    """input() that treats end of input as 'no' (or quit at the review prompt)."""
    try:
        return input(prompt)
    except EOFError:
        return "q" if "quit" in prompt or "[q]uit" in prompt else ""


def file_hash(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def log_candidates(rows: Sequence[LogRow]) -> list[Candidate]:
    """Candidates from DV station callsigns. Strings that do not fit the
    callsign pattern are dropped, and so is a duplicate call."""
    found: list[Candidate] = []
    seen: set[str] = set()
    repeaters = {base_call(r.repeater_call) for r in rows if r.repeater_call}
    for row in rows:
        if row.mode.upper() != "DV":
            continue
        for raw in row.station_calls:
            call = base_call(raw)
            # Layout B often glues the repeater module letter on, as in
            # "/KC0CVUB" for repeater KC0CVU module B. That is not a station.
            if any(len(call) == len(r) + 1 and call.startswith(r)
                   for r in repeaters):
                continue
            if _CALLSIGN.fullmatch(call) and call not in seen:
                seen.add(call)
                found.append(Candidate(call, "log", None))
    return found


def rows_agree(rows: Sequence[LogRow]) -> bool:
    """True when all rows have the same frequency (within 1 kHz) and mode."""
    first = rows[0]
    return all(
        abs(r.frequency_mhz - first.frequency_mhz) <= FREQ_TOLERANCE_MHZ
        and r.mode.upper() == first.mode.upper()
        for r in rows)


@dataclass
class Resolved:
    """A recording with the log rows it matched (empty if asked by hand)."""
    rec: Recording
    rows: tuple[LogRow, ...]  # nearest first; one contact
    freq_mhz: float
    mode: str

    @property
    def time_local(self) -> datetime:
        return self.rows[0].time_local if self.rows else self.rec.start_local


def _default_choose_row(ask: Ask, out: Callable[[str], None]) -> ChooseRow:
    def choose(rec: Recording, rows: Sequence[LogRow]) -> Optional[LogRow]:
        out(f"{rec.path.name}: nearby log rows differ in frequency or mode.")
        for i, r in enumerate(rows, 1):
            out(f"  {i}. {r.time_local.strftime(TIME_FORMAT)} "
                f"{r.frequency_mhz} MHz {r.mode} {r.direction}")
        text = ask("Row number (blank skips this recording): ").strip()
        if text.isdigit() and 1 <= int(text) <= len(rows):
            return rows[int(text) - 1]
        return None
    return choose


def _default_ask_freq_mode(ask: Ask, out: Callable[[str], None]) -> AskFreqMode:
    def prompt(rec: Recording) -> Optional[tuple]:
        out(f"{rec.path.name}: no log row within the match window.")
        text = ask("Frequency MHz (blank skips this recording): ").strip()
        try:
            freq = float(text)
        except ValueError:
            return None
        mode = ask("Mode (for example FM or DV): ").strip().upper()
        return (freq, mode) if mode else None
    return prompt


def resolve_recording(
    rec: Recording, rows: Sequence[LogRow], cfg: Config,
    choose_row: ChooseRow, ask_freq_mode: AskFreqMode, ask_when_none: bool,
) -> tuple[Optional[Resolved], str]:
    """Match one recording. Returns (resolved, why) where why is "" when
    resolved, "none" when no row or answer, "declined" when the operator
    skipped an ambiguous choice."""
    m = match(rec.start_local, rows, cfg.match_window)
    if m.kind == "single":
        r = m.rows[0]
        return Resolved(rec, m.rows, r.frequency_mhz, r.mode), ""
    if m.kind == "ambiguous":
        if rows_agree(m.rows):  # one contact seen in several log files
            r = m.rows[0]
            return Resolved(rec, m.rows, r.frequency_mhz, r.mode), ""
        chosen = choose_row(rec, m.rows)
        if chosen is None:
            return None, "declined"
        return Resolved(rec, (chosen,), chosen.frequency_mhz, chosen.mode), ""
    # No row in the window. Such a recording can never be eligible (no TX row
    # near it), so the answer only matters when unconfirmed ones are listed.
    if not ask_when_none:
        return None, "none"
    answer = ask_freq_mode(rec)
    if answer is None:
        return None, "none"
    return Resolved(rec, (), float(answer[0]), str(answer[1]).upper()), ""


@dataclass
class RunReport:
    found: int = 0
    duplicates_skipped: int = 0
    already_added: int = 0
    excluded: int = 0
    unresolved: int = 0
    unassociated_clips: int = 0
    added: int = 0
    skipped: int = 0
    flagged: int = 0
    failed: int = 0
    transcribe_errors: list[str] = field(default_factory=list)
    results_path: Optional[Path] = None
    cleanup_deleted: int = 0

    def lines(self) -> list[str]:
        base = self._counts()
        if self.results_path is not None:
            base.append(f"  Results file: {self.results_path}")
        return base

    def _counts(self) -> list[str]:
        return [
            "Run report",
            f"  Recordings found:                       {self.found}",
            f"  Duplicates skipped:                     {self.duplicates_skipped}",
            f"  Already added in an earlier run:        {self.already_added}",
            f"  Excluded (no operator transmission):    {self.excluded}",
            f"  Not resolved (match choice declined):   {self.unresolved}",
            f"  Unassociated VoiceTx clips:             {self.unassociated_clips}",
            f"  Added:                                  {self.added}",
            f"  Skipped:                                {self.skipped}",
            f"  Flagged:                                {self.flagged}",
            f"  Failed:                                 {self.failed}",
        ]


class _TrackingHistory:
    """Wraps History and remembers what this run recorded, so the results
    file and cleanup know each recording's outcome."""

    def __init__(self, inner: History) -> None:
        self._inner = inner
        self.outcomes: dict[tuple[str, str], list[dict]] = {}

    def record(self, recording, content_hash, status, **kwargs) -> None:
        self._inner.record(recording, content_hash, status, **kwargs)
        self.outcomes.setdefault((recording, content_hash), []).append(
            {"status": status, **kwargs})

    def __getattr__(self, name):
        return getattr(self._inner, name)


_FINAL_STATUSES = ("added", "skipped")


class _NoUpload:
    """Stand-in uploader for dry runs. It must never be called."""
    def upload(self, adif: str) -> UploadResult:  # pragma: no cover
        raise RuntimeError("upload attempted in dry-run mode")


# ---------------------------------------------------------------- pipeline

def run(
    args: argparse.Namespace, cfg: Config, config_path: Path, *,
    ask: Ask, out: Callable[[str], None],
    prompter=None, choose_row: Optional[ChooseRow] = None,
    ask_freq_mode: Optional[AskFreqMode] = None,
    transcriber_factory: Optional[Callable[[Config], object]] = None,
    uploader_factory: Optional[Callable[[Config], object]] = None,
    lookup_factory: Optional[Callable[[], object]] = None,
) -> tuple[int, RunReport]:
    report = RunReport()
    choose_row = choose_row or _default_choose_row(ask, out)
    ask_freq_mode = ask_freq_mode or _default_ask_freq_mode(ask, out)

    # 1. Scan and parse.
    if not cfg.recordings_dir.is_dir():
        out(f"Recordings folder not found: {cfg.recordings_dir}")
        return 2, report
    voice = scan(cfg.recordings_dir)
    tx_scan = scan(cfg.voicetx_dir) if cfg.voicetx_dir.is_dir() else None
    parsed = parse_logs(cfg.logs_dir) if cfg.logs_dir.is_dir() else None
    if parsed is None:
        out(f"Log folder not found: {cfg.logs_dir}")
        return 2, report
    report.found = voice.recordings_found
    report.duplicates_skipped = voice.duplicates_skipped
    out(f"Found {report.found} recordings, skipped {report.duplicates_skipped} "
        f"duplicate copies, read {len(parsed.rows)} log rows.")
    for c in voice.name_conflicts:
        out(f"Name conflict (kept): {c.path.name} differs from {c.original.name}")
    for u in voice.unsupported:
        out(f"Unsupported file skipped: {u.path.name} ({u.reason})")
    if parsed.warnings:
        out(f"{len(parsed.warnings)} log warnings; first: {parsed.warnings[0]}")
    tx_clips = list(tx_scan.recordings) if tx_scan else []

    history = History(config_path.parent / HISTORY_NAME)
    try:
        return _run_with_history(
            args, cfg, voice.recordings, tx_clips, parsed.rows, history, report,
            base_dir=config_path.parent, voice_dups=voice.duplicates,
            tx_dups=tx_scan.duplicates if tx_scan else (),
            log_warnings=parsed.warnings,
            ask=ask, out=out, prompter=prompter, choose_row=choose_row,
            ask_freq_mode=ask_freq_mode,
            transcriber_factory=transcriber_factory,
            uploader_factory=uploader_factory, lookup_factory=lookup_factory)
    finally:
        history.close()


def _run_with_history(
    args, cfg: Config, recordings: Sequence[Recording],
    tx_clips: list[Recording], rows: list[LogRow], history: History,
    report: RunReport, *, base_dir: Path, voice_dups, tx_dups, log_warnings,
    ask, out, prompter, choose_row, ask_freq_mode,
    transcriber_factory, uploader_factory, lookup_factory,
) -> tuple[int, RunReport]:
    # 2. Skip recordings already added (history keyed by content hash).
    hashes: dict[Path, str] = {}
    todo: list[Recording] = []
    for rec in recordings:
        h = file_hash(rec.path)
        hashes[rec.path] = h
        if not args.reprocess and history.was_added(h):
            report.already_added += 1
        else:
            todo.append(rec)

    # 3. Match each recording to a log row.
    resolved: dict[Path, Resolved] = {}
    no_row_recs: list[Recording] = []
    declined_recs: list[Recording] = []
    for rec in todo:
        res, why = resolve_recording(rec, rows, cfg, choose_row, ask_freq_mode,
                                     args.include_unconfirmed)
        if res is not None:
            resolved[rec.path] = res
        elif why == "declined":
            report.unresolved += 1
            declined_recs.append(rec)
        else:
            no_row_recs.append(rec)
    no_row = len(no_row_recs)
    collapsed = sum(1 for r in resolved.values() if len(r.rows) > 1)
    if collapsed:
        out(f"{collapsed} recordings matched the same contact in several log "
            "files (same frequency and mode), treated as one contact.")

    # 4. Eligibility gate.
    matched_recs = [r.rec for r in resolved.values()]
    freq_of = {p: r.freq_mhz for p, r in resolved.items()}
    eligible, excluded, _ = split_eligible(
        matched_recs, freq_of, rows, cfg.match_window)
    report.excluded = len(excluded) + no_row
    eligible_paths = {r.path for r in eligible}
    out(f"{len(eligible)} eligible recordings; {report.excluded} excluded "
        "(no operator transmission found).")

    # 5. Associate VoiceTx clips with eligible recordings.
    assoc = associate_voicetx(
        {r.path: r.start_local for r in eligible}, tx_clips, cfg.match_window)
    report.unassociated_clips = len(unassociated_clips(tx_clips, assoc))

    # 6. Candidates from the log (DV rows with a station callsign).
    candidates: dict[Path, list[Candidate]] = {}
    needs_transcript: list[Recording] = []
    for rec in eligible:
        res = resolved[rec.path]
        from_log = log_candidates(res.rows)
        candidates[rec.path] = list(from_log)
        if not from_log:  # voice recording, or DV row with no callsign
            needs_transcript.append(rec)
    if args.include_unconfirmed:
        for rec in excluded:
            candidates[rec.path] = log_candidates(resolved[rec.path].rows)

    # 7. Transcribe everything before the review begins.
    clip_by_path = {c.path: c for lst in assoc.values() for c in lst}
    clips_needed = [clip_by_path[p] for p in clip_by_path]
    to_send = [(r.path, r.length_s) for r in needs_transcript] + \
              [(c.path, c.length_s) for c in clips_needed]
    transcripts: dict[Path, list] = {}
    if args.no_transcribe:
        out(f"Transcribe skipped (--no-transcribe): {len(to_send)} clips not sent.")
    elif to_send:
        summary = presend.summarize((p.name, n) for p, n in to_send)
        if presend.confirm_send(summary, ask=ask):
            factory = transcriber_factory or _default_transcriber
            transcriber = factory(cfg)
            items, names = [], []
            for p, _ in to_send:
                try:
                    pcm, rate = to_mono_16bit(p)
                except AudioError as exc:
                    out(f"Cannot read {p.name}: {exc}")
                    continue
                items.append((str(p), pcm, rate))
                names.append(p)
            results = transcribe_all(items, transcriber, cfg.transcribe_concurrency)
            for p, r in zip(names, results):
                if r.ok:
                    transcripts[p] = r.transcripts
                else:
                    msg = f"{p.name}: {r.error.message}"
                    report.transcribe_errors.append(msg)
                    out(f"Transcribe error for {msg}")
        else:
            out("Transcribe not confirmed: no audio sent.")
    for rec in needs_transcript:
        if rec.path in transcripts:
            candidates[rec.path] += extract_candidates(transcripts[rec.path])
    for rec in eligible:
        for clip in assoc.get(rec.path, []):
            if clip.path in transcripts:
                candidates[rec.path] += extract_candidates(
                    transcripts[clip.path], source="voicetx")

    # 8. Filter with the Ignore_List.
    offered = list(eligible) + (list(excluded) if args.include_unconfirmed else [])
    filtered: dict[Path, list[Candidate]] = {}
    for rec in offered:
        res = resolved[rec.path]
        ignore = build_ignore_list(cfg.own_calls)
        for r in res.rows:
            if r.repeater_call:
                ignore |= build_ignore_list((), r.repeater_call)
        if cfg.channel_list is not None:
            ch = repeater_call_for_frequency(cfg.channel_list, res.freq_mhz)
            if ch:
                ignore |= build_ignore_list((), ch)
        filtered[rec.path] = apply_ignore(candidates.get(rec.path, []), ignore)

    # 9. Look up candidates. Only after the operator confirms.
    lookups: dict[str, LookupResult] = {}
    calls = sorted({c.call for lst in filtered.values() for c in lst})
    if calls:
        out(f"{len(calls)} callsigns to look up on callook.info "
            "(only the callsigns are sent).")
        if ask("Look up these callsigns? [y/N] ").strip().lower() in ("y", "yes"):
            service = (lookup_factory or (lambda: _default_lookup(cfg)))()
            for call in calls:
                lookups[call] = service.lookup(normalize_call(call))
        else:
            out("Lookup not confirmed: candidates stay unknown.")

    # 10. Rank and build the review views.
    views: list[ReviewView] = []
    view_paths: dict[tuple[str, str], list[Path]] = {}
    for rec in offered:
        view_paths.setdefault((rec.path.name, hashes[rec.path]), []).append(rec.path)
        res = resolved[rec.path]
        ranked = rank(filtered[rec.path], lookups)
        local = res.time_local
        views.append(ReviewView(
            recording_name=rec.path.name,
            content_hash=hashes[rec.path],
            local_time=local,
            time_utc=to_utc(local, cfg.utc_offset),
            freq_mhz=res.freq_mhz,
            mode=res.mode,
            ranked=ranked,
            call=default_call(ranked),
            estimated_time=rec.estimated and not res.rows,
            needs_manual_entry=ranked.needs_manual_entry,
            not_confirmed=rec.path not in eligible_paths,
        ))
    views.sort(key=lambda v: (v.time_utc, v.recording_name))

    # 11. Review. The QRZ key is read only when a real upload can happen.
    if views and not args.dry_run:
        try:
            uploader = (uploader_factory or _default_uploader)(cfg)
        except QrzKeyError as exc:
            out(str(exc))
            return 2, report
    else:
        uploader = _NoUpload()
    prompter = prompter or ConsolePrompter(input_fn=ask, output_fn=out)
    station = cfg.own_calls[0]
    tracker = _TrackingHistory(history)
    counts = run_review(views, prompter, uploader, tracker, args.dry_run,
                        station, out)
    report.added, report.skipped = counts.added, counts.skipped
    report.flagged, report.failed = counts.flagged, counts.failed

    cleanup_wanted = getattr(args, "cleanup", False)
    if args.dry_run:
        if cleanup_wanted:
            out("--cleanup is ignored in a dry run: nothing is deleted.")
    else:
        # 12. Results file, written before any cleanup (Req 16.2, 16.6).
        def utc_of(rec: Recording):
            return to_utc(rec.start_local, cfg.utc_offset)

        result_rows: list[ResultRow] = []
        final: set[Path] = {r.path for r in recordings if r not in todo}
        unreviewed = 0
        for v in views:
            key = (v.recording_name, v.content_hash)
            got = tracker.outcomes.get(key)
            if not got:
                unreviewed += 1
                continue
            last = got[-1]
            result_rows.append(ResultRow(
                v.recording_name, last.get("time_utc") or v.time_utc,
                last.get("frequency_mhz", v.freq_mhz), last.get("mode") or v.mode,
                last.get("call"), last["status"]))
        for key, paths in view_paths.items():
            got = tracker.outcomes.get(key, [])
            n_views = sum(1 for v in views
                          if (v.recording_name, v.content_hash) == key)
            if len(got) >= n_views and all(
                    g["status"] in _FINAL_STATUSES for g in got) and got:
                final.update(paths)
        unoffered_excluded = [] if args.include_unconfirmed else list(excluded)
        for rec in unoffered_excluded:
            res = resolved[rec.path]
            result_rows.append(ResultRow(
                rec.path.name, to_utc(res.time_local, cfg.utc_offset),
                res.freq_mhz, res.mode, None, "excluded"))
            final.add(rec.path)
        for rec in no_row_recs:
            result_rows.append(ResultRow(
                rec.path.name, utc_of(rec), None, None, None, "excluded"))
            final.add(rec.path)
        for rec in declined_recs:
            result_rows.append(ResultRow(
                rec.path.name, utc_of(rec), None, None, None, "unresolved"))
        report.results_path = write_results(
            result_rows, base_dir / RESULTS_DIR_NAME)

    for line in report.lines():
        out(line)

    if cleanup_wanted and not args.dry_run:
        if unreviewed:
            out("Review ended early: cleanup skipped, nothing is deleted.")
        else:
            report.cleanup_deleted = _run_cleanup(
                cfg, recordings, tx_clips, voice_dups, tx_dups, log_warnings,
                final, hashes, history, ask=ask, out=out)
    return 0, report


def _copies_by_original(dups: Sequence[Path]) -> dict[Path, list[Path]]:
    mapping: dict[Path, list[Path]] = {}
    for dup in dups:
        original = _copy_original(dup)
        if original is not None:
            mapping.setdefault(original, []).append(dup)
    return mapping


def _run_cleanup(
    cfg: Config, recordings: Sequence[Recording], tx_clips: Sequence[Recording],
    voice_dups: Sequence[Path], tx_dups: Sequence[Path], log_warnings,
    final: set[Path], hashes: dict[Path, str], history: History, *,
    ask: Ask, out: Callable[[str], None],
) -> int:
    """List, confirm and delete. The caller has already written the results
    file and ruled out dry runs and early quits."""
    roots = (cfg.recordings_dir, cfg.voicetx_dir, cfg.logs_dir)
    skip = {w.file for w in log_warnings if w.line is None}
    plan = build_plan(
        recordings=[r.path for r in recordings], final=final,
        voice_copies=_copies_by_original(voice_dups),
        clips=[c.path for c in tx_clips], clip_copies=tx_dups,
        logs=log_files(cfg.logs_dir, skip))
    paths = plan.all_paths
    out("Cleanup: files that can be deleted")
    out(f"  Recordings and duplicate copies: {len(plan.recordings)}")
    out(f"  VoiceTx clips and copies:        {len(plan.clips)}")
    out(f"  Log files and copies:            {len(plan.logs)}")
    out(f"  Recordings kept (not final):     {plan.kept_recordings}")
    if not paths:
        out("Nothing to delete.")
        return 0
    for p in paths:
        out(f"  {p}")
    if ask(f"Delete these {len(paths)} files? [y/N] ").strip().lower() not in (
            "y", "yes"):
        out("Cleanup not confirmed: nothing deleted.")
        return 0
    # Keep each deleted recording's content hash in history first (Req 16.7).
    safe: list[Path] = []
    for p in plan.recordings:
        rec_path = p if p in hashes else _original_of(p, hashes)
        digest = hashes.get(rec_path) if rec_path else None
        if digest is None:
            out(f"Not deleted (unknown content): {p}")
            continue
        if p.exists() and file_hash(p) != digest:
            out(f"Not deleted (changed since it was read): {p}")
            continue
        if not history.was_added(digest) and history.get(
                p.name, digest) is None:
            history.record(p.name, digest, "skipped")
        safe.append(p)
    deleted = delete_paths(safe + plan.clips + plan.logs, roots, out)
    out(f"Deleted {deleted} files.")
    return deleted


def _original_of(copy: Path, hashes: dict[Path, str]) -> Optional[Path]:
    original = _copy_original(copy)
    return original if original in hashes else None


# ----------------------------------------------------- default real edges

def _default_transcriber(cfg: Config):
    from .transcriber import AwsStreamingTranscriber
    return AwsStreamingTranscriber(region=cfg.aws_region, profile=cfg.aws_profile)


def _default_lookup(cfg: Config):
    from .lookup import CallookLookup, CompositeLookup
    return CompositeLookup(CallookLookup(callsign=cfg.own_calls[0]))


def _default_uploader(cfg: Config):
    from .qrz import QrzLogbookClient
    return QrzLogbookClient(
        get_api_key(cfg.own_calls[0], cfg.qrz_keychain_service),
        callsign=cfg.own_calls[0])


# ---------------------------------------------------------------- main

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="callsign-reader",
        description="Find callsigns in radio recordings and add contacts to QRZ.")
    p.add_argument("--config", type=Path, default=DEFAULT_CONFIG,
                   help="config file (default: config.toml in the project folder)")
    p.add_argument("--dry-run", action="store_true",
                   help="review only; never send anything to QRZ")
    p.add_argument("--reprocess", action="store_true",
                   help="include recordings already added in an earlier run")
    p.add_argument("--include-unconfirmed", action="store_true",
                   help="also list recordings with no operator TX, marked not confirmed")
    p.add_argument("--no-transcribe", action="store_true",
                   help="skip Amazon Transcribe entirely (log-only path)")
    p.add_argument("--cleanup", action="store_true",
                   help="after the results file is written, offer to delete "
                        "processed recordings and logs (asks first; ignored "
                        "in a dry run)")
    return p


def main(argv: Optional[Sequence[str]] = None, *, ask: Optional[Ask] = None,
         out: Callable[[str], None] = print, **edges) -> int:
    """Run the tool. ``ask``, ``out`` and ``edges`` (prompter, choose_row,
    ask_freq_mode, transcriber_factory, uploader_factory, lookup_factory) are
    injectable for tests."""
    args = build_parser().parse_args(argv)
    try:
        cfg = load_config(args.config)
    except ConfigError as exc:
        out(f"Config error: {exc}")
        return 2
    code, _ = run(args, cfg, Path(args.config).resolve(),
                  ask=ask or safe_input, out=out, **edges)
    return code


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
