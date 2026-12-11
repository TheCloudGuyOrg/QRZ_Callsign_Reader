from datetime import datetime, timedelta, timezone

import pytest

from callsign_reader.adif import BandError, MissingField, build_adif, parse_adif

T = datetime(2025, 3, 9, 14, 5, 7)


def test_build_exact_fm():
    assert build_adif("w1aw", T, 146.52, "FM") == (
        "<CALL:4>W1AW<QSO_DATE:8>20250309<TIME_ON:6>140507"
        "<FREQ:6>146.52<BAND:2>2m<MODE:2>FM<EOR>"
    )


def test_dv_maps_to_digitalvoice_dstar():
    rec = parse_adif(build_adif("KC0CVU", T, 442.1, "DV"))
    assert rec["MODE"] == "DIGITALVOICE"
    assert rec["SUBMODE"] == "DSTAR"
    assert rec["BAND"] == "70cm"


def test_round_trip():
    rec = parse_adif(build_adif("N0CALL", T, 147.435, "FM"))
    assert rec == {
        "CALL": "N0CALL", "QSO_DATE": "20250309", "TIME_ON": "140507",
        "FREQ": "147.435", "BAND": "2m", "MODE": "FM",
    }


def test_aware_time_converted_to_utc():
    t = datetime(2025, 3, 9, 8, 5, 7, tzinfo=timezone(timedelta(hours=-6)))
    assert parse_adif(build_adif("W1AW", t, 146.52, "FM"))["TIME_ON"] == "140507"


@pytest.mark.parametrize("kwargs,field", [
    (dict(call="", time_utc=T, freq_mhz=146.52, mode="FM"), "CALL"),
    (dict(call=None, time_utc=T, freq_mhz=146.52, mode="FM"), "CALL"),
    (dict(call="W1AW", time_utc=None, freq_mhz=146.52, mode="FM"), "TIME_ON"),
    (dict(call="W1AW", time_utc=T, freq_mhz=None, mode="FM"), "FREQ"),
    (dict(call="W1AW", time_utc=T, freq_mhz=146.52, mode="  "), "MODE"),
])
def test_missing_field_named(kwargs, field):
    with pytest.raises(MissingField) as exc:
        build_adif(**kwargs)
    assert exc.value.field == field
    assert field in str(exc.value)


def test_unknown_band_raises():
    with pytest.raises(BandError):
        build_adif("W1AW", T, 100.0, "FM")


def test_station_callsign_added_when_given():
    from datetime import datetime
    from callsign_reader.adif import build_adif, parse_adif
    t = datetime(2025, 1, 2, 3, 4, 5)
    rec = build_adif("w1aw", t, 146.52, "FM", station_callsign="n0call")
    assert parse_adif(rec)["STATION_CALLSIGN"] == "N0CALL"
    assert "STATION_CALLSIGN" not in parse_adif(build_adif("w1aw", t, 146.52, "FM"))
