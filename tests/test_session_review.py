"""Session review through the CLI: scripted answers, fakes for every edge."""
import csv

import pytest

from callsign_reader.callsign_parser import Transcript
from callsign_reader.cli import main
from callsign_reader.history import History
from callsign_reader.lookup_types import LookupResult
from callsign_reader.qrz import UploadResult
from tests.test_cli import Env, log_line, wav


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


class Uploader:
    def __init__(self):
        self.adifs = []

    def upload(self, adif):
        self.adifs.append(adif)
        return UploadResult(True, "1", None, "", "OK")


class Lookup:
    def lookup(self, call):
        return LookupResult(call, "licensed", "Op", "CO", None, None)


class Script:
    """`ask` that answers the confirmations and feeds review answers in order.
    When the answers run out it behaves like end of input at the review."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.prompts = []

    def __call__(self, prompt):
        self.prompts.append(prompt)
        if "Send audio" in prompt or "Look up" in prompt:
            return "y"
        if "Delete these" in prompt:
            return "n"
        return self.answers.pop(0) if self.answers else (
            "q" if "[q]uit" in prompt else "")


def spoken_by_length(table):
    """Fake Transcriber that answers by audio length in seconds."""
    class T:
        def transcribe(self, pcm, rate):
            return [Transcript([(table[round(len(pcm) / 2 / rate)], 0.9)])]
    return lambda cfg: T()


def three_recordings(env, texts):
    """Three FM recordings of one conversation, 18 s and 100 s after the first."""
    env.log("a.csv", log_line("TX", "10/27/2026 12:00:05"))
    for stamp, secs in (("20261027_120000", 2), ("20261027_120018", 3),
                        ("20261027_120140", 4)):
        wav(env.root / "rec" / f"{stamp}B.wav", seconds=secs)
    return spoken_by_length({2: texts[0], 3: texts[1], 4: texts[2]})


def run_main(env, ask, *flags, **edges):
    out = []
    edges.setdefault("lookup_factory", lambda: Lookup())
    code = main(["--config", str(env.root / "config.toml"), *flags],
                ask=ask, out=out.append, **edges)
    return code, "\n".join(out)


def results_rows(env):
    (path,) = list((env.root / "results").glob("callsigns_*.csv"))
    return list(csv.DictReader(path.open()))


def test_one_session_one_adif_and_every_recording_marked_added(env):
    factory = three_recordings(env, ["w one a w", "w one a w", "w one a w"])
    up, ask = Uploader(), Script(["a"])
    code, text = run_main(env, ask, transcriber_factory=factory,
                          uploader_factory=lambda cfg: up)
    assert code == 0
    assert len(up.adifs) == 1
    assert "<CALL:4>W1AW" in up.adifs[0] and "190005" in up.adifs[0]
    assert text.count("Contact session:") == 1
    assert "3 recordings" in text and "20261027_120140B.wav" in text
    with History(env.root / "history.db") as hist:
        assert hist.counts()["added"] == 3
    rows = results_rows(env)
    assert len(rows) == 3
    assert {r["outcome"] for r in rows} == {"added"}
    assert {r["callsign"] for r in rows} == {"W1AW"}
    assert len({r["time_utc"] for r in rows}) == 1
    assert "Contact sessions found:                 1" in text
    assert "Sessions reviewed:                      1" in text
    # a re-run skips all three recordings
    code, text2 = run_main(env, Script([]), transcriber_factory=factory,
                           uploader_factory=lambda cfg: up)
    assert "Already added in an earlier run:        3" in text2
    assert len(up.adifs) == 1


def test_km4pe_vs_km4peh_conflict_has_no_preselection_and_add_is_refused(env):
    factory = three_recordings(
        env, ["k m four p e", "k m four p e h", "k m four p e"])
    up, ask = Uploader(), Script(["a", "2", "a"])
    code, text = run_main(env, ask, transcriber_factory=factory,
                          uploader_factory=lambda cfg: up)
    assert code == 0
    assert "KM4PE and KM4PEH look alike: check which is right" in text
    assert "Selected call: (none) - choose a number" in text
    assert "No callsign is selected" in text  # first "a" refused
    assert len(up.adifs) == 1
    assert "<CALL:6>KM4PEH" in up.adifs[0]


def test_no_candidate_sessions_are_not_prompted_but_counted_and_written(env):
    env.log("a.csv", log_line("TX", "10/27/2026 12:00:05"),
            log_line("TX", "10/27/2026 14:00:05", "145.600000", "DV", rx="N0XYZ"))
    wav(env.root / "rec" / "20261027_120000B.wav")
    wav(env.root / "rec" / "20261027_120030B.wav", seconds=3)
    wav(env.root / "rec" / "20261027_140000B.wav", seconds=4)
    ask = Script(["s"])
    code, text = run_main(env, ask, "--no-transcribe",
                          uploader_factory=lambda cfg: Uploader())
    assert code == 0
    assert text.count("Contact session:") == 1  # only the DV session
    assert "Contact sessions found:                 2" in text
    assert "Without a callsign:                     1" in text
    assert "run with --save-transcripts to see what was heard, or --review-all" in text
    rows = results_rows(env)
    none = [r for r in rows if r["outcome"] == "no callsign found"]
    assert sorted(r["recording"] for r in none) == [
        "20261027_120000B.wav", "20261027_120030B.wav"]
    assert all(r["callsign"] == "" for r in none)
    assert len(rows) == 3


def test_review_all_shows_no_candidate_sessions_and_accepts_typed_call(env):
    env.log("a.csv", log_line("TX", "10/27/2026 12:00:05"))
    wav(env.root / "rec" / "20261027_120000B.wav")
    # e, then callsign, frequency, mode, time (blank keeps), then add
    ask = Script(["e", "k0abc", "", "", "", "a"])
    code, text = run_main(env, ask, "--no-transcribe", "--review-all",
                          "--dry-run")
    assert code == 0
    assert text.count("Contact session:") >= 1
    assert "Candidates:\n  (none)" in text
    assert "Dry run:" in text and "<CALL:5>K0ABC" in text
    assert "Without a callsign:                     0" in text


def test_end_of_input_stops_cleanly_and_counts_unreviewed(env, monkeypatch):
    env.log("a.csv",
            log_line("TX", "10/27/2026 12:00:05", "145.600000", "DV", rx="N0XYZ"),
            log_line("TX", "10/27/2026 14:00:05", "145.600000", "DV", rx="N0ABC"))
    wav(env.root / "rec" / "20261027_120000B.wav")
    wav(env.root / "rec" / "20261027_140000B.wav", seconds=3)

    def eof(prompt):
        raise EOFError

    monkeypatch.setattr("builtins.input", eof)
    out = []
    # ask=None uses the real safe_input, which sees the EOF
    code = main(["--config", str(env.root / "config.toml"), "--no-transcribe"],
                out=out.append, uploader_factory=lambda cfg: Uploader())
    text = "\n".join(out)
    assert code == 0
    assert "2 sessions left unreviewed" in text
    assert "Not reviewed:                           2" in text
    with History(env.root / "history.db") as hist:
        assert sum(hist.counts().values()) == 0
    assert results_rows(env) == []


def test_blank_match_choice_takes_nearest_row(env):
    env.log("a.csv", log_line("TX", "10/27/2026 12:00:03"),
            log_line("TX", "10/27/2026 12:00:06", "146.940000", "FM"))
    wav(env.root / "rec" / "20261027_120000B.wav")
    ask = Script(["a"])
    seen = []
    orig = ask.__call__

    def watching(prompt):
        seen.append(prompt)
        return orig(prompt) if "Row number" not in prompt else ""

    code, text = run_main(env, watching, "--no-transcribe", "--review-all",
                          "--dry-run")
    assert any("Row number" in p and "nearest" in p for p in seen)
    assert "Frequency:  146.52 MHz" in text


def test_adif_time_is_first_recording_when_later_rows_differ(env):
    """Req 18.3: later recordings have their own log rows, only the first counts."""
    env.log("a.csv", log_line("TX", "10/27/2026 12:00:05"),
            log_line("TX", "10/27/2026 12:00:20"),
            log_line("TX", "10/27/2026 12:01:45"))
    for stamp, secs in (("20261027_120000", 2), ("20261027_120018", 3),
                        ("20261027_120140", 4)):
        wav(env.root / "rec" / f"{stamp}B.wav", seconds=secs)
    factory = spoken_by_length({2: "w one a w", 3: "w one a w", 4: "w one a w"})
    up = Uploader()
    code, text = run_main(env, Script(["a"]), transcriber_factory=factory,
                          uploader_factory=lambda cfg: up)
    assert code == 0 and len(up.adifs) == 1
    assert "190005" in up.adifs[0]
    assert "190020" not in up.adifs[0] and "190145" not in up.adifs[0]


def test_default_gap_splits_recordings_more_than_300_seconds_apart(env):
    env.log("a.csv", log_line("TX", "10/27/2026 12:00:05"),
            log_line("TX", "10/27/2026 12:04:00"),
            log_line("TX", "10/27/2026 12:10:00"))
    for stamp in ("20261027_120000", "20261027_120400", "20261027_121000"):
        wav(env.root / "rec" / f"{stamp}B.wav")
    # first two are 240 s apart (one session); the third is 360 s after the second
    code, text = run_main(env, Script([]), "--no-transcribe", "--review-all",
                          "--dry-run")
    assert code == 0
    assert "Contact sessions found:                 2" in text


def test_summary_counts_added_skipped_and_no_callsign_with_next_steps(env):
    env.log("a.csv",
            log_line("TX", "10/27/2026 12:00:05", "145.600000", "DV", rx="N0XYZ"),
            log_line("TX", "10/27/2026 14:00:05", "145.600000", "DV", rx="N0ABC"),
            log_line("TX", "10/27/2026 16:00:05"))
    wav(env.root / "rec" / "20261027_120000B.wav")
    wav(env.root / "rec" / "20261027_140000B.wav", seconds=3)
    wav(env.root / "rec" / "20261027_160000B.wav", seconds=4)
    up = Uploader()
    code, text = run_main(env, Script(["a", "s"]), "--no-transcribe",
                          uploader_factory=lambda cfg: up)
    assert code == 0
    assert "Contact sessions found:                 3" in text
    assert "Sessions reviewed:                      2" in text
    assert "Added:                                  1" in text
    assert "Skipped:                                1" in text
    assert "Without a callsign:                     1" in text
    assert "Not reviewed" not in text
    assert "1 sessions had no callsign" in text
    assert "--review-all to type calls in" in text


def test_summary_points_to_transcripts_file_when_saved(env):
    env.log("a.csv", log_line("TX", "10/27/2026 12:00:05"))
    wav(env.root / "rec" / "20261027_120000B.wav")
    factory = spoken_by_length({2: "hello there"})
    code, text = run_main(env, Script([]), "--save-transcripts",
                          transcriber_factory=factory,
                          uploader_factory=lambda cfg: Uploader())
    assert "see the transcripts file for what was heard" in text
    assert "run with --save-transcripts" not in text


def test_quit_part_way_records_reviewed_only_and_says_how_many_were_left(env):
    env.log("a.csv",
            log_line("TX", "10/27/2026 12:00:05", "145.600000", "DV", rx="N0XYZ"),
            log_line("TX", "10/27/2026 14:00:05", "145.600000", "DV", rx="N0ABC"),
            log_line("TX", "10/27/2026 16:00:05", "145.600000", "DV", rx="N0DEF"))
    for stamp, secs in (("120000", 2), ("140000", 3), ("160000", 4)):
        wav(env.root / "rec" / f"20261027_{stamp}B.wav", seconds=secs)
    code, text = run_main(env, Script(["s", "q"]), "--no-transcribe",
                          uploader_factory=lambda cfg: Uploader())
    assert code == 0
    assert "2 sessions left unreviewed" in text
    assert "Not reviewed:                           2" in text
    assert "2 sessions were not reviewed; run again to continue." in text
    with History(env.root / "history.db") as hist:
        assert sum(hist.counts().values()) == 1
    assert len(results_rows(env)) == 1
