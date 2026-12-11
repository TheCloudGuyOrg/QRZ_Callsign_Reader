from datetime import datetime, timedelta
from pathlib import Path

from callsign_reader.callsign_parser import Candidate
from callsign_reader.config import load_config
from callsign_reader.sessions import SessionItem, group_sessions

T0 = datetime(2025, 1, 1, 12, 0, 0)
GAP = timedelta(seconds=300)


def item(name, secs, freq=146.52, mode="FM", calls=()):
    return SessionItem(
        Path(name), T0 + timedelta(seconds=secs), freq, mode,
        tuple(Candidate(c, "transcript", 0.9) for c in calls),
    )


def test_single_item():
    (s,) = group_sessions([item("a", 0, calls=["K1ABC"])], GAP)
    assert [r.path for r in s.recordings] == [Path("a")]
    assert s.start_local == T0 and s.freq_mhz == 146.52 and s.mode == "FM"


def test_empty():
    assert group_sessions([], GAP) == []


def test_chain_grouping():
    items = [item("c", 600), item("a", 0), item("b", 300)]
    (s,) = group_sessions(items, GAP)
    assert [r.path.name for r in s.recordings] == ["a", "b", "c"]


def test_gap_splits():
    sessions = group_sessions([item("a", 0), item("b", 301)], GAP)
    assert [s.recordings[0].path.name for s in sessions] == ["a", "b"]


def test_different_frequencies_not_merged_and_sorted():
    sessions = group_sessions([item("b", 10, freq=147.0), item("a", 0), item("c", 20)], GAP)
    assert [[r.path.name for r in s.recordings] for s in sessions] == [["a", "c"], ["b"]]


def test_within_1khz_merges_and_first_mode_used():
    sessions = group_sessions(
        [item("a", 0, mode="DV"), item("b", 5, freq=146.5205, mode="FM")], GAP
    )
    assert len(sessions) == 1 and sessions[0].mode == "DV"


def test_candidates_merged_in_order():
    items = [item("b", 10, calls=["W1AW"]), item("a", 0, calls=["K1ABC", "K1ABD"])]
    (s,) = group_sessions(items, GAP)
    assert [c.call for c in s.candidates] == ["K1ABC", "K1ABD", "W1AW"]


def test_default_config_gap_is_300_seconds_and_groups_by_it(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('own_calls = ["N0CALL"]\nradio_utc_offset_hours = -7\n')
    gap = load_config(path).session_gap
    assert gap == timedelta(seconds=300)
    joined = group_sessions([item("a", 0), item("b", 300)], gap)
    split = group_sessions([item("a", 0), item("b", 301)], gap)
    assert len(joined) == 1 and len(split) == 2


def test_session_start_is_first_recording_whatever_the_input_order():
    (s,) = group_sessions([item("b", 120), item("a", 0), item("c", 200)], GAP)
    assert s.start_local == T0 and s.recordings[0].path.name == "a"
