"""Wiring tests for the CLI. Every network edge is a fake."""
import wave
from pathlib import Path

import pytest

from callsign_reader.callsign_parser import Transcript
from callsign_reader.cli import main
from callsign_reader.history import History
from callsign_reader.lookup_types import LookupResult
from callsign_reader.review import Decision

HEADER = ("Type,TX/RX,Date,Frequency,Mode,My Latitude,My Longitude,My Altitude,"
          "RF Power,S Meter,RPT Call Sign,TX Call Sign,RX Call Sign\n")


def wav(path: Path, seconds: float = 2.0, fill: int = 0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(bytes([fill, 0]) * int(8000 * seconds))


def log_line(direction, when, freq="146.520000", mode="FM", rpt="", tx="", rx=""):
    return f"RF,{direction},{when},{freq},{mode},,,,,,{rpt},{tx},{rx}\n"


class Env:
    def __init__(self, tmp: Path):
        self.root = tmp
        (tmp / "logs").mkdir()
        (tmp / "config.toml").write_text(
            'own_calls = ["N0CALL"]\nradio_utc_offset_hours = -7\n'
            'recordings_dir = "rec"\nvoicetx_dir = "tx"\nlogs_dir = "logs"\n')
        (tmp / "tx").mkdir()
        self.views = []
        self.sent = []
        self.looked_up = []
        self.answers = {"Send audio": "y", "Look up": "y"}

    def log(self, name, *lines):
        (self.root / "logs" / name).write_text(HEADER + "".join(lines))

    def rec(self, stamp, fill=0):
        wav(self.root / "rec" / f"{stamp}B.wav", fill=fill)

    def ask(self, prompt):
        for key, value in self.answers.items():
            if key in prompt:
                return value
        return ""

    def run(self, *flags, transcripts=None, **edges):
        env = self
        out = []

        class Prompter:
            def choose(self, view):
                env.views.append(view)
                return Decision("skip")

            def confirm(self, message):
                return False

        class Transcriber:
            def transcribe(self, pcm, rate):
                env.sent.append(len(pcm))
                return transcripts or []

        class Lookup:
            def lookup(self, call):
                env.looked_up.append(call)
                return LookupResult(call, "licensed", "Op", "CO", None, None)

        edges.setdefault("prompter", Prompter())
        edges.setdefault("transcriber_factory", lambda cfg: Transcriber())
        edges.setdefault("lookup_factory", lambda: Lookup())
        code = main(["--config", str(self.root / "config.toml"), *flags],
                    ask=self.ask, out=out.append, **edges)
        return code, "\n".join(out)


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def spoken(text):
    return [Transcript([(text, 0.9)])]


def test_fm_recording_is_transcribed_and_reviewed(env):
    env.log("a.csv", log_line("TX", "10/27/2026 12:00:05"))
    env.rec("20261027_120000")
    code, text = env.run("--dry-run", transcripts=spoken("w one a w"))
    assert code == 0
    assert len(env.sent) == 1
    (view,) = env.views
    assert view.call == "W1AW" and view.freq_mhz == 146.52 and view.mode == "FM"
    assert view.ranked.ordered[0].sources == ("transcript",)
    assert env.looked_up == ["W1AW"]
    # radio local 12:00:05 at offset -7 is 19:00:05 UTC
    assert view.time_utc.hour == 19
    assert "Skipped:                                1" in text


def test_dv_log_callsign_skips_transcriber_and_filters(env):
    env.log("a.csv",
            log_line("TX", "10/27/2026 12:00:05", "145.600000", "DV",
                     rpt="W0ABC B", tx="N0CALL", rx="N0XYZ X"))
    env.rec("20261027_120000")
    code, _ = env.run("--dry-run")
    assert code == 0
    assert env.sent == []
    (view,) = env.views
    assert [c.call for c in view.ranked.ordered] == ["N0XYZ"]
    assert view.ranked.ordered[0].sources == ("log",)


def test_dv_without_station_call_is_transcribed(env):
    env.log("a.csv", log_line("TX", "10/27/2026 12:00:05", "145.600000", "DV"))
    env.rec("20261027_120000")
    env.run("--dry-run", transcripts=spoken("k d zero x y z"))
    assert len(env.sent) == 1


def test_ambiguous_rows_that_agree_collapse_without_prompt(env):
    env.log("a.csv", log_line("TX", "10/27/2026 12:00:03"))
    env.log("b.csv", log_line("TX", "10/27/2026 12:00:06"))
    env.rec("20261027_120000")

    def boom(rec, rows):
        raise AssertionError("operator must not be asked")

    code, text = env.run("--dry-run", "--no-transcribe", "--review-all", choose_row=boom)
    assert code == 0
    assert len(env.views) == 1
    assert "treated as one contact" in text


def test_ambiguous_rows_that_differ_ask_operator(env):
    env.log("a.csv", log_line("TX", "10/27/2026 12:00:03"))
    env.log("b.csv", log_line("TX", "10/27/2026 12:00:06", "146.940000", "FM"))
    env.rec("20261027_120000")
    seen = []

    def choose(rec, rows):
        seen.append(len(rows))
        return rows[1]

    env.run("--dry-run", "--no-transcribe", "--review-all", choose_row=choose)
    assert seen == [2]
    assert env.views[0].freq_mhz == 146.94


def test_excluded_counted_not_transcribed_not_offered(env):
    env.log("a.csv", log_line("RX", "10/27/2026 12:00:05"))
    env.rec("20261027_120000")
    code, text = env.run("--dry-run")
    assert env.sent == [] and env.views == []
    assert "Excluded (no operator transmission):    1" in text


def test_include_unconfirmed_lists_marked(env):
    env.log("a.csv", log_line("RX", "10/27/2026 12:00:05"))
    env.rec("20261027_120000")
    env.run("--dry-run", "--include-unconfirmed", "--review-all")
    assert env.sent == []
    assert env.views[0].not_confirmed is True


def test_no_match_asks_for_freq_and_mode_when_listing_unconfirmed(env):
    env.log("a.csv", log_line("TX", "10/27/2026 18:00:00"))
    env.rec("20261027_120000")
    asked = []

    def ask_fm(rec):
        asked.append(rec.path.name)
        return (146.52, "fm")

    env.run("--dry-run", "--include-unconfirmed", "--review-all",
            ask_freq_mode=ask_fm)
    assert asked == ["20261027_120000B.wav"]
    assert env.views[0].mode == "FM" and env.views[0].not_confirmed


def test_voicetx_clip_associated_and_unassociated_counted(env):
    env.log("a.csv", log_line("TX", "10/27/2026 12:00:05"))
    env.rec("20261027_120000")
    import os, time
    near = env.root / "tx" / "near.wav"
    far = env.root / "tx" / "far.wav"
    wav(near)
    wav(far)
    base = time.mktime((2026, 10, 27, 12, 0, 2, 0, 0, -1)) + 2.0  # start = mtime-2s
    os.utime(near, (base, base))
    os.utime(far, (base + 36000, base + 36000))
    code, text = env.run("--dry-run", transcripts=spoken("w one a w"))
    assert len(env.sent) == 2  # recording + associated clip
    sources = {s for c in env.views[0].ranked.ordered for s in c.sources}
    assert sources == {"transcript", "voicetx"}
    assert "Unassociated VoiceTx clips:             1" in text


def test_no_transcribe_never_builds_transcriber(env):
    env.log("a.csv", log_line("TX", "10/27/2026 12:00:05"))
    env.rec("20261027_120000")

    def boom(cfg):
        raise AssertionError("transcriber must not be built")

    code, _ = env.run("--dry-run", "--no-transcribe", "--review-all",
                       transcriber_factory=boom)
    assert code == 0 and len(env.views) == 1


def test_declined_confirmation_sends_no_audio(env):
    env.answers["Send audio"] = "n"
    env.log("a.csv", log_line("TX", "10/27/2026 12:00:05"))
    env.rec("20261027_120000")
    env.run("--dry-run")
    assert env.sent == []


def test_declined_lookup_leaves_candidates_unknown(env):
    env.answers["Look up"] = "n"
    env.log("a.csv", log_line("TX", "10/27/2026 12:00:05", "145.600000", "DV",
                              rx="N0XYZ"))
    env.rec("20261027_120000")
    env.run("--dry-run")
    assert env.looked_up == []
    assert env.views[0].ranked.ordered[0].lookup.status == "unknown"


def test_history_skips_added_unless_reprocess(env):
    env.log("a.csv", log_line("TX", "10/27/2026 12:00:05"))
    env.rec("20261027_120000")
    from callsign_reader.cli import file_hash
    h = file_hash(env.root / "rec" / "20261027_120000B.wav")
    with History(env.root / "history.db") as hist:
        hist.record("20261027_120000B.wav", h, "added", call="W1AW")
    _, text = env.run("--dry-run", "--no-transcribe", "--review-all")
    assert env.views == []
    assert "Already added in an earlier run:        1" in text
    env.run("--dry-run", "--no-transcribe", "--review-all", "--reprocess")
    assert len(env.views) == 1


def test_dry_run_never_builds_uploader(env):
    env.log("a.csv", log_line("TX", "10/27/2026 12:00:05"))
    env.rec("20261027_120000")

    def boom(cfg):
        raise AssertionError("key must not be fetched in dry run")

    code, _ = env.run("--dry-run", "--no-transcribe", "--review-all",
                      uploader_factory=boom)
    assert code == 0


def test_missing_config_value_stops(tmp_path):
    (tmp_path / "config.toml").write_text('own_calls = ["N0CALL"]\n')
    out = []
    code = main(["--config", str(tmp_path / "config.toml")], out=out.append)
    assert code == 2 and "radio_utc_offset_hours" in "\n".join(out)


def test_repeater_with_glued_module_letter_is_not_a_candidate():
    from datetime import datetime

    from callsign_reader.cli import log_candidates
    from callsign_reader.logparser import LogRow
    row = LogRow(datetime(2026, 11, 6, 12, 0), 446.9125, "DV", "TX", "KC0CVU B",
                 ("KC0CVUB", "N0XYZ"), "a.csv", 2)
    assert [c.call for c in log_candidates([row])] == ["N0XYZ"]


def test_end_of_input_quits_review_prompt(monkeypatch):
    from callsign_reader import cli

    def eof(prompt):
        raise EOFError

    monkeypatch.setattr("builtins.input", eof)
    assert cli.safe_input("[a]dd / [e]dit / [s]kip / [q]uit: ") == "q"
    assert cli.safe_input("Look up these callsigns? [y/N] ") == ""


def _transcripts_files(env):
    return sorted((env.root / "results").glob("transcripts_*.csv"))


def _read_csv(path):
    import csv
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.reader(f))


def test_save_transcripts_writes_every_alternative_in_dry_run(env):
    env.log("a.csv", log_line("TX", "10/27/2026 12:00:05"))
    env.rec("20261027_120000")
    t = [Transcript([("w one a w", 0.9), ("=bad", 0.4)])]
    code, text = env.run("--dry-run", "--save-transcripts", transcripts=t)
    assert code == 0
    (path,) = _transcripts_files(env)
    assert str(path) in text and "conversation text" in text
    rows = _read_csv(path)
    assert rows[0] == ["recording", "source", "alternative_index", "text",
                       "confidence", "error"]
    assert rows[1:] == [
        ["20261027_120000B.wav", "voice", "0", "w one a w", "0.9", ""],
        ["20261027_120000B.wav", "voice", "1", "'=bad", "0.4", ""],
    ]


def test_save_transcripts_empty_clip_row(env):
    env.log("a.csv", log_line("TX", "10/27/2026 12:00:05"))
    env.rec("20261027_120000")
    env.run("--dry-run", "--save-transcripts", transcripts=[])
    (path,) = _transcripts_files(env)
    assert _read_csv(path)[1] == ["20261027_120000B.wav", "voice", "", "", "", ""]


def test_save_transcripts_failed_clip_row_has_error(env):
    env.log("a.csv", log_line("TX", "10/27/2026 12:00:05"))
    env.rec("20261027_120000")

    class Boom:
        def transcribe(self, pcm, rate):
            raise RuntimeError("nope")

    env.run("--dry-run", "--save-transcripts",
            transcriber_factory=lambda cfg: Boom())
    (path,) = _transcripts_files(env)
    row = _read_csv(path)[1]
    assert row[:2] == ["20261027_120000B.wav", "voice"] and "nope" in row[5]


def test_save_transcripts_marks_voicetx_source_and_never_overwrites(env):
    import os, time
    env.log("a.csv", log_line("TX", "10/27/2026 12:00:05"))
    env.rec("20261027_120000")
    near = env.root / "tx" / "near.wav"
    wav(near)
    base = time.mktime((2026, 10, 27, 12, 0, 2, 0, 0, -1)) + 2.0
    os.utime(near, (base, base))
    env.run("--dry-run", "--save-transcripts", transcripts=spoken("w one a w"))
    env.run("--dry-run", "--save-transcripts", transcripts=spoken("w one a w"))
    files = _transcripts_files(env)
    assert len(files) == 2
    assert {r[1] for r in _read_csv(files[0])[1:]} == {"voice", "voicetx"}


def test_without_flag_no_transcripts_file(env):
    env.log("a.csv", log_line("TX", "10/27/2026 12:00:05"))
    env.rec("20261027_120000")
    code, text = env.run("--dry-run", transcripts=spoken("w one a w"))
    assert _transcripts_files(env) == []
    assert "Transcripts file" not in text
