"""Interactive review loop: show each recording, let the operator decide.

Nothing is uploaded unless the operator chooses ``add`` for that record, and
never in dry-run mode. Every outcome is written to the run history.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Callable, Iterable, Literal, Optional, Protocol

from .adif import BandError, MissingField, build_adif
from .history import History
from .lookup_types import LookupResult
from .qrz import QrzClient
from .ranking import Ranked, RankedCandidate

Action = Literal["add", "edit", "skip", "quit"]
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"


@dataclass(frozen=True)
class ReviewView:
    recording_name: str
    content_hash: str
    local_time: datetime  # radio local time
    time_utc: datetime
    freq_mhz: Optional[float]
    mode: Optional[str]
    ranked: Ranked
    call: Optional[str] = None  # chosen callsign, None until one is chosen
    adif: str = ""  # exact ADIF text that would be sent
    adif_error: Optional[str] = None  # why adif is empty
    estimated_time: bool = False
    needs_manual_entry: bool = False
    not_confirmed: bool = False  # excluded recording shown by include-unconfirmed


@dataclass(frozen=True)
class Decision:
    action: Action
    call: Optional[str] = None
    freq_mhz: Optional[float] = None
    mode: Optional[str] = None
    time_utc: Optional[datetime] = None  # edited time, in UTC


@dataclass(frozen=True)
class ReviewCounts:
    added: int = 0
    skipped: int = 0
    flagged: int = 0
    failed: int = 0


class Prompter(Protocol):
    def choose(self, view: ReviewView) -> Decision: ...

    def confirm(self, message: str) -> bool: ...


def default_call(ranked: Ranked) -> Optional[str]:
    """The call to prefill: the only licensed candidate, else None."""
    licensed = ranked.licensed
    return licensed[0].call if len(licensed) == 1 else None


def with_adif(view: ReviewView, station_callsign: Optional[str]) -> ReviewView:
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


def render(view: ReviewView) -> str:
    """Text shown to the operator for one recording."""
    lines = ["=" * 60, f"Recording: {view.recording_name}"]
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
    lines.append("Candidates:")
    if not view.ranked.ordered:
        lines.append("  (none)")
    for c in view.ranked.ordered:
        conf = "" if c.confidence is None else f" conf {c.confidence:.2f}"
        mark = "*" if c.call == view.call else " "
        lines.append(f" {mark}{c.call}  source: {', '.join(c.sources)}{conf}")
        lines.append(f"     {_fmt_lookup(c.lookup)}")
    lines.append(f"Chosen call: {view.call or '(none)'}")
    if view.adif:
        lines.append(f"ADIF: {view.adif}")
    else:
        lines.append(f"ADIF: cannot build ({view.adif_error or 'unknown reason'})")
    return "\n".join(lines)


class ConsolePrompter:
    """Ask on the terminal. ``input_fn`` and ``output_fn`` allow scripting."""

    def __init__(self, input_fn: Callable[[str], str] = input,
                 output_fn: Callable[[str], None] = print) -> None:
        self._in = input_fn
        self._out = output_fn

    def choose(self, view: ReviewView) -> Decision:
        self._out(render(view))
        while True:
            answer = self._in("[a]dd / [e]dit / [s]kip / [q]uit: ").strip().lower()
            if answer in ("a", "add"):
                return Decision("add")
            if answer in ("s", "skip"):
                return Decision("skip")
            if answer in ("q", "quit"):
                return Decision("quit")
            if answer in ("e", "edit"):
                return self._edit()
            self._out("Please answer a, e, s or q.")

    def _edit(self) -> Decision:
        call = self._in("Callsign (blank keeps): ").strip().upper() or None
        freq = self._ask("Frequency MHz (blank keeps): ", float)
        mode = self._in("Mode (blank keeps): ").strip().upper() or None
        time_utc = self._ask(
            "UTC time YYYY-MM-DD HH:MM:SS (blank keeps): ",
            lambda t: datetime.strptime(t, TIME_FORMAT))
        return Decision("edit", call, freq, mode, time_utc)

    def _ask(self, prompt: str, parse: Callable[[str], object]):
        while True:
            text = self._in(prompt).strip()
            if not text:
                return None
            try:
                return parse(text)
            except ValueError:
                self._out("Could not read that value, try again.")

    def confirm(self, message: str) -> bool:
        return self._in(f"{message} [y/N]: ").strip().lower() in ("y", "yes")


def _apply_edit(view: ReviewView, d: Decision) -> ReviewView:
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
    items: Iterable[ReviewView],
    prompter: Prompter,
    uploader: QrzClient,
    history: History,
    dry_run: bool,
    station_callsign: Optional[str],
    out: Callable[[str], None] = print,
) -> ReviewCounts:
    """Review each item in turn. Returns counts of the outcomes recorded."""
    added = skipped = flagged = failed = 0

    def record(view: ReviewView, status: str) -> None:
        history.record(view.recording_name, view.content_hash, status,
                       call=view.call, time_utc=view.time_utc,
                       frequency_mhz=view.freq_mhz, mode=view.mode)

    for item in items:
        view = with_adif(item, station_callsign)
        while True:
            decision = prompter.choose(view)
            if decision.action == "edit":
                view = with_adif(_apply_edit(view, decision), station_callsign)
                continue
            break

        if decision.action == "quit":
            break
        if decision.action == "skip":
            record(view, "skipped")
            skipped += 1
            continue
        if decision.action != "add":
            continue  # unknown action: never upload

        # Only an explicit add reaches this point.
        try:
            adif = build_adif(view.call, view.time_utc, view.freq_mhz,
                              view.mode, station_callsign)
        except (MissingField, BandError) as exc:
            field = getattr(exc, "field", None)
            out(f"Cannot upload {view.recording_name}: "
                + (f"missing field {field}" if field else str(exc)))
            record(view, "flagged")
            flagged += 1
            continue

        if dry_run:
            out(f"Dry run: {view.recording_name} not sent. ADIF: {adif}")
            record(view, "skipped")
            skipped += 1
            continue

        if history.already_uploaded(view.call, view.time_utc, view.freq_mhz):
            msg = (f"Warning: {view.call} at {view.time_utc.strftime(TIME_FORMAT)} "
                   f"UTC on {view.freq_mhz} MHz was already uploaded. Upload again?")
            confirm = getattr(prompter, "confirm", None)
            if confirm is None or not confirm(msg):
                out("Duplicate not uploaded.")
                record(view, "skipped")
                skipped += 1
                continue

        try:
            result = uploader.upload(adif)
        except MissingField as exc:
            out(f"Cannot upload {view.recording_name}: missing field {exc.field}")
            record(view, "flagged")
            flagged += 1
            continue
        except Exception as exc:  # leave unlogged, show why
            out(f"Upload failed for {view.recording_name}: {type(exc).__name__}")
            record(view, "failed")
            failed += 1
            continue
        if result.ok:
            out(f"Added {view.recording_name} ({view.call}).")
            record(view, "added")
            added += 1
        else:
            out(f"Upload failed for {view.recording_name}: "
                f"{result.reason or 'unknown reason'}. Left unlogged.")
            record(view, "failed")
            failed += 1

    return ReviewCounts(added, skipped, flagged, failed)
