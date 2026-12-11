from callsign_reader.callsign_parser import Candidate
from callsign_reader.lookup_types import LookupResult
from callsign_reader.ranking import conflicts, near_match, preselect, rank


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


def ranked_of(**statuses):
    cands = [Candidate(c, "transcript", None) for c in statuses]
    return rank(cands, {c: lr(c, s) for c, s in statuses.items()})


def test_near_match_rules():
    assert near_match("KM4PE", "KM4PEH")  # contains
    assert near_match("W1AAA", "W1AAA/P")  # equal after normalization
    assert near_match("W1AAA", "W1AAB")  # substitution
    assert near_match("W1AAA", "W1AA")  # deletion
    assert near_match("K2BCD", "K2BXCD")  # insertion
    assert not near_match("W1AAA", "W1ABB")  # distance 2
    assert not near_match("KM4PE", "F0IG")


def test_conflicts_pairs_stable_and_distinct():
    assert conflicts(["KM4PE", "F0IG", "KM4PEH", "KM4PE"]) == [("KM4PE", "KM4PEH")]
    assert conflicts(["W1AAA", "W1AAB", "W1AAC"]) == [
        ("W1AAA", "W1AAB"), ("W1AAA", "W1AAC"), ("W1AAB", "W1AAC")]
    assert conflicts([]) == []


def test_two_licensed_near_matches_not_preselected():
    r = ranked_of(KM4PE="licensed", KM4PEH="licensed")
    assert preselect(r) is None
    assert r.conflicts == [("KM4PE", "KM4PEH")]
    assert r.preselected is None and not r.preselect_ok


def test_licensed_with_unlicensed_near_match_not_preselected():
    r = ranked_of(KM4PE="licensed", KM4PEH="not_found")
    assert preselect(r) is None
    assert r.conflicts == [("KM4PE", "KM4PEH")]


def test_licensed_with_unrelated_unlicensed_is_preselected():
    r = ranked_of(KM4PE="licensed", F0IG="not_found")
    assert preselect(r) == "KM4PE"
    assert r.preselected == "KM4PE" and r.preselect_ok and r.conflicts == []


def test_preselect_none_without_licensed():
    assert preselect(ranked_of(W1AAA="not_found")) is None
    assert preselect(rank([], {})) is None
