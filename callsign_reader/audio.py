"""Convert WAV audio to mono 16-bit PCM (Req 6.2). Standard library only."""

from __future__ import annotations

import sys
import wave
from array import array
from pathlib import Path

SUPPORTED_WIDTHS = (1, 2, 3, 4)


class AudioError(ValueError):
    """The audio cannot be converted."""


def _samples(frames: bytes, width: int) -> list[int]:
    """Decode little-endian PCM frames to signed ints scaled to 16-bit range."""
    if width == 1:  # 8-bit WAV is unsigned
        return [(b - 128) << 8 for b in frames]
    if width == 2:
        arr = array("h")
        arr.frombytes(frames)
        if sys.byteorder == "big":
            arr.byteswap()
        return list(arr)
    if width == 3:
        return [
            int.from_bytes(frames[i + 1 : i + 3], "little", signed=True)
            for i in range(0, len(frames), 3)
        ]
    if width == 4:
        arr = array("i")
        if arr.itemsize != 4:  # pragma: no cover - platform guard
            raise AudioError("32-bit decoding unsupported on this platform")
        arr.frombytes(frames)
        if sys.byteorder == "big":
            arr.byteswap()
        return [s >> 16 for s in arr]
    raise AudioError(f"unsupported sample width: {width} bytes")


def frames_to_mono_16bit(frames: bytes, channels: int, sample_width: int) -> bytes:
    """Convert raw little-endian PCM frames to mono 16-bit PCM bytes.

    Channels are mixed by averaging. A trailing partial frame is dropped, so
    the output holds exactly one sample per complete input frame.
    """
    if channels < 1:
        raise AudioError(f"invalid channel count: {channels}")
    if sample_width not in SUPPORTED_WIDTHS:
        raise AudioError(f"unsupported sample width: {sample_width} bytes")
    frame_size = channels * sample_width
    frames = frames[: len(frames) - (len(frames) % frame_size)]
    samples = _samples(frames, sample_width)
    if channels > 1:
        samples = [
            sum(samples[i : i + channels]) // channels
            for i in range(0, len(samples), channels)
        ]
    out = array("h", samples)
    if sys.byteorder == "big":
        out.byteswap()
    return out.tobytes()


def to_mono_16bit(path: str | Path) -> tuple[bytes, int]:
    """Read a WAV file and return (mono 16-bit PCM bytes, sample rate)."""
    try:
        with wave.open(str(path), "rb") as wav:
            channels = wav.getnchannels()
            width = wav.getsampwidth()
            rate = wav.getframerate()
            frames = wav.readframes(wav.getnframes())
    except (wave.Error, EOFError) as exc:
        raise AudioError(f"cannot read WAV {path}: {exc}") from exc
    return frames_to_mono_16bit(frames, channels, width), rate
