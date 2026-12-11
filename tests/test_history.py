from datetime import datetime, timedelta, timezone

import pytest

from callsign_reader.history import History

T = datetime(2025, 3, 1, 18, 30, tzinfo=timezone.utc)


def test_record_get_and_upsert():
    with History(":memory:") as h:
        assert h.get("a.wav", "h1") is None
        h.record("a.wav", "h1", "flagged", call="k0abc", time_utc=T,
                 frequency_mhz=146.52, mode="FM")
        e = h.get("a.wav", "h1")
        assert (e.status, e.call, e.time_utc, e.frequency_mhz, e.mode) == (
            "flagged", "K0ABC", T, 146.52, "FM")
        h.record("a.wav", "h1", "added", call="K0ABC", time_utc=T,
                 frequency_mhz=146.52, mode="FM")
        assert h.get("a.wav", "h1").status == "added"
        assert sum(h.counts().values()) == 1


def test_invalid_status_rejected():
    with History(":memory:") as h:
        with pytest.raises(ValueError):
            h.record("a.wav", "h1", "bogus")


def test_was_added_and_counts():
    with History(":memory:") as h:
        h.record("a.wav", "h1", "added")
        h.record("b.wav", "h2", "skipped")
        assert h.was_added("h1")
        assert not h.was_added("h2")
        assert h.counts() == {"added": 1, "skipped": 1, "flagged": 0, "failed": 0}


def test_already_uploaded():
    with History(":memory:") as h:
        h.record("a.wav", "h1", "added", call="K0ABC", time_utc=T, frequency_mhz=146.52)
        h.record("b.wav", "h2", "flagged", call="W1XYZ", time_utc=T, frequency_mhz=146.52)
        assert h.already_uploaded(" k0abc ", T, 146.52)
        assert h.already_uploaded("K0ABC", T.astimezone(timezone(timedelta(hours=-7))), 146.52)
        assert not h.already_uploaded("K0ABC", T + timedelta(minutes=1), 146.52)
        assert not h.already_uploaded("K0ABC", T, 147.0)
        assert not h.already_uploaded("W1XYZ", T, 146.52)


def test_persists_to_file(tmp_path):
    p = tmp_path / "history.db"
    with History(p) as h:
        h.record("a.wav", "h1", "added")
    with History(p) as h:
        assert h.was_added("h1")
