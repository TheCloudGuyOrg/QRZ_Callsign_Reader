import subprocess
import sys

from callsign_reader.callsign_parser import Candidate, Transcript, extract_candidates


def calls(text, **kw):
    return [c.call for c in extract_candidates([Transcript([(text, 0.9)])], **kw)]


def test_spelled_letters():
    assert calls("this is n 0 c a l l") == ["N0CALL"]


def test_glued_token():
    assert calls("n0call") == ["N0CALL"]


def test_nato_and_number_words():
    assert calls("november zero charlie alpha lima lima") == ["N0CALL"]
    assert calls("whiskey one alpha whiskey") == ["W1AW"]
    assert calls("kilo niner alfa bravo charlie") == ["K9ABC"]


def test_oh_not_mapped():
    assert calls("kilo romeo oh delta romeo charlie") == []


def test_order_and_filler_split():
    assert calls("w1aw this is kilo zero abc") == ["W1AW"]  # "abc" is a word, ends run
    assert calls("w1aw calling k0xyz") == ["W1AW", "K0XYZ"]


def test_every_alternative_kept():
    t = Transcript([("n0call", 0.9), ("n0calm", 0.5), ("nothing here", None)])
    assert extract_candidates([t], source="voicetx") == [
        Candidate("N0CALL", "voicetx", 0.9),
        Candidate("N0CALM", "voicetx", 0.5),
    ]


def test_no_third_party_imports():
    code = (
        "import sys; import callsign_reader.callsign_parser; "
        "sys.exit(any(m.split('.')[0] in ('boto3','botocore','amazon_transcribe') for m in sys.modules))"
    )
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0
