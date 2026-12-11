"""Load and validate the CallSign Reader config (TOML)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

DEFAULT_REGION = "us-east-1"
DEFAULT_CONCURRENCY = 5
DEFAULT_WINDOW_SECONDS = 120
DEFAULT_SESSION_GAP_SECONDS = 300
DEFAULT_KEYCHAIN_SERVICE = "callsign-reader-qrz"
DEFAULT_RECORDINGS_DIR = "Recordings/Voice"
DEFAULT_VOICETX_DIR = "Recordings/VoiceTx"
DEFAULT_LOGS_DIR = "QRZ_Logs"


class ConfigError(ValueError):
    """A config value is missing or invalid. ``setting`` names it."""

    def __init__(self, setting: str, problem: str):
        self.setting = setting
        self.problem = problem
        super().__init__(f"config setting '{setting}': {problem}")


@dataclass(frozen=True)
class Config:
    radio_utc_offset_hours: float
    own_calls: tuple[str, ...] = ()
    match_window_seconds: int = DEFAULT_WINDOW_SECONDS
    recordings_dir: Path = Path(DEFAULT_RECORDINGS_DIR)
    voicetx_dir: Path = Path(DEFAULT_VOICETX_DIR)
    logs_dir: Path = Path(DEFAULT_LOGS_DIR)
    channel_list: Path | None = None
    aws_profile: str | None = None
    aws_region: str = DEFAULT_REGION
    transcribe_concurrency: int = DEFAULT_CONCURRENCY
    qrz_keychain_service: str = DEFAULT_KEYCHAIN_SERVICE
    session_gap_seconds: int = DEFAULT_SESSION_GAP_SECONDS

    @property
    def session_gap(self) -> timedelta:
        return timedelta(seconds=self.session_gap_seconds)

    @property
    def utc_offset(self) -> timedelta:
        return timedelta(hours=self.radio_utc_offset_hours)

    @property
    def match_window(self) -> timedelta:
        return timedelta(seconds=self.match_window_seconds)


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _str(data: dict, key: str, default: str | None) -> str | None:
    if key not in data:
        return default
    v = data[key]
    if not isinstance(v, str) or not v.strip():
        raise ConfigError(key, "must be a non-empty string")
    return v.strip()


def _pos_int(data: dict, key: str, default: int) -> int:
    if key not in data:
        return default
    v = data[key]
    if isinstance(v, bool) or not isinstance(v, int) or v < 1:
        raise ConfigError(key, "must be a whole number of at least 1")
    return v


def _path(data: dict, key: str, default: str | None, base: Path | None) -> Path | None:
    raw = _str(data, key, default)
    if raw is None:
        return None
    p = Path(raw).expanduser()
    if base is not None and not p.is_absolute():
        p = base / p
    return p


def config_from_dict(data: dict[str, Any], base_dir: Path | None = None) -> Config:
    """Validate a parsed TOML table. Relative paths resolve against ``base_dir``."""
    if "radio_utc_offset_hours" not in data:
        raise ConfigError(
            "radio_utc_offset_hours",
            "required but missing (hours from UTC, e.g. -7); set it before any upload",
        )
    off = data["radio_utc_offset_hours"]
    if not _is_number(off) or not -14 <= off <= 14:
        raise ConfigError("radio_utc_offset_hours", "must be a number between -14 and 14")

    if "own_calls" not in data:
        raise ConfigError(
            "own_calls", "required but missing (your callsign, e.g. [\"N0CALL\"])"
        )
    raw = data["own_calls"]
    if not isinstance(raw, list) or not all(isinstance(c, str) and c.strip() for c in raw):
        raise ConfigError("own_calls", "must be a list of non-empty strings")
    if not raw:
        raise ConfigError(
            "own_calls", "must list at least one callsign (the first is your station call)"
        )
    calls = tuple(c.strip().upper() for c in raw)

    window = _pos_int(data, "match_window_seconds", DEFAULT_WINDOW_SECONDS)

    return Config(
        radio_utc_offset_hours=off,
        own_calls=calls,
        match_window_seconds=window,
        recordings_dir=_path(data, "recordings_dir", DEFAULT_RECORDINGS_DIR, base_dir),
        voicetx_dir=_path(data, "voicetx_dir", DEFAULT_VOICETX_DIR, base_dir),
        logs_dir=_path(data, "logs_dir", DEFAULT_LOGS_DIR, base_dir),
        channel_list=_path(data, "channel_list", None, base_dir),
        aws_profile=_str(data, "aws_profile", None),
        aws_region=_str(data, "aws_region", DEFAULT_REGION),
        transcribe_concurrency=_pos_int(data, "transcribe_concurrency", DEFAULT_CONCURRENCY),
        qrz_keychain_service=_str(data, "qrz_keychain_service", DEFAULT_KEYCHAIN_SERVICE),
        session_gap_seconds=_pos_int(data, "session_gap_seconds", DEFAULT_SESSION_GAP_SECONDS),
    )


def load_config(path: Path | str) -> Config:
    """Read and validate a TOML config file. Relative paths resolve against its folder."""
    path = Path(path)
    try:
        with path.open("rb") as f:
            data = tomllib.load(f)
    except FileNotFoundError:
        raise ConfigError("config file", f"not found: {path}") from None
    except tomllib.TOMLDecodeError as e:
        raise ConfigError("config file", f"invalid TOML in {path}: {e}") from None
    return config_from_dict(data, base_dir=path.resolve().parent)


def _q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def dump_config(cfg: Config) -> str:
    """Render a Config as TOML that :func:`load_config` reads back equal."""
    lines = [
        f"own_calls = [{', '.join(_q(c) for c in cfg.own_calls)}]",
        f"radio_utc_offset_hours = {cfg.radio_utc_offset_hours!r}",
        f"match_window_seconds = {cfg.match_window_seconds}",
        f"recordings_dir = {_q(str(cfg.recordings_dir))}",
        f"voicetx_dir = {_q(str(cfg.voicetx_dir))}",
        f"logs_dir = {_q(str(cfg.logs_dir))}",
    ]
    if cfg.channel_list is not None:
        lines.append(f"channel_list = {_q(str(cfg.channel_list))}")
    if cfg.aws_profile is not None:
        lines.append(f"aws_profile = {_q(cfg.aws_profile)}")
    lines += [
        f"aws_region = {_q(cfg.aws_region)}",
        f"transcribe_concurrency = {cfg.transcribe_concurrency}",
        f"qrz_keychain_service = {_q(cfg.qrz_keychain_service)}",
        f"session_gap_seconds = {cfg.session_gap_seconds}",
    ]
    return "\n".join(lines) + "\n"
