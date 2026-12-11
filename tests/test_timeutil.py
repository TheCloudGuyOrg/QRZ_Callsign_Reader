from datetime import datetime, timedelta

import pytest

from callsign_reader.timeutil import (
    format_filename_time, format_log_date, from_utc, parse_filename_time,
    parse_log_date, to_utc,
)

DT = datetime(2026, 10, 27, 8, 5, 9)


def test_filename_round_trip():
    assert format_filename_time(DT) == "20261027_080509"
    assert parse_filename_time("20261027_080509") == DT


@pytest.mark.parametrize("bad", ["", "2026102_080509", "20261027-080509", "20261340_080509", "abcdefgh_ijklmn"])
def test_filename_invalid(bad):
    with pytest.raises(ValueError):
        parse_filename_time(bad)


def test_log_date_round_trip():
    assert format_log_date(DT) == "10/27/2026 08:05:09"
    assert parse_log_date("10/27/2026 08:05:09") == DT


@pytest.mark.parametrize("bad", ["", "2026-10-27 08:05:09", "13/40/2026 08:05:09", "10/27/2026"])
def test_log_date_invalid(bad):
    with pytest.raises(ValueError):
        parse_log_date(bad)


def test_to_utc_mst():
    off = timedelta(hours=-7)
    assert to_utc(DT, off) == DT + timedelta(hours=7)
    assert from_utc(to_utc(DT, off), off) == DT
