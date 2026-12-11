
import pytest

from callsign_reader.callsign_parser import Candidate
from callsign_reader.filtering import (
    apply_ignore,
    build_ignore_list,
    normalize_call,
    repeater_call_for_frequency,
)



@pytest.mark.parametrize("raw", ["n0call", " N0 CALL ", "N0CALL/P", "n0call /p"])
def test_normalize_variants(raw):
    assert normalize_call(raw) == "N0CALL"
    assert normalize_call(normalize_call(raw)) == normalize_call(raw)


def test_ignore_list_contents():
    ignore = build_ignore_list(["n0call", "w1aw/p"], "KC0CVU B")
    assert ignore == {"N0CALL", "W1AW", "KC0CVU"}
    assert build_ignore_list([]) == set()


def test_apply_ignore_keeps_order():
    cands = [
        Candidate("W0CRA", "log", None),
        Candidate("n0call", "transcript", 0.9),
        Candidate("N0KG", "transcript", 0.8),
        Candidate("KC0CVU", "voicetx", None),
    ]
    out = apply_ignore(cands, build_ignore_list(["N0CALL"], "KC0CVU B"))
    assert [c.call for c in out] == ["W0CRA", "N0KG"]


def test_repeater_lookup_from_channel_list(tmp_path):
    channels = tmp_path / "channels.csv"
    channels.write_text(
        "Frequency,Name,RPT1 Call Sign\n"
        "446.912500,TEST B,KC0CVU B\n"
        "147.000000,Simplex,\n",
        encoding="utf-8",
    )
    assert repeater_call_for_frequency(channels, 446.9125) == "KC0CVU"
    assert repeater_call_for_frequency(channels, 146.52) is None
    assert repeater_call_for_frequency(tmp_path / "missing.csv", 146.52) is None
