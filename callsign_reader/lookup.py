"""Callsign lookup: free callook.info check first, optional QRZ XML details.

Requirement 9. The home address and credentials are never logged. Failures
are reported by exception class name only, because ``requests`` error text can
contain the request URL (which holds the QRZ password on login).
"""

from __future__ import annotations

import time
import xml.etree.ElementTree as ET
from dataclasses import replace
from typing import Any, Protocol
from urllib.parse import quote

from callsign_reader.lookup_types import LookupResult

USER_AGENT_PREFIX = "CallSignReader/0.1"


def user_agent(callsign: str) -> str:
    return f"{USER_AGENT_PREFIX} ({callsign})"
CALLOOK_URL = "https://callook.info/{call}/json"
QRZ_URL = "https://xmldata.qrz.com/xml/current/"
DEFAULT_TIMEOUT = 8.0  # seconds
SESSION_MAX_AGE = 3600.0  # re-login after an hour even without an error


class LookupService(Protocol):
    def lookup(self, call: str) -> LookupResult: ...


def _normalize(call: str) -> str:
    return "".join(call.upper().split())


def _unknown(call: str, reason: str) -> LookupResult:
    return LookupResult(call, "unknown", None, None, None, reason)


def _default_session(agent: str) -> Any:
    import requests

    session = requests.Session()
    session.headers["User-Agent"] = agent
    return session


class CallookLookup:
    """Free US lookup through callook.info (see design, Lookup Source Decision)."""

    def __init__(self, session: Any | None = None, timeout: float = DEFAULT_TIMEOUT,
                 callsign: str = "") -> None:
        self._user_agent = user_agent(callsign)
        self._session = session if session is not None else _default_session(self._user_agent)
        self._timeout = timeout
        self._cache: dict[str, LookupResult] = {}

    def lookup(self, call: str) -> LookupResult:
        norm = _normalize(call)
        if not norm:
            return _unknown(call, "empty callsign")
        if norm in self._cache:
            return self._cache[norm]
        result = self._fetch(norm)
        if result.status != "unknown":  # do not cache transient failures
            self._cache[norm] = result
        return result

    def _fetch(self, call: str) -> LookupResult:
        url = CALLOOK_URL.format(call=quote(call, safe=""))
        try:
            resp = self._session.get(
                url, headers={"User-Agent": self._user_agent}, timeout=self._timeout
            )
        except Exception as exc:  # timeouts, connection errors
            return _unknown(call, f"callook.info unreachable ({type(exc).__name__})")
        code = getattr(resp, "status_code", 200)
        if code != 200:
            return _unknown(call, f"callook.info returned HTTP {code}")
        try:
            data = resp.json()
        except Exception:
            return _unknown(call, "callook.info returned an unreadable response")
        if not isinstance(data, dict):
            return _unknown(call, "callook.info returned an unreadable response")

        status = str(data.get("status", "")).upper()
        if status == "VALID":
            current = data.get("current")
            licensed = call
            if isinstance(current, dict) and current.get("callsign"):
                licensed = str(current["callsign"]).upper()
            return LookupResult(
                licensed, "licensed", _text(data.get("name")), _location(data), None, None
            )
        if status == "INVALID":
            return LookupResult(
                call, "not_found", None, None, None,
                "not in the current FCC data (US calls only; non-US calls also appear here)",
            )
        if status == "UPDATING":
            return _unknown(call, "callook.info is updating its data, try again later")
        return _unknown(call, "callook.info returned an unexpected status")


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _location(data: dict) -> str | None:
    addr = data.get("address")
    if not isinstance(addr, dict):
        return None
    # line1 is the street; only the city/state/zip line is kept as location.
    return _text(addr.get("line2"))


class QrzXmlLookup:
    """QRZ XML data service client. Needs a username and password."""

    def __init__(
        self,
        username: str,
        password: str,
        session: Any | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        callsign: str = "",
    ) -> None:
        if not username or not password:
            raise ValueError("QRZ username and password are required")
        self._username = username
        self._password = password
        self._user_agent = user_agent(callsign)
        self._session = session if session is not None else _default_session(self._user_agent)
        self._timeout = timeout
        self._key: str | None = None
        self._key_time = 0.0

    def __repr__(self) -> str:
        return "QrzXmlLookup(username=<hidden>, password=<hidden>)"

    def lookup(self, call: str) -> LookupResult:
        norm = _normalize(call)
        if not norm:
            return _unknown(call, "empty callsign")
        for attempt in (0, 1):
            if self._key is None or time.monotonic() - self._key_time > SESSION_MAX_AGE:
                err = self._login()
                if err:
                    return _unknown(norm, err)
            root, err = self._get({"s": self._key, "callsign": norm})
            if root is None:
                return _unknown(norm, err or "QRZ request failed")
            error = _find(root, "Error")
            if error:
                low = error.lower()
                if "session timeout" in low or "invalid session" in low:
                    self._key = None
                    if attempt == 0:
                        continue
                    return _unknown(norm, "QRZ session could not be renewed")
                if "not found" in low:
                    return LookupResult(norm, "not_found", None, None, None, "not found at QRZ")
                return _unknown(norm, "QRZ error: " + error[:80])
            return self._parse(norm, root)
        return _unknown(norm, "QRZ request failed")

    def _login(self) -> str | None:
        root, err = self._get({"username": self._username, "password": self._password})
        if root is None:
            return err
        key = _find(root, "Key")
        if not key:
            return "QRZ login failed"
        self._key = key
        self._key_time = time.monotonic()
        return None

    def _get(self, params: dict) -> tuple[ET.Element | None, str | None]:
        try:
            resp = self._session.get(
                QRZ_URL, params=params, headers={"User-Agent": self._user_agent}, timeout=self._timeout
            )
        except Exception as exc:
            return None, f"QRZ unreachable ({type(exc).__name__})"
        code = getattr(resp, "status_code", 200)
        if code != 200:
            return None, f"QRZ returned HTTP {code}"
        try:
            return ET.fromstring(resp.content if hasattr(resp, "content") else resp.text), None
        except Exception:
            return None, "QRZ returned an unreadable response"

    @staticmethod
    def _parse(call: str, root: ET.Element) -> LookupResult:
        cs = _child(root, "Callsign")
        if cs is None:
            return _unknown(call, "QRZ response had no callsign record")
        f = lambda tag: _text(_find(cs, tag))  # noqa: E731
        name = " ".join(p for p in (f("fname"), f("name")) if p) or None
        city_line = " ".join(p for p in (f("addr2"), f("state"), f("zip")) if p) or None
        return LookupResult(
            (f("call") or call).upper(), "licensed", name, city_line, f("email"), None
        )


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(root: ET.Element, tag: str) -> ET.Element | None:
    for el in root.iter():
        if _local(el.tag) == tag:
            return el
    return None


def _find(root: ET.Element, tag: str) -> str | None:
    el = _child(root, tag)
    return _text(el.text) if el is not None else None


class CompositeLookup:
    """Free source first; QRZ adds email only for licensed calls, when configured."""

    def __init__(self, free: LookupService, qrz: LookupService | None = None) -> None:
        self._free = free
        self._qrz = qrz

    def lookup(self, call: str) -> LookupResult:
        result = self._free.lookup(call)
        if result.status != "licensed" or self._qrz is None:
            return result
        extra = self._qrz.lookup(result.call)
        if extra.status != "licensed":
            return result  # keep the free result if QRZ fails or has no record
        return replace(
            result,
            name=result.name or extra.name,
            location=result.location or extra.location,
            email=extra.email,
        )
