from datetime import datetime, timedelta

from callsign_reader.history import History
from callsign_reader.lookup_types import LookupResult
from callsign_reader.qrz import UploadResult
from callsign_reader.ranking import Ranked, RankedCandidate
from callsign_reader.review import (
    ConsolePrompter, Decision, ReviewView, default_call, render, run_review,
)

UTC = datetime(2026, 10, 27, 18, 30, 0)


def make_view(name="a.wav", call="W1AW", **kw):
    lic = LookupResult("W1AW", "licensed", "Test Op", "CT", None, None)
    ranked = Ranked((RankedCandidate("W1AW", ("transcript", "log"), 0.9, lic),))
    base = dict(recording_name=name, content_hash=name, local_time=UTC - timedelta(hours=7),
                time_utc=UTC, freq_mhz=146.52, mode="FM", ranked=ranked, call=call)
    base.update(kw)
    return ReviewView(**base)


class Script:
    def __init__(self, decisions, confirms=()):
        self.decisions = list(decisions)
        self.confirms = list(confirms)

    def choose(self, view):
        return self.decisions.pop(0)

    def confirm(self, message):
        return self.confirms.pop(0)


class Fake:
    def __init__(self, ok=True):
        self.calls = []
        self.ok = ok

    def upload(self, adif):
        self.calls.append(adif)
        return UploadResult(self.ok, "1", None if self.ok else "bad", "", "OK")


def run(items, decisions, uploader=None, dry_run=False, confirms=()):
    h = History(":memory:")
    up = uploader or Fake()
    counts = run_review(items, Script(decisions, confirms), up, h, dry_run,
                        "N0CALL", out=lambda s: None)
    return counts, up, h


def test_add_uploads_and_records():
    counts, up, h = run([make_view()], [Decision("add")])
    assert counts.added == 1 and len(up.calls) == 1
    assert "STATION_CALLSIGN" in up.calls[0]
    assert h.get("a.wav", "a.wav").status == "added"


def test_dry_run_never_uploads():
    counts, up, _ = run([make_view()], [Decision("add")], dry_run=True)
    assert up.calls == [] and counts.added == 0 and counts.skipped == 1


def test_skip_and_quit():
    items = [make_view("a.wav"), make_view("b.wav"), make_view("c.wav")]
    counts, up, h = run(items, [Decision("skip"), Decision("quit")])
    assert counts.skipped == 1 and up.calls == []
    assert h.get("c.wav", "c.wav") is None and h.get("b.wav", "b.wav") is None


def test_edit_rebuilds_adif_with_manual_source():
    view = make_view(call=None)
    edit = Decision("edit", call="k0abc", freq_mhz=446.0, mode="dv",
                    time_utc=UTC + timedelta(minutes=1))
    counts, up, _ = run([view], [edit, Decision("add")])
    assert counts.added == 1
    assert "<CALL:5>K0ABC" in up.calls[0]
    assert "446.0" in up.calls[0] and "DIGITALVOICE" in up.calls[0]
    assert "183100" in up.calls[0]


def test_missing_field_blocks_upload_and_flags():
    counts, up, h = run([make_view(call=None)], [Decision("add")])
    assert up.calls == [] and counts.flagged == 1
    assert h.get("a.wav", "a.wav").status == "flagged"


def test_upload_failure_is_failed_not_added():
    counts, up, h = run([make_view()], [Decision("add")], Fake(ok=False))
    assert counts.failed == 1 and counts.added == 0
    assert h.get("a.wav", "a.wav").status == "failed"


def test_duplicate_needs_confirmation():
    first, _, h = run([make_view("a.wav")], [Decision("add")])
    up = Fake()
    counts = run_review([make_view("b.wav")], Script([Decision("add")], [False]),
                        up, h, False, "N0CALL", out=lambda s: None)
    assert up.calls == [] and counts.skipped == 1
    counts = run_review([make_view("c.wav")], Script([Decision("add")], [True]),
                        up, h, False, "N0CALL", out=lambda s: None)
    assert counts.added == 1 and len(up.calls) == 1


def test_render_shows_times_sources_and_highlights():
    from callsign_reader.review import with_adif
    v = with_adif(make_view(estimated_time=True, needs_manual_entry=True,
                            not_confirmed=True), "N0CALL")
    text = render(v)
    for needle in ("2026-10-27 11:30:00", "2026-10-27 18:30:00", "transcript, log",
                   "Test Op", "ESTIMATED", "MANUAL ENTRY", "NOT CONFIRMED", "<EOR>"):
        assert needle in text


def test_console_prompter_add_and_default_call():
    answers = iter(["x", "a"])
    p = ConsolePrompter(lambda prompt: next(answers), lambda s: None)
    assert p.choose(make_view()).action == "add"
    assert default_call(make_view().ranked) == "W1AW"
