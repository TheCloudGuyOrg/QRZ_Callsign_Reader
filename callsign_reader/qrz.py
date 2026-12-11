"""QRZ Logbook client: upload one ADIF record, check status, find the key.

The API key is never written to output. Every message, exception text and
log line built here passes through ``redact``.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Any, Iterable, Optional, Protocol
from urllib.parse import parse_qsl

from .adif import MissingField, parse_adif

QRZ_URL = "https://logbook.qrz.com/api"
USER_AGENT_PREFIX = "CallSignReader/0.1"
DEFAULT_TIMEOUT = 10.0
DEFAULT_SERVICE = "callsign-reader-qrz"
ENV_VAR = "QRZ_API_KEY"
REDACTED = "[REDACTED]"

log = logging.getLogger(__name__)


def redact(text: object, secrets: Iterable[Optional[str]]) -> str:
    """Replace every non-empty secret value in ``text`` with ``[REDACTED]``."""
    out = str(text)
    for secret in sorted({s for s in secrets if s}, key=len, reverse=True):
        out = out.replace(secret, REDACTED)
    return out


class QrzKeyError(RuntimeError):
    """No QRZ API key could be found."""


@dataclass(frozen=True)
class UploadResult:
    ok: bool
    logid: Optional[str]
    reason: Optional[str]
    raw_redacted: str
    result: str = ""  # OK, REPLACE, FAIL, AUTH, or ERROR (HTTP/network)


class QrzClient(Protocol):
    def upload(self, adif: str) -> UploadResult: ...


def user_agent(callsign: str) -> str:
    return f"{USER_AGENT_PREFIX} ({callsign})"


def get_api_key(account: str, service: str = DEFAULT_SERVICE) -> str:
    """Return the key from env ``QRZ_API_KEY``, else the system keyring.

    ``account`` is the operator callsign (first own call)."""
    key = os.environ.get(ENV_VAR, "").strip()
    if key:
        return key
    keychain_note = ""
    try:
        import keyring

        key = (keyring.get_password(service, account) or "").strip()
        if key:
            return key
    except Exception as exc:  # no keyring backend (headless Linux) or backend error
        keychain_note = f" (keyring unavailable: {type(exc).__name__})"
    raise QrzKeyError(
        f"QRZ API key not found. Two ways to provide it: (1) set the "
        f"environment variable {ENV_VAR}; (2) store it in the system keyring "
        f"(macOS Keychain, Windows Credential Manager, or a Linux Secret "
        f"Service) under service '{service}' and account '{account}'"
        f"{keychain_note}. See the QRZ Key section of README.md."
    )


def _parse_response(body: str) -> dict[str, str]:
    return {k.upper(): v for k, v in parse_qsl(body.strip(), keep_blank_values=True)}


class QrzLogbookClient:
    def __init__(self, api_key: str, session: Any = None,
                 timeout: float = DEFAULT_TIMEOUT, url: str = QRZ_URL,
                 replace: bool = False, callsign: str = "") -> None:
        if not api_key:
            raise QrzKeyError("QRZ API key is empty")
        self._key = api_key
        self._url = url
        self._timeout = timeout
        self._replace = replace
        self._user_agent = user_agent(callsign)
        if session is None:
            import requests

            session = requests.Session()
        self._session = session

    def _redact(self, text: object) -> str:
        return redact(text, [self._key])

    def _post(self, fields: dict[str, str]) -> tuple[Optional[dict[str, str]], str, str]:
        """Return (parsed or None, redacted raw, error text)."""
        data = {"KEY": self._key, **fields}
        try:
            resp = self._session.post(
                self._url, data=data, headers={"User-Agent": self._user_agent},
                timeout=self._timeout)
            status = getattr(resp, "status_code", 200)
            body = getattr(resp, "text", "") or ""
        except Exception as exc:
            err = self._redact(f"QRZ request failed: {type(exc).__name__}: {exc}")
            log.warning("%s", err)
            return None, "", err
        raw = self._redact(body)
        if isinstance(status, int) and status >= 400:
            err = f"QRZ HTTP error {status}"
            log.warning("%s", err)
            return None, raw, err
        return _parse_response(body), raw, ""

    def upload(self, adif: str) -> UploadResult:
        fields = parse_adif(adif)
        if not fields.get("STATION_CALLSIGN", "").strip():
            raise MissingField("STATION_CALLSIGN")
        payload = {"ACTION": "INSERT", "ADIF": adif}
        if self._replace:
            payload["OPTION"] = "REPLACE"
        parsed, raw, err = self._post(payload)
        if parsed is None:
            return UploadResult(False, None, err, raw, "ERROR")
        result = parsed.get("RESULT", "").upper()
        logid = parsed.get("LOGID") or parsed.get("LOGIDS") or None
        reason = self._redact(parsed["REASON"]) if parsed.get("REASON") else None
        if result in ("OK", "REPLACE"):
            if result == "REPLACE" and not reason:
                reason = "Existing QRZ record was replaced"
            return UploadResult(True, logid, reason, raw, result)
        if result == "AUTH":
            reason = reason or "QRZ key is invalid or lacks privileges"
        elif not reason:
            reason = ("QRZ returned an unexpected response (RESULT="
                      f"{self._redact(result) or 'missing'})")
        return UploadResult(False, None, reason, raw, result or "ERROR")

    def status(self) -> UploadResult:
        parsed, raw, err = self._post({"ACTION": "STATUS"})
        if parsed is None:
            return UploadResult(False, None, err, raw, "ERROR")
        result = parsed.get("RESULT", "").upper()
        if result == "OK":
            return UploadResult(True, None, None, raw, result)
        reason = self._redact(parsed.get("REASON") or "QRZ key check failed")
        return UploadResult(False, None, reason, raw, result or "ERROR")
