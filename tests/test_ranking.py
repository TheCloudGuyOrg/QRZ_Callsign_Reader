from callsign_reader.callsign_parser import Candidate
from callsign_reader.lookup_types import LookupResult
from callsign_reader.ranking import rank


def lr(call, status):
    return LookupResult(call, status, None, None, None, None)


def test_licensed_first_stable():
    cands = [Candidate("W1AAA", "log", None), Candidate("K2BBB", "transcript", 0.9),
             Candidate("N3CCC", "transcript", None), Candidate("W4DDD", "voicetx", None)]
    lookups = {"W1AAA": lr("W1AAA", "not_found"), "K2BBB": lr("K2BBB", "licensed"),
               "N3CCC": lr("N3CCC", "unknown"), "W4DDD": lr("W4DDD", "licensed")}
    r = rank(cands, lookups)
    assert [c.call for c in r.ordered] == ["K2BBB", "W4DDD", "W1AAA", "N3CCC"]
    assert [c.call for c in r.licensed] == ["K2BBB", "W4DDD"]
    assert not r.needs_manual_entry


def test_no_licensed_needs_manual():
    r = rank([Candidate("W1AAA", "log", None)], {"W1AAA": lr("W1AAA", "not_found")})
    assert r.needs_manual_entry and len(r.ordered) == 1
    assert rank([], {}).needs_manual_entry


def test_dedupe_keeps_sources():
    cands = [Candidate("W1AAA", "log", None), Candidate("W1AAA", "transcript", 0.8),
             Candidate("W1AAA", "log", 0.5)]
    r = rank(cands, {"W1AAA": lr("W1AAA", "licensed")})
    assert len(r.ordered) == 1
    assert r.ordered[0].sources == ("log", "transcript")
    assert r.ordered[0].confidence == 0.8


def test_missing_lookup_is_unknown():
    r = rank([Candidate("W1AAA", "log", None)], {})
    assert r.ordered[0].lookup.status == "unknown"
    assert r.needs_manual_entry
