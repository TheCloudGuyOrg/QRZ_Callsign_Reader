from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

from callsign_reader.logparser import LogRow
from callsign_reader.matcher import (associate_voicetx, is_eligible, match,
                                     split_eligible, unassociated_clips)
from callsign_reader.scanner import Recording

T0 = datetime(2024, 5, 1, 12, 0, 0)
WIN = timedelta(minutes=2)


def row(offset_s: float, freq: float = 146.52, mode: str = "FM", line: int = 1):
    return LogRow(time_local=T0 + timedelta(seconds=offset_s),
                  frequency_mhz=freq, mode=mode, direction="TX",
                  repeater_call=None, station_calls=(), source_file="a.csv",
                  line=line)


def test_none_when_no_rows():
    assert match(T0, [], WIN).kind == "none"


def test_none_when_outside_window():
    assert match(T0, [row(121)], WIN).kind == "none"


def test_single_nearest_and_fields_from_row():
    near = row(-20, freq=444.1, mode="DV", line=2)
    far = row(60, line=3)
    res = match(T0, [far, near], WIN)
    assert res.kind == "single"
    assert res.rows == (near,)
    assert res.row.frequency_mhz == 444.1
    assert res.row.mode == "DV"
    assert res.row.time_local == near.time_local


def test_window_edge_is_included():
    assert match(T0, [row(120)], WIN).kind == "single"


def test_ambiguous_within_tie():
    a, b = row(-30, line=1), row(38, line=2)  # diffs 30 and 38
    res = match(T0, [b, a], WIN)
    assert res.kind == "ambiguous"
    assert res.rows == (a, b)
    assert res.row is None


def test_tie_boundary_and_beyond():
    a = row(30, line=1)
    assert match(T0, [a, row(-40, line=2)], WIN).kind == "ambiguous"  # exactly 10s
    assert match(T0, [a, row(-41, line=2)], WIN).kind == "single"


def test_out_of_window_row_not_in_tie():
    res = match(T0, [row(115, line=1), row(125, line=2)], WIN)
    assert res.kind == "single"


# --- eligibility and VoiceTx association (Requirements 14, 15) ---

def _rec(name: str, offset_s: float) -> Recording:
    return Recording(Path(name), T0 + timedelta(seconds=offset_s), 5.0, False)


def test_is_eligible_tx_same_freq_in_window():
    tx = row(30)
    assert is_eligible(T0, 146.52, [tx], WIN)
    assert is_eligible(T0, 146.521, [tx], WIN)        # exactly 1 kHz
    assert is_eligible(T0, 146.52, [row(120)], WIN)   # window edge
    assert not is_eligible(T0, 146.5215, [tx], WIN)   # 1.5 kHz off
    assert not is_eligible(T0, 146.52, [row(121)], WIN)
    assert not is_eligible(T0, 146.52, [], WIN)


def test_is_eligible_ignores_rx_and_unknown():
    tx = row(30)
    assert not is_eligible(T0, 146.52, [replace(tx, direction="RX")], WIN)
    assert not is_eligible(T0, 146.52, [replace(tx, direction="unknown")], WIN)


def test_associate_voicetx_and_unassociated():
    a, b = Path("a.wav"), Path("b.wav")
    near_both = _rec("c1.wav", 60)
    near_a = _rec("c2.wav", -100)
    far = _rec("c3.wav", 1000)
    clips = [near_both, near_a, far]
    res = associate_voicetx({a: T0, b: T0 + timedelta(seconds=100)}, clips, WIN)
    assert res[a] == [near_both, near_a]
    assert res[b] == [near_both]
    assert unassociated_clips(clips, res) == [far]


def test_split_eligible_counts():
    r1, r2, r3 = _rec("1.wav", 0), _rec("2.wav", 500), _rec("3.wav", 0)
    freqs = {r1.path: 146.52, r2.path: 146.52}  # r3 has no known frequency
    eligible, excluded, n = split_eligible([r1, r2, r3], freqs, [row(10)], WIN)
    assert eligible == [r1]
    assert excluded == [r2, r3]
    assert n == 2
