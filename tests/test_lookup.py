"""Sanity tests for lookup.py using a fake session. No network access."""

from callsign_reader.lookup import CallookLookup, CompositeLookup, QrzXmlLookup


class FakeResp:
    def __init__(self, status=200, json_data=None, content=b""):
        self.status_code = status
        self._json = json_data
        self.content = content

    def json(self):
        if self._json is None:
            raise ValueError("bad json")
        return self._json


class FakeSession:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


VALID = {
    "status": "VALID",
    "current": {"callsign": "N0CALL"},
    "name": "TEST PERSON",
    "address": {"line1": "1 MAIN ST", "line2": "DENVER, CO 80202"},
}


def test_valid_is_licensed_and_sends_user_agent():
    s = FakeSession(FakeResp(json_data=VALID))
    r = CallookLookup(s, callsign="N0CALL").lookup(" n0call ")
    assert (r.status, r.name, r.location) == ("licensed", "TEST PERSON", "DENVER, CO 80202")
    url, kw = s.calls[0]
    assert url == "https://callook.info/N0CALL/json"
    assert kw["headers"]["User-Agent"] == "CallSignReader/0.1 (N0CALL)"
    assert kw["timeout"] > 0


def test_call_is_url_encoded():
    s = FakeSession(FakeResp(json_data={"status": "INVALID"}))
    CallookLookup(s).lookup("A/B?")
    assert "/" not in s.calls[0][0].removeprefix("https://callook.info/").removesuffix("/json")


def test_invalid_is_not_found_without_expired():
    r = CallookLookup(FakeSession(FakeResp(json_data={"status": "INVALID"}))).lookup("W1XYZ")
    assert r.status == "not_found"
    assert "expired" not in (r.reason or "").lower()


def test_failures_are_unknown():
    for resp in (
        FakeResp(json_data={"status": "UPDATING"}),
        FakeResp(status=503),
        FakeResp(json_data=None),
        TimeoutError("slow"),
    ):
        r = CallookLookup(FakeSession(resp)).lookup("W1AW")
        assert r.status == "unknown" and r.reason


QRZ_LOGIN = b'<QRZDatabase xmlns="http://xmldata.qrz.com"><Session><Key>abc</Key></Session></QRZDatabase>'
QRZ_REC = (
    b'<QRZDatabase xmlns="http://xmldata.qrz.com"><Callsign><call>N0CALL</call>'
    b"<fname>Test</fname><name>Person</name><email>t@example.com</email></Callsign>"
    b"<Session><Key>abc</Key></Session></QRZDatabase>"
)
QRZ_EXPIRED = b'<QRZDatabase xmlns="http://xmldata.qrz.com"><Session><Error>Session Timeout</Error></Session></QRZDatabase>'


def test_qrz_requires_credentials():
    try:
        QrzXmlLookup("", "")
    except ValueError:
        return
    raise AssertionError("expected ValueError")


def test_qrz_caches_session_key_and_relogs_on_timeout():
    s = FakeSession(
        FakeResp(content=QRZ_LOGIN), FakeResp(content=QRZ_REC),
        FakeResp(content=QRZ_EXPIRED), FakeResp(content=QRZ_LOGIN), FakeResp(content=QRZ_REC),
    )
    q = QrzXmlLookup("someuser", "s3cretpw", session=s)
    assert q.lookup("N0CALL").email == "t@example.com"
    assert len(s.calls) == 2  # login once, then lookup
    assert q.lookup("N0CALL").status == "licensed"
    assert len(s.calls) == 5  # timeout triggered a fresh login
    assert "s3cretpw" not in repr(q) and "someuser" not in repr(q)


def test_composite_adds_email_only_for_licensed():
    free = CallookLookup(FakeSession(FakeResp(json_data=VALID)))
    qrz = QrzXmlLookup("u", "p", session=FakeSession(FakeResp(content=QRZ_LOGIN), FakeResp(content=QRZ_REC)))
    r = CompositeLookup(free, qrz).lookup("N0CALL")
    assert r.email == "t@example.com" and r.name == "TEST PERSON"

    qrz2 = FakeSession()  # would raise if called
    nf = CompositeLookup(CallookLookup(FakeSession(FakeResp(json_data={"status": "INVALID"}))),
                         QrzXmlLookup("u", "p", session=qrz2)).lookup("W1XYZ")
    assert nf.status == "not_found" and not qrz2.calls


def test_composite_keeps_free_result_when_qrz_fails():
    free = CallookLookup(FakeSession(FakeResp(json_data=VALID)))
    qrz = QrzXmlLookup("u", "p", session=FakeSession(TimeoutError("x")))
    r = CompositeLookup(free, qrz).lookup("N0CALL")
    assert r.status == "licensed" and r.email is None
