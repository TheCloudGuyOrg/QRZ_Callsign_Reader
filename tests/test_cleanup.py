"""Results file and --cleanup wiring. Everything runs on tmp_path copies."""
import shutil
from pathlib import Path

import pytest

from callsign_reader.cleanup import build_plan, delete_paths, is_inside
from callsign_reader.cli import file_hash
from callsign_reader.history import History
from callsign_reader.review import Decision
from tests.test_cli import Env, log_line, wav

R1 = "20261027_120000"
R2 = "20261027_130000"


class Fake:
    """Prompter that answers per recording name; uploads always succeed."""

    def __init__(self, actions):
        self.actions = actions
        self.seen = []

    def choose(self, view):
        self.seen.append(view.name)
        return Decision(self.actions.get(view.name[:15], "skip"),
                        call="W1AW" if self.actions else None)

    def confirm(self, message):
        return False


class Uploader:
    def upload(self, adif):
        from callsign_reader.qrz import UploadResult
        return UploadResult(True, "1", None, "", "OK")


def run(env, *flags, actions=None, **edges):
    edges.setdefault("prompter", Fake(actions or {}))
    edges.setdefault("uploader_factory", lambda cfg: Uploader())
    return env.run("--no-transcribe", *flags, **edges)


def two_recordings(env):
    """Two DV contacts an hour apart: two sessions, each with a log callsign."""
    env.log("a.csv",
            log_line("TX", "10/27/2026 12:00:05", "145.600000", "DV", rx="N0XYZ"),
            log_line("TX", "10/27/2026 13:00:05", "145.600000", "DV", rx="N0ABC"))
    env.rec(R1)
    env.rec(R2, fill=1)


def exists(env, rel):
    return (env.root / rel).exists()


def test_results_file_written_with_one_row_per_reviewed_recording(env):
    two_recordings(env)
    code, text = run(env)
    assert code == 0
    (path,) = list((env.root / "results").glob("callsigns_*.csv"))
    assert str(path) in text
    lines = path.read_text().splitlines()
    assert lines[0].startswith("recording,time_utc,frequency_mhz,mode,callsign,outcome")
    assert len(lines) == 3
    assert "145.6" in lines[1] and lines[1].endswith(",skipped")
    assert "2026-10-27T19:00:05Z" in lines[1]


def test_dry_run_writes_no_results_and_ignores_cleanup(env):
    two_recordings(env)
    code, text = run(env, "--dry-run", "--cleanup")
    assert code == 0
    assert not (env.root / "results").exists()
    assert "ignored in a dry run" in text
    assert exists(env, f"rec/{R1}B.wav") and exists(env, "logs/a.csv")


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def test_cleanup_deletes_final_recordings_logs_and_keeps_hash(env):
    env.log("a.csv",
            log_line("TX", "10/27/2026 12:00:05", "145.600000", "DV",
                     rx="N0XYZ"),
            log_line("TX", "10/27/2026 13:00:05", "145.600000", "DV",
                     rx="N0ABC"))
    env.rec(R1)
    env.rec(R2, fill=1)
    shutil.copy(env.root / "rec" / f"{R1}B.wav", env.root / "rec" / f"{R1}B 2.wav")
    wav(env.root / "tx" / "clip.wav")
    h1 = file_hash(env.root / "rec" / f"{R1}B.wav")
    env.answers["Delete these"] = "y"
    code, text = run(env, "--cleanup", actions={R1: "add", R2: "skip"})
    assert code == 0
    assert "Deleted 5 files." in text  # 2 recordings, 1 copy, 1 clip, 1 log
    assert not list((env.root / "rec").glob("*.wav"))
    assert not list((env.root / "tx").glob("*.wav"))
    assert not list((env.root / "logs").glob("*.csv"))
    assert list((env.root / "results").glob("callsigns_*.csv"))
    with History(env.root / "history.db") as hist:
        assert hist.was_added(h1)


def test_cleanup_keeps_flagged_recording_and_logs_and_clips(env):
    two_recordings(env)
    wav(env.root / "tx" / "clip.wav")
    env.answers["Delete these"] = "y"
    # FM sessions have no candidate: --review-all shows them. Adding R1 with
    # no call selected is blocked by the missing CALL field and flagged.
    env.log("a.csv", log_line("TX", "10/27/2026 12:00:05"),
            log_line("TX", "10/27/2026 13:00:05"))
    prompter = Fake({R1: "add", R2: "skip"})
    prompter.choose = lambda view: (
        Decision("add") if view.name.startswith(R1) else Decision("skip"))
    code, text = run(env, "--cleanup", "--review-all", prompter=prompter)
    assert code == 0
    assert not exists(env, f"rec/{R2}B.wav")          # skipped: final
    assert exists(env, f"rec/{R1}B.wav")              # flagged: kept
    assert exists(env, "logs/a.csv") and exists(env, "tx/clip.wav")


def test_declined_confirmation_deletes_nothing(env):
    two_recordings(env)
    env.answers["Delete these"] = "n"
    code, text = run(env, "--cleanup")
    assert "nothing deleted" in text
    assert exists(env, f"rec/{R1}B.wav") and exists(env, f"rec/{R2}B.wav")
    assert exists(env, "logs/a.csv")


def test_quit_skips_cleanup(env):
    two_recordings(env)
    env.answers["Delete these"] = "y"
    prompter = Fake({})
    prompter.choose = lambda view: Decision("quit")
    code, text = run(env, "--cleanup", prompter=prompter)
    assert "cleanup skipped" in text
    assert exists(env, f"rec/{R1}B.wav") and exists(env, "logs/a.csv")


def test_excluded_recording_is_deleted_but_flagged_run_keeps_logs(env):
    env.log("a.csv", log_line("RX", "10/27/2026 12:00:05"))
    env.rec(R1)
    env.answers["Delete these"] = "y"
    code, text = run(env, "--cleanup")
    assert "Deleted 2 files." in text
    assert not exists(env, f"rec/{R1}B.wav") and not exists(env, "logs/a.csv")
    with History(env.root / "history.db") as hist:
        assert hist.get(f"{R1}B.wav", file_hash_of_zero(env)) is not None


def file_hash_of_zero(env):
    # content of the deleted recording: recreate it to hash it
    p = env.root / "again.wav"
    wav(p)
    return file_hash(p)


# ------------------------------------------------------------- units

def test_is_inside_resolves_symlinks(tmp_path):
    root = tmp_path / "rec"
    root.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("x")
    link = root / "link.wav"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):  # Windows without symlink rights
        link = None
    if link is not None:
        assert not is_inside(link, [root])
    assert not is_inside(root / ".." / "secret.txt", [root])
    assert not is_inside(root, [root])
    inner = root / "a.wav"
    inner.write_text("x")
    assert is_inside(inner, [root])


def test_delete_paths_refuses_outside_folders(tmp_path):
    root = tmp_path / "rec"
    root.mkdir()
    keep = tmp_path / "keep.txt"
    keep.write_text("x")
    mine = root / "a.wav"
    mine.write_text("x")
    msgs = []
    assert delete_paths([keep, mine], [root], msgs.append) == 1
    assert keep.exists() and not mine.exists()
    assert any("Refused" in m for m in msgs)


def test_build_plan_clips_and_logs_only_when_all_final(tmp_path):
    a, b = tmp_path / "a.wav", tmp_path / "b.wav"
    copy = tmp_path / "a 2.wav"
    kwargs = dict(recordings=[a, b], voice_copies={a: [copy]},
                  clips=[tmp_path / "c.wav"], clip_copies=[],
                  logs=[tmp_path / "l.csv"])
    partial = build_plan(final={a}, **kwargs)
    assert partial.recordings == [a, copy] and partial.kept_recordings == 1
    assert partial.clips == [] and partial.logs == []
    full = build_plan(final={a, b}, **kwargs)
    assert len(full.clips) == 1 and len(full.logs) == 1
    empty = build_plan(final=set(), **{**kwargs, "recordings": []})
    assert empty.logs == [] and not empty.all_final


# ------------------------------------------- sessions without a callsign

def fm_recordings(env):
    env.log("a.csv", log_line("TX", "10/27/2026 12:00:05"),
            log_line("TX", "10/27/2026 13:00:05"))
    env.rec(R1)
    env.rec(R2, fill=1)


def results_text(env):
    (path,) = list((env.root / "results").glob("callsigns_*.csv"))
    return path.read_text()


def test_no_callsign_sessions_are_kept_and_block_log_cleanup(env):
    fm_recordings(env)
    env.answers["Delete these"] = "y"
    prompter = Fake({})
    code, text = run(env, "--cleanup", prompter=prompter)
    assert prompter.seen == []                       # never prompted
    assert "Nothing to delete." in text
    assert exists(env, f"rec/{R1}B.wav") and exists(env, f"rec/{R2}B.wav")
    assert exists(env, "logs/a.csv")
    assert results_text(env).count("no callsign found") == 2
    assert "Everything is final" not in text


def test_no_callsign_session_skipped_with_review_all_becomes_final(env):
    fm_recordings(env)
    env.answers["Delete these"] = "y"
    code, text = run(env, "--cleanup", "--review-all")
    assert "Deleted 3 files." in text               # 2 recordings + 1 log
    assert not exists(env, f"rec/{R1}B.wav") and not exists(env, "logs/a.csv")
    assert results_text(env).count(",skipped") == 2


def test_hint_to_clean_up_when_everything_is_final(env):
    two_recordings(env)
    code, text = run(env, actions={R1: "add", R2: "skip"})
    assert "run with --cleanup to clear processed files" in text
    code, text = run(env, "--dry-run")
    assert "clear processed files" not in text
