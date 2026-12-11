"""Build and parse a single ADIF QSO record. Pure functions, no I/O.

Record layout (each field is ``<NAME:length>value``)::

    <CALL:n>..<QSO_DATE:8>YYYYMMDD<TIME_ON:6>HHMMSS<FREQ:n>MHz<BAND:n>..
    <MODE:n>..[<SUBMODE:n>..]<EOR>

Radio mode mapping (kept deliberately small):

* ``DV`` (D-STAR digital voice) -> ``MODE=DIGITALVOICE`` and ``SUBMODE=DSTAR``
* ``FM`` -> ``MODE=FM`` (no submode)
* any other mode is upper-cased and written unchanged

BAND is derived from the frequency using the standard amateur band edges
in ``BANDS``. A frequency outside every band raises ``BandError``.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

# (band, lower MHz, upper MHz), edges inclusive. Based on the ADIF band list.
BANDS: tuple[tuple[str, float, float], ...] = (
    ("2190m", 0.1357, 0.1378),
    ("630m", 0.472, 0.479),
    ("560m", 0.501, 0.504),
    ("160m", 1.8, 2.0),
    ("80m", 3.5, 4.0),
    ("60m", 5.06, 5.45),
    ("40m", 7.0, 7.3),
    ("30m", 10.1, 10.15),
    ("20m", 14.0, 14.35),
    ("17m", 18.068, 18.168),
    ("15m", 21.0, 21.45),
    ("12m", 24.89, 24.99),
    ("10m", 28.0, 29.7),
    ("8m", 40.0, 45.0),
    ("6m", 50.0, 54.0),
    ("5m", 54.000001, 69.9),
    ("4m", 70.0, 71.0),
    ("2m", 144.0, 148.0),
    ("1.25m", 222.0, 225.0),
    ("70cm", 420.0, 450.0),
    ("33cm", 902.0, 928.0),
    ("23cm", 1240.0, 1300.0),
)


class MissingField(ValueError):
    """A required ADIF field is missing or empty. ``field`` names it."""

    def __init__(self, field: str) -> None:
        super().__init__(f"Missing required ADIF field: {field}")
        self.field = field


class BandError(ValueError):
    """The band cannot be derived from the frequency."""


def band_for_freq(freq_mhz: float) -> str:
    """Return the ADIF band name for a frequency in MHz."""
    for name, low, high in BANDS:
        if low <= freq_mhz <= high:
            return name
    raise BandError(f"Cannot derive band for frequency {freq_mhz} MHz")


def _field(name: str, value: str) -> str:
    return f"<{name}:{len(value)}>{value}"


def _format_freq(freq_mhz: float) -> str:
    text = f"{freq_mhz:.6f}".rstrip("0")
    return text + "0" if text.endswith(".") else text


def _is_blank(value: object) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def build_adif(call, time_utc, freq_mhz, mode, station_callsign=None) -> str:
    """Build one ADIF record.

    ``time_utc`` is a datetime; naive values are taken as UTC, aware values
    are converted to UTC. ``freq_mhz`` is a positive number in MHz.
    ``station_callsign`` (optional) adds ``<STATION_CALLSIGN>``, which QRZ
    requires on upload. Raises ``MissingField`` (naming the field) if call, time, frequency or
    mode is missing or empty, and ``BandError`` if no band fits.
    """
    if _is_blank(call):
        raise MissingField("CALL")
    if time_utc is None:
        raise MissingField("TIME_ON")
    if freq_mhz is None or _is_blank(freq_mhz):
        raise MissingField("FREQ")
    if _is_blank(mode):
        raise MissingField("MODE")

    freq = float(freq_mhz)
    if freq <= 0:
        raise MissingField("FREQ")
    band = band_for_freq(freq)

    if time_utc.tzinfo is not None:
        time_utc = time_utc.astimezone(timezone.utc)

    mode_name = str(mode).strip().upper()
    submode = None
    if mode_name == "DV":
        mode_name, submode = "DIGITALVOICE", "DSTAR"

    parts = [
        _field("CALL", str(call).strip().upper()),
        _field("QSO_DATE", time_utc.strftime("%Y%m%d")),
        _field("TIME_ON", time_utc.strftime("%H%M%S")),
        _field("FREQ", _format_freq(freq)),
        _field("BAND", band),
        _field("MODE", mode_name),
    ]
    if submode:
        parts.append(_field("SUBMODE", submode))
    if not _is_blank(station_callsign):
        parts.insert(1, _field("STATION_CALLSIGN", str(station_callsign).strip().upper()))
    return "".join(parts) + "<EOR>"


_TAG = re.compile(r"<([A-Za-z_0-9]+)(?::(\d+)(?::[A-Za-z])?)?>")


def parse_adif(text: str) -> dict[str, str]:
    """Read one ADIF record into ``{FIELD_NAME: value}`` (names upper-cased).

    Values are read by the declared length, so they may contain ``<``.
    Parsing stops at ``<EOR>``.
    """
    result: dict[str, str] = {}
    pos = 0
    while True:
        m = _TAG.search(text, pos)
        if m is None:
            break
        name = m.group(1).upper()
        if name == "EOR":
            break
        if name == "EOH":
            result.clear()
            pos = m.end()
            continue
        if m.group(2) is None:
            pos = m.end()
            continue
        length = int(m.group(2))
        start = m.end()
        result[name] = text[start:start + length]
        pos = start + length
    return result
