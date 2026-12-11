import shutil
from datetime import datetime
from pathlib import Path

from callsign_reader.logparser import clean_call, detect_layout, parse_logs

HEADER_A = ("Type,TX/RX,Date,Frequency,Mode,My Latitude,My Longitude,My Altitude,"
            "RF Power,S Meter,RPT Call Sign,TX Call Sign,RX Call Sign,"
            "RX Latitude,RX Longitude,RX Altitude\r\n")
HEADER_B = "Type,Frequency,Mode,Caller,/,Called,Rx RPT1,Rx RPT2,Message,Status,Received date\r\n"


def test_clean_call():
    assert clean_call("KC0CVU C") == "KC0CVU"
    assert clean_call("       U") is None
    assert clean_call("  ") is None
    assert clean_call(" N0CALL ") == "N0CALL"


def test_detect_layout():
    assert detect_layout(HEADER_A.strip().split(",")) == "A"
    assert detect_layout(HEADER_B.strip().split(",")) == "B"
    assert detect_layout(["a", "b"]) is None


def test_fixtures_parse_and_skip_copy(fixtures_dir):
    res = parse_logs(fixtures_dir / "QRZ_Logs")
    assert res.skipped_copies == ["20261106_111439 2.csv"]
    assert not res.warnings
    a = [r for r in res.rows if r.source_file == "20261106_111439.csv"][0]
    assert a.direction == "TX" and a.mode == "DV"
    assert a.repeater_call == "KC0CVU"
    assert a.station_calls == ("REF030CL",)
    assert a.time_local == datetime(2026, 11, 6, 11, 14, 39)
    b = [r for r in res.rows if r.source_file == "20261102_183524.csv"]
    assert b and all(r.direction == "unknown" for r in b)


def test_fixture_logs_parse():
    root = Path(__file__).resolve().parent / "fixtures" / "QRZ_Logs"
    if not root.exists():
        return
    res = parse_logs(root)
    assert res.rows
    assert any(r.direction == "RX" for r in res.rows)
    assert all(len(c) > 1 for r in res.rows for c in r.station_calls)


def test_layout_b_calls_and_errors(tmp_path):
    (tmp_path / "b.csv").write_text(
        HEADER_B
        + "RF,446.8875,DV,KE0VUW G,,N0CALL,KE0VUW G,KE0VUW B,,RPT?,11/06/2026 12:29:57\r\n"
        + "RF,446.8875,DV,,,,,,,,13/45/2026 12:29:57\r\n"
        + "RF,abc,DV,,,,,,,,11/06/2026 12:29:57\r\n",
        newline="")
    (tmp_path / "junk.csv").write_text("a,b,c\n1,2,3\n")
    res = parse_logs(tmp_path)
    assert len(res.rows) == 1
    row = res.rows[0]
    assert row.station_calls == ("KE0VUW", "N0CALL")
    assert row.repeater_call == "KE0VUW"
    assert row.direction == "unknown"
    msgs = sorted(str(w) for w in res.warnings)
    assert any(w.file == "junk.csv" and w.line is None for w in res.warnings)
    assert any(w.file == "b.csv" and w.line == 3 for w in res.warnings)
    assert any(w.file == "b.csv" and w.line == 4 for w in res.warnings)
    assert len(msgs) == 3


def test_odd_fragment_row_has_no_station(tmp_path):
    (tmp_path / "a.csv").write_text(
        HEADER_A + "RF,TX,11/06/2026 12:35:16,145.385000,DV,,,,High,,KC0CVU C,       U,,,,\r\n",
        newline="")
    row = parse_logs(tmp_path).rows[0]
    assert row.repeater_call == "KC0CVU"
    assert row.station_calls == ()
    assert row.direction == "TX"


def test_non_copy_named_identical_file_skipped(tmp_path, fixtures_dir):
    src = fixtures_dir / "QRZ_Logs" / "20261030_161428.csv"
    shutil.copy(src, tmp_path / "one.csv")
    shutil.copy(src, tmp_path / "one 2.csv")
    res = parse_logs(tmp_path)
    assert res.skipped_copies == ["one 2.csv"]
