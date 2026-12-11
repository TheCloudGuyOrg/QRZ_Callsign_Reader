"""Interactive review loop: one view per contact session.

A session groups the recordings of one conversation. The operator sees every
candidate from all of them, numbered, and picks one. Nothing is uploaded
unless the operator chooses ``add`` for that session, and never in dry-run
mode. Every outcome is written to the run history for each recording in the
session.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Iterable, Literal, Optional, Protocol

from .adif import BandError, MissingField, build_adif
from .history import History
from .lookup_types import LookupResult
from .qrz import QrzClient
from .ranking import Ranked, RankedCandidate, preselect

Action = Literal["add", "edit", "skip", "quit", "pick"]
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
MAX_RECORDINGS_SHOWN = 10
REVIEW_PROMPT = "Number = pick call / [a]dd / [e]dit / [s]kip / [q]uit: "


@dataclass(frozen=True)
class SessionRecording:
    name: str
    content_hash: str
    local_time: datetime  # the recording's own start, radio local time
    path: Optional[Path] = None  # file on disk, used for cleanup


@dataclass(frozen=True)
class SessionView:
    recordings: tuple[SessionRecording, ...]  # first one = session start
    local_time: datetime  # session start, radio local time
    time_utc: datetime
    freq_mhz: Optional[float]
    mode: Optional[str]
    ranked: Ranked
    call: Optional[str] = None  # chosen callsign, None until one is chosen
    adif: str = ""  # exact ADIF text that would be sent
    adif_error: Optional[str] = None  # why adif is empty
    estimated_time: bool = False
    needs_manual_entry: bool = False
    not_confirmed: bool = False  # unconfirmed session shown by include-unconfirmed

    @property
    def name(self) -> str:
        """Short label: the first recording's name."""
        return self.recordings[0].name


@dataclass(frozen=True)
class Decision:
    action: Action
    call: Optional[str] = None
    freq_mhz: Optional[float] = None
    mode: Optional[str] = None
    time_utc: Optional[datetime] = None  # edited time, in UTC
    number: Optional[int] = None  # candidate number for "pick" (1-based)


@dataclass(frozen=True)
class ReviewCounts:
    """Session counts."""
    added: int = 0
    skipped: int = 0
    flagged: int = 0
    failed: int = 0

    @property
    def reviewed(self) -> int:
        return self.added + self.skipped + self.flagged + self.failed


@dataclass(frozen=True)
class SessionOutcome:
    view: SessionView  # as it stood when the decision was made
    status: str  # added, skipped, flagged, failed


@dataclass(frozen=True)
class ReviewResult:
    counts: ReviewCounts
    outcomes: list[SessionOutcome] = field(default_factory=list)
    unreviewed: int = 0  # sessions not decided (quit or end of input)


class Prompter(Protocol):
    def choose(self, view: SessionView) -> Decision: ...

    def confirm(self, message: str) -> bool: ...


def default_call(ranked: Ranked) -> Optional[str]:
    """The call to prefill: the only licensed candidate with no near match."""
    return preselect(ranked)


def with_adif(view: SessionView, station_callsign: Optional[str]) -> SessionView:
    """Return ``view`` with its ADIF text rebuilt from its current values."""
    try:
        text = build_adif(view.call, view.time_utc, view.freq_mhz, view.mode,
                          station_callsign)
        return replace(view, adif=text, adif_error=None)
    except MissingField as exc:
        return replace(view, adif="", adif_error=f"missing field {exc.field}")
    except BandError as exc:
        return replace(view, adif="", adif_error=str(exc))


def _fmt_lookup(r: LookupResult) -> str:
    if r.status == "licensed":
        parts = [p for p in (r.name, r.location, r.email) if p]
        return "licensed" + (": " + ", ".join(parts) if parts else "")
    if r.status == "not_found":
        return "not found" + (f" ({r.reason})" if r.reason else "")
    return "unknown" + (f" ({r.reason})" if r.reason else "")


def render(view: SessionView) -> str:
    """Text shown to the operator for one contact session."""
    n = len(view.recordings)
    lines = ["=" * 60,
             f"Contact session: {n} recording{'' if n == 1 else 's'}"]
    if view.estimated_time:
        lines.append("** ESTIMATED TIMESTAMP: check it before adding **")
    if view.needs_manual_entry:
        lines.append("** NEEDS MANUAL ENTRY: no licensed candidate **")
    if view.not_confirmed:
        lines.append("** NOT CONFIRMED AS TALKED TO: no operator TX found **")
    lines.append(f"Local time: {view.local_time.strftime(TIME_FORMAT)}")
    lines.append(f"UTC time:   {view.time_utc.strftime(TIME_FORMAT)}")
    freq = "?" if view.freq_mhz is None else f"{view.freq_mhz} MHz"
    lines.append(f"Frequency:  {freq}")
    lines.append(f"Mode:       {view.mode or '?'}")
    lines.append("Recordings:")
    for r in view.recordings[:MAX_RECORDINGS_SHOWN]:
        lines.append(f"  {r.name}  {r.local_time.strftime(TIME_FORMAT)}")
    if n > MAX_RECORDINGS_SHOWN:
        lines.append(f"  ... and {n - MAX_RECORDINGS_SHOWN} more")
    lines.append("Candidates:")
    if not view.ranked.ordered:
        lines.append("  (none)")
    for i, c in enumerate(view.ranked.ordered, 1):
        conf = "" if c.confidence is None else f" conf {c.confidence:.2f}"
        mark = "*" if c.call == view.call else " "
        lines.append(f" {mark}{i}. {c.call}  source: {', '.join(c.sources)}{conf}")
        lines.append(f"      {_fmt_lookup(c.lookup)}")
    for a, b in view.ranked.conflicts:
        lines.append(f"** WARNING: {a} and {b} look alike: check which is right **")
    if view.call:
        lines.append(f"Selected call: {view.call}")
    else:
        lines.append("Selected call: (none) - choose a number")
    if view.adif:
        lines.append(f"ADIF: {view.adif}")
    else:
        lines.append(f"ADIF: cannot build ({view.adif_error or 'unknown reason'})")
    return "\n".join(lines)


class ConsolePrompter:
    """Ask on the terminal. ``input_fn`` and ``output_fn`` allow scripting.

    End of input counts as quit at the review prompt and as a blank answer
    anywhere else, so no prompt can loop forever.
    """

    def __init__(self, input_fn: Callable[[str], str] = input,
                 output_fn: Callable[[str], None] = print) -> None:
        self._in = input_fn
        self._out = output_fn

    def _read(self, prompt: str) -> str:
        try:
            return self._in(prompt)
        except EOFError:
            return "q" if "[q]uit" in prompt else ""

    def choose(self, view: SessionView) -> Decision:
        self._out(render(view))
        count = len(view.ranked.ordered)
        while True:
            answer = self._read(REVIEW_PROMPT).strip().lower()
            if answer.isdigit():
                if 1 <= int(answer) <= count:
                    return Decision("pick", number=int(answer))
                self._out(f"There is no candidate {answer}. "
                          f"Choose 1 to {count}." if count
                          else "There are no candidates. Use e to type a callsign.")
                continue
            if answer in ("a", "add"):
                if not view.call:
                    self._out("No callsign is selected: type a candidate "
                              "number, or e to enter one.")
                    continue
                return Decision("add")
            if answer in ("s", "skip"):
                return Decision("skip")
            if answer in ("q", "quit"):
                return Decision("quit")
            if answer in ("e", "edit"):
                return self._edit()
            self._out("Please answer a number, a, e, s or q.")

    def _edit(self) -> Decision:
        call = self._read("Callsign (blank keeps): ").strip().upper() or None
        freq = self._ask("Frequency MHz (blank keeps): ", float)
        mode = self._read("Mode (blank keeps): ").strip().upper() or None
        time_utc = self._ask(
            "UTC time YYYY-MM-DD HH:MM:SS (blank keeps): ",
            lambda t: datetime.strptime(t, TIME_FORMAT))
        return Decision("edit", call, freq, mode, time_utc)

    def _ask(self, prompt: str, parse: Callable[[str], object]):
        while True:
            text = self._read(prompt).strip()
            if not text:
                return None
            try:
                return parse(text)
            except ValueError:
                self._out("Could not read that value, try again.")

    def confirm(self, message: str) -> bool:
        return self._read(f"{message} [y/N]: ").strip().lower() in ("y", "yes")


def _apply_edit(view: SessionView, d: Decision) -> SessionView:
    changes: dict = {}
    ranked = view.ranked
    if d.call:
        call = "".join(d.call.split()).upper()
        existing = [c for c in ranked.ordered if c.call == call]
        if existing:
            merged = replace(existing[0], sources=tuple(dict.fromkeys(
                existing[0].sources + ("manual",))))
            rest = [c for c in ranked.ordered if c.call != call]
            ranked = Ranked(tuple([merged] + rest))
        else:
            manual = RankedCandidate(
                call, ("manual",), None,
                LookupResult(call, "unknown", None, None, None,
                             "entered manually, not looked up"))
            ranked = Ranked((manual,) + ranked.ordered)
        changes.update(call=call, ranked=ranked, needs_manual_entry=False)
    if d.freq_mhz is not None:
        changes["freq_mhz"] = d.freq_mhz
    if d.mode:
        changes["mode"] = d.mode.strip().upper()
    if d.time_utc is not None:
        offset = view.local_time - view.time_utc
        changes.update(time_utc=d.time_utc, local_time=d.time_utc + offset,
                       estimated_time=False)
    return replace(view, **changes)


def run_review(
    items: Iterable[SessionView],
    prompter: Prompter,
    uploader: QrzClient,
    history: History,
    dry_run: bool,
    station_callsign: Optional[str],
    out: Callable[[str], None] = print,
    session_gap: timedelta = timedelta(0),
) -> ReviewResult:
    """Review each session in turn. Sessions after a quit are left unreviewed
    and recorded nowhere. ``session_gap`` widens the duplicate warning to a
    contact of the same call and frequency logged within that time."""
    sessions = list(items)
    added = skipped = flagged = failed = 0
    outcomes: list[SessionOutcome] = []

    def record(view: SessionView, status: str) -> None:
        for r in view.recordings:
            history.record(r.name, r.content_hash, status,
                           call=view.call, time_utc=view.time_utc,
                           frequency_mhz=view.freq_mhz, mode=view.mode)
        outcomes.append(SessionOutcome(view, status))

    for index, item in enumerate(sessions):
        view = with_adif(item, station_callsign)
        while True:
            decision = prompter.choose(view)
            if decision.action == "edit":
                view = with_adif(_apply_edit(view, decision), station_callsign)
                continue
            if decision.action == "pick":
                n = decision.number or 0
                if 1 <= n <= len(view.ranked.ordered):
                    chosen = view.ranked.ordered[n - 1].call
                    view = with_adif(
                        replace(view, call=chosen, needs_manual_entry=False),
                        station_callsign)
                else:
                    out(f"There is no candidate {n}.")
                continue
            break

        if decision.action == "quit":
            return ReviewResult(ReviewCounts(added, skipped, flagged, failed),
                                outcomes, len(sessions) - index)
        if decision.action == "skip":
            record(view, "skipped")
            skipped += 1
            continue
        if decision.action != "add":
            continue  # unknown action: never upload

        # Only an explicit add reaches this point.
        label = view.name
        try:
            adif = build_adif(view.call, view.time_utc, view.freq_mhz,
                              view.mode, station_callsign)
        except (MissingField, BandError) as exc:
            field_name = getattr(exc, "field", None)
            out(f"Cannot upload {label}: "
                + (f"missing field {field_name}" if field_name else str(exc)))
            record(view, "flagged")
            flagged += 1
            continue

        if dry_run:
            out(f"Dry run: {label} not sent. ADIF: {adif}")
            record(view, "skipped")
            skipped += 1
            continue

        exact = history.already_uploaded(view.call, view.time_utc, view.freq_mhz)
        near = (not exact and session_gap > timedelta(0)
                and history.contact_logged_near(
                    view.call, view.time_utc, view.freq_mhz, session_gap))
        if exact or near:
            when = view.time_utc.strftime(TIME_FORMAT)
            if exact:
                msg = (f"Warning: {view.call} at {when} UTC on "
                       f"{view.freq_mhz} MHz was already uploaded. Upload again?")
            else:
                msg = (f"Warning: {view.call} on {view.freq_mhz} MHz was already "
                       f"added within {int(session_gap.total_seconds())} seconds "
                       f"of {when} UTC (likely the same conversation). "
                       "Upload again?")
            confirm = getattr(prompter, "confirm", None)
            if confirm is None or not confirm(msg):
                out("Duplicate not uploaded.")
                record(view, "skipped")
                skipped += 1
                continue

        try:
            result = uploader.upload(adif)
        except MissingField as exc:
            out(f"Cannot upload {label}: missing field {exc.field}")
            record(view, "flagged")
            flagged += 1
            continue
        except Exception as exc:  # leave unlogged, show why
            out(f"Upload failed for {label}: {type(exc).__name__}")
            record(view, "failed")
            failed += 1
            continue
        if result.ok:
            out(f"Added {label} ({view.call}).")
            record(view, "added")
            added += 1
        else:
            out(f"Upload failed for {label}: "
                f"{result.reason or 'unknown reason'}. Left unlogged.")
            record(view, "failed")
            failed += 1

    return ReviewResult(ReviewCounts(added, skipped, flagged, failed),
                        outcomes, 0)
