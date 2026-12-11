import os
import struct
import wave
from datetime import datetime

from callsign_reader.scanner import parse_filename_time, scan


def make_wav(path, frames=8000, rate=8000, width=2, fill=0):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(bytes([fill]) * (frames * width))


def test_parse_filename_time():
    assert parse_filename_time("20261106_111439B.wav") == datetime(2026, 11, 6, 11, 14, 39)
    assert parse_filename_time("20261106_111439.wav") == datetime(2026, 11, 6, 11, 14, 39)
    assert parse_filename_time("voicetx1.wav") is None
    assert parse_filename_time("20261399_111439.wav") is None


def test_duplicate_and_conflict(tmp_path):
    make_wav(tmp_path / "day1" / "20261106_111439B.wav", fill=1)
    make_wav(tmp_path / "day1" / "20261106_111439B 2.wav", fill=1)  # identical copy
    make_wav(tmp_path / "day1" / "20261107_000000 2.wav", fill=5)  # no original: plain recording
    make_wav(tmp_path / "day1" / "20261108_000000.wav", fill=1)
    make_wav(tmp_path / "day1" / "20261108_000000 2.wav", fill=9)  # different content
    r = scan(tmp_path)
    assert r.duplicates_skipped == 1
    assert r.recordings_found == 4
    assert [c.path.name for c in r.name_conflicts] == ["20261108_000000 2.wav"]


def test_length_and_unsupported(tmp_path):
    make_wav(tmp_path / "20260101_000000.wav", frames=12000, rate=8000)
    make_wav(tmp_path / "20260101_000100.wav", width=1)
    (tmp_path / "20260101_000200.wav").write_bytes(b"garbage")
    r = scan(tmp_path)
    assert r.recordings_found == 1
    assert r.recordings[0].length_s == 1.5
    assert not r.recordings[0].estimated
    assert len(r.unsupported) == 2


def test_mtime_fallback(tmp_path):
    p = tmp_path / "voicetx1.wav"
    make_wav(p, frames=16000, rate=8000)  # 2 s
    mtime = datetime(2026, 11, 6, 12, 0, 10).timestamp()
    os.utime(p, (mtime, mtime))
    rec = scan(tmp_path).recordings[0]
    assert rec.estimated
    assert rec.start_local == datetime(2026, 11, 6, 12, 0, 8)


def test_fixtures(fixtures_dir):
    v = scan(fixtures_dir / "Voice")
    assert v.duplicates_skipped == 1
    assert v.recordings_found == 3
    assert all(not r.estimated for r in v.recordings)
    t = scan(fixtures_dir / "VoiceTx")
    assert t.recordings_found == 2
    assert all(r.estimated for r in t.recordings)
