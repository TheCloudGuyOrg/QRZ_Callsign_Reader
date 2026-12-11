from datetime import datetime, timedelta, timezone

from callsign_reader.history import History
from callsign_reader.lookup_types import LookupResult
from callsign_reader.qrz import UploadResult
from callsign_reader.ranking import Ranked, RankedCandidate
from callsign_reader.review import (
    ConsolePrompter, Decision, SessionRecording, SessionView, default_call,
    render, run_review, with_adif,
)

UTC = datetime(2026, 10, 27, 18, 30, 0)
GAP = timedelta(seconds=300)


def lic(call, name="Test Op"):
    return LookupResult(call, "licensed", name, "CT", None, None)


def cand(call, status="licensed", sources=("transcript",), conf=0.9):
    look = lic(call) if status == "licensed" else LookupResult(
        call, status, None, None, None, None)
    return RankedCandidate(call, sources, conf, look)


def make_view(name="a.wav", call="W1AW", cands=None, extra=(), **kw):
    ranked = Ranked(tuple(cands) if cands is not None
                    else (cand("W1AW", sources=("transcript", "log")),))
    local = UTC - timedelta(hours=7)
    recs = tuple(SessionRecording(n, n, local + timedelta(seconds=10 * i))
                 for i, n in enumerate((name, *extra)))
    base = dict(recordings=recs, local_time=local, time_utc=UTC, freq_mhz=146.52,
                mode="FM", ranked=ranked, call=call)
    base.update(kw)
    return SessionView(**base)


class Script:
    def __init__(self, decisions, confirms=()):
        self.decisions = list(decisions)
        self.confirms = list(confirms)
        self.views = []

    def choose(self, view):
        self.views.append(view)
        return self.decisions.pop(0)

    def confirm(self, message):
        self.last_message = message
        return self.confirms.pop(0)


class Fake:
    def __init__(self, ok=True):
        self.calls = []
        self.ok = ok

    def upload(self, adif):
        self.calls.append(adif)
        return UploadResult(self.ok, "1", None if self.ok else "bad", "", "OK")


def run(items, decisions, uploader=None, dry_run=False, confirms=(), history=None):
    h = history or History(":memory:")
    up = uploader or Fake()
    script = Script(decisions, confirms)
    msgs = []
    result = run_review(items, script, up, h, dry_run, "N0CALL",
                        out=msgs.append, session_gap=GAP)
    return result, up, h, script, msgs


def test_add_uploads_one_adif_and_marks_every_recording():
    view = make_view("a.wav", extra=("b.wav", "c.wav"))
    result, up, h, _, _ = run([view], [Decision("add")])
    assert result.counts.added == 1 and len(up.calls) == 1
    assert "STATION_CALLSIGN" in up.calls[0]
    for name in ("a.wav", "b.wav", "c.wav"):
        e = h.get(name, name)
        assert e.status == "added" and e.call == "W1AW"
        assert e.time_utc == UTC.replace(tzinfo=timezone.utc)
        assert e.frequency_mhz == 146.52
    assert [o.status for o in result.outcomes] == ["added"]


def test_dry_run_never_uploads():
    result, up, h, _, _ = run([make_view()], [Decision("add")], dry_run=True)
    assert up.calls == [] and result.counts.added == 0
    assert result.counts.skipped == 1
    assert h.get("a.wav", "a.wav").status == "skipped"


def test_skip_marks_all_recordings_and_quit_leaves_rest_unreviewed():
    items = [make_view("a.wav", extra=("a2.wav",)), make_view("b.wav"),
             make_view("c.wav")]
    result, up, h, _, _ = run(items, [Decision("skip"), Decision("quit")])
    assert result.counts.skipped == 1 and up.calls == []
    assert result.unreviewed == 2
    assert h.get("a2.wav", "a2.wav").status == "skipped"
    assert h.get("b.wav", "b.wav") is None and h.get("c.wav", "c.wav") is None


def test_pick_by_number_rebuilds_adif_and_shows_again():
    cands = [cand("W1AW"), cand("K0ABC")]
    view = make_view(call=None, cands=cands)
    result, up, h, script, _ = run([view], [Decision("pick", number=2),
                                            Decision("add")])
    assert "<CALL:5>K0ABC" in up.calls[0]
    assert script.views[0].call is None and script.views[1].call == "K0ABC"
    assert "K0ABC" in script.views[1].adif
    assert h.get("a.wav", "a.wav").call == "K0ABC"


def test_edit_rebuilds_adif_with_manual_source():
    view = make_view(call=None)
    edit = Decision("edit", call="k0abc", freq_mhz=446.0, mode="dv",
                    time_utc=UTC + timedelta(minutes=1))
    result, up, _, _, _ = run([view], [edit, Decision("add")])
    assert result.counts.added == 1
    assert "<CALL:5>K0ABC" in up.calls[0]
    assert "446.0" in up.calls[0] and "DIGITALVOICE" in up.calls[0]
    assert "183100" in up.calls[0]


def test_missing_field_blocks_upload_and_flags_with_field_named():
    result, up, h, _, msgs = run([make_view(call=None)], [Decision("add")])
    assert up.calls == [] and result.counts.flagged == 1
    assert any("missing field" in m and "CALL" in m for m in msgs)
    assert h.get("a.wav", "a.wav").status == "flagged"


def test_upload_failure_is_failed_not_added_and_shows_reason():
    result, up, h, _, msgs = run([make_view()], [Decision("add")], Fake(ok=False))
    assert result.counts.failed == 1 and result.counts.added == 0
    assert h.get("a.wav", "a.wav").status == "failed"
    assert any("bad" in m and "unlogged" in m for m in msgs)


def test_duplicate_needs_confirmation():
    _, _, h, _, _ = run([make_view("a.wav")], [Decision("add")])
    up = Fake()
    msgs = []
    r = run_review([make_view("b.wav")], Script([Decision("add")], [False]),
                   up, h, False, "N0CALL", out=msgs.append, session_gap=GAP)
    assert up.calls == [] and r.counts.skipped == 1
    r = run_review([make_view("c.wav")], Script([Decision("add")], [True]),
                   up, h, False, "N0CALL", out=msgs.append, session_gap=GAP)
    assert r.counts.added == 1 and len(up.calls) == 1


def test_tolerant_duplicate_warns_for_same_call_nearby_in_time():
    h = History(":memory:")
    run([make_view("a.wav")], [Decision("add")], history=h)
    later = make_view("b.wav", time_utc=UTC + timedelta(seconds=240))
    up = Fake()
    script = Script([Decision("add")], [False])
    run_review([later], script, up, h, False, "N0CALL", out=lambda s: None,
               session_gap=GAP)
    assert up.calls == []
    assert "same conversation" in script.last_message


def test_tolerant_duplicate_ignores_far_time_other_call_and_other_frequency():
    h = History(":memory:")
    run([make_view("a.wav")], [Decision("add")], history=h)
    far = make_view("b.wav", time_utc=UTC + timedelta(seconds=GAP.seconds + 60))
    other_freq = make_view("c.wav", freq_mhz=147.0)
    other_call = make_view("d.wav", call="K0ABC",
                           cands=[cand("K0ABC")])
    up = Fake()
    script = Script([Decision("add")] * 3, [])  # confirm() would raise if asked
    r = run_review([far, other_freq, other_call], script, up, h, False, "N0CALL",
                   out=lambda s: None, session_gap=GAP)
    assert r.counts.added == 3


def test_history_near_duplicate_within_one_khz():
    with History(":memory:") as h:
        h.record("a.wav", "h1", "added", call="K0ABC", time_utc=UTC,
                 frequency_mhz=146.52)
        near = UTC + timedelta(seconds=100)
        assert h.contact_logged_near(" k0abc/p ", near, 146.5205, GAP)
        assert not h.contact_logged_near("K0ABC", near, 146.53, GAP)
        assert not h.contact_logged_near("K0ABD", near, 146.52, GAP)
        assert not h.contact_logged_near("K0ABC", UTC + GAP * 2, 146.52, GAP)
        h.record("b.wav", "h2", "skipped", call="W1XYZ", time_utc=UTC,
                 frequency_mhz=146.52)
        assert not h.contact_logged_near("W1XYZ", UTC, 146.52, GAP)


def test_render_shows_session_details():
    cands = [cand("KM4PEH", sources=("transcript", "voicetx")), cand("KM4PE")]
    v = with_adif(make_view(call=None, cands=cands, extra=("b.wav",),
                            estimated_time=True, needs_manual_entry=True,
                            not_confirmed=True), "N0CALL")
    text = render(v)
    for needle in ("2026-10-27 11:30:00", "2026-10-27 18:30:00", "a.wav", "b.wav",
                   "1. KM4PEH", "2. KM4PE", "transcript, voicetx", "Test Op",
                   "KM4PEH and KM4PE look alike: check which is right",
                   "ESTIMATED", "MANUAL ENTRY", "NOT CONFIRMED",
                   "Selected call: (none) - choose a number",
                   "ADIF: cannot build"):
        assert needle in text, needle
    chosen = render(with_adif(make_view(), "N0CALL"))
    assert "Selected call: W1AW" in chosen and "<EOR>" in chosen


def scripted(answers, view):
    it = iter(answers)
    out = []
    p = ConsolePrompter(lambda prompt: next(it), out.append)
    return p, out


def test_console_prompter_number_add_and_refusal_without_call():
    view = make_view(call=None, cands=[cand("KM4PEH"), cand("KM4PE")])
    p, out = scripted(["9", "a", "x", "2"], view)
    d = p.choose(view)
    assert d.action == "pick" and d.number == 2
    assert any("no candidate 9" in m.lower() for m in out)
    assert any("No callsign is selected" in m for m in out)
    p, _ = scripted(["a"], view)
    assert p.choose(make_view()).action == "add"
    p, _ = scripted(["s"], view)
    assert p.choose(view).action == "skip"
    p, _ = scripted(["q"], view)
    assert p.choose(view).action == "quit"
    assert default_call(make_view().ranked) == "W1AW"


def test_console_prompter_edit_collects_values():
    view = make_view(call=None)
    p, _ = scripted(["e", "k0abc", "446.0", "dv", ""], view)
    d = p.choose(view)
    assert (d.action, d.call, d.freq_mhz, d.mode, d.time_utc) == (
        "edit", "K0ABC", 446.0, "DV", None)


def test_console_prompter_end_of_input_quits_and_never_loops():
    def eof(prompt):
        raise EOFError

    p = ConsolePrompter(eof, lambda s: None)
    assert p.choose(make_view()).action == "quit"
    assert p.confirm("Upload again?") is False
