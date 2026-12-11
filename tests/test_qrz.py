from datetime import datetime

import pytest

from callsign_reader import qrz
from callsign_reader.adif import MissingField, build_adif

KEY = "FAKE-KEY-0000-AAAA"


class Resp:
    def __init__(self, text, status_code=200):
        self.text, self.status_code = text, status_code


class Session:
    def __init__(self, resp=None, exc=None):
        self.resp, self.exc, self.calls = resp, exc, []

    def post(self, url, data=None, headers=None, timeout=None):
        self.calls.append((url, data, headers, timeout))
        if self.exc:
            raise self.exc
        return self.resp


def adif(station="N0CALL"):
    return build_adif("W1AW", datetime(2025, 1, 2, 3, 4, 5), 146.52, "FM",
                      station_callsign=station)


def test_upload_ok_and_request_shape():
    s = Session(Resp("RESULT=OK&LOGID=123&COUNT=1"))
    r = qrz.QrzLogbookClient(KEY, session=s, callsign="N0CALL").upload(adif())
    assert r.ok and r.logid == "123"
    url, data, headers, timeout = s.calls[0]
    assert url == qrz.QRZ_URL and data["ACTION"] == "INSERT" and "OPTION" not in data
    assert headers["User-Agent"] == "CallSignReader/0.1 (N0CALL)" and timeout <= 30


def test_logids_plural_accepted():
    s = Session(Resp("RESULT=OK&LOGIDS=77"))
    assert qrz.QrzLogbookClient(KEY, session=s).upload(adif()).logid == "77"


def test_fail_reason_and_key_redacted():
    s = Session(Resp(f"RESULT=FAIL&REASON=bad+key+{KEY}"))
    r = qrz.QrzLogbookClient(KEY, session=s, callsign="N0CALL").upload(adif())
    assert not r.ok and KEY not in (r.reason + r.raw_redacted)


def test_auth_fails():
    r = qrz.QrzLogbookClient(KEY, session=Session(Resp("RESULT=AUTH"))).upload(adif())
    assert not r.ok and r.reason


def test_network_error_redacted():
    s = Session(exc=ConnectionError(f"boom {KEY}"))
    r = qrz.QrzLogbookClient(KEY, session=s, callsign="N0CALL").upload(adif())
    assert not r.ok and KEY not in r.reason


def test_http_error():
    r = qrz.QrzLogbookClient(KEY, session=Session(Resp("", 500))).upload(adif())
    assert not r.ok and "500" in r.reason


def test_requires_station_callsign():
    with pytest.raises(MissingField):
        qrz.QrzLogbookClient(KEY, session=Session(Resp("RESULT=OK"))).upload(adif(None))


def test_status():
    s = Session(Resp("RESULT=OK&DATA=BOOK_NAME%3Dx"))
    assert qrz.QrzLogbookClient(KEY, session=s).status().ok
    assert s.calls[0][1]["ACTION"] == "STATUS"


def test_redact():
    assert qrz.redact("a SECRET b", ["SECRET", "", None]) == "a [REDACTED] b"


def test_get_api_key_falls_back_to_env_when_keyring_raises(monkeypatch):
    import keyring
    from keyring.errors import NoKeyringError

    def boom(service, account):
        raise NoKeyringError("no backend")

    monkeypatch.setattr(keyring, "get_password", boom)
    monkeypatch.setenv("QRZ_API_KEY", KEY)
    assert qrz.get_api_key("N0CALL") == KEY


def test_get_api_key_no_backend_error_names_both_options(monkeypatch):
    import keyring
    from keyring.errors import NoKeyringError

    def boom(service, account):
        raise NoKeyringError("no backend")

    monkeypatch.setattr(keyring, "get_password", boom)
    monkeypatch.delenv("QRZ_API_KEY", raising=False)
    with pytest.raises(qrz.QrzKeyError) as e:
        qrz.get_api_key("N0CALL")
    msg = str(e.value)
    assert "QRZ_API_KEY" in msg and "keyring" in msg and "NoKeyringError" in msg


def test_get_api_key_env_and_missing(monkeypatch):
    import keyring

    monkeypatch.setenv("QRZ_API_KEY", KEY)
    assert qrz.get_api_key("N0CALL") == KEY
    monkeypatch.delenv("QRZ_API_KEY")
    monkeypatch.setattr(keyring, "get_password", lambda s, a: None)
    with pytest.raises(qrz.QrzKeyError) as e:
        qrz.get_api_key("N0CALL")
    assert "QRZ_API_KEY" in str(e.value) and "callsign-reader-qrz" in str(e.value)
