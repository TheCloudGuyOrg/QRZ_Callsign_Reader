import csv
from datetime import datetime, timezone

from callsign_reader.results import HEADER, ResultRow, write_results

NOW = datetime(2025, 3, 4, 5, 6, 7, tzinfo=timezone.utc)


def _row(**kw):
    base = dict(
        recording="a.wav",
        time_utc=datetime(2025, 3, 4, 1, 2, 3, tzinfo=timezone.utc),
        frequency_mhz=146.52,
        mode="FM",
        callsign="W1AW",
        outcome="added",
    )
    base.update(kw)
    return ResultRow(**base)


def _read(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.reader(f))


def test_writes_header_and_rows_in_new_folder(tmp_path):
    path = write_results([_row()], tmp_path / "results", now=NOW)
    assert path.name == "callsigns_20250304_050607.csv"
    rows = _read(path)
    assert rows[0] == HEADER
    assert rows[1] == ["a.wav", "2025-03-04T01:02:03Z", "146.52", "FM", "W1AW", "added"]


def test_never_overwrites(tmp_path):
    p1 = write_results([_row()], tmp_path, now=NOW)
    p2 = write_results([_row(callsign="K1ABC")], tmp_path, now=NOW)
    assert p1 != p2
    assert p2.name == "callsigns_20250304_050607_1.csv"
    assert _read(p1)[1][4] == "W1AW"


def test_formula_injection_neutralized_and_none_blank(tmp_path):
    path = write_results(
        [_row(recording="=cmd()", callsign="@x", mode=None, frequency_mhz=None, time_utc=None)],
        tmp_path,
        now=NOW,
    )
    row = _read(path)[1]
    assert row[0] == "'=cmd()"
    assert row[4] == "'@x"
    assert row[1] == row[2] == row[3] == ""


def test_write_transcripts_rows_suffix_and_neutralization(tmp_path):
    from callsign_reader.results import (
        TRANSCRIPT_HEADER, TranscriptRow, write_transcripts)
    rows = [
        TranscriptRow("a.wav", "voice", 0, "=SUM(1)", 0.5),
        TranscriptRow("b.wav", "voicetx"),
        TranscriptRow("@c.wav", "voice", error="boom"),
    ]
    p1 = write_transcripts(rows, tmp_path / "results", now=NOW)
    p2 = write_transcripts(rows, tmp_path / "results", now=NOW)
    assert p1.name == "transcripts_20250304_050607.csv"
    assert p2.name == "transcripts_20250304_050607_1.csv"
    got = _read(p1)
    assert got[0] == TRANSCRIPT_HEADER
    assert got[1] == ["a.wav", "voice", "0", "'=SUM(1)", "0.5", ""]
    assert got[2] == ["b.wav", "voicetx", "", "", "", ""]
    assert got[3] == ["'@c.wav", "voice", "", "", "", "boom"]
