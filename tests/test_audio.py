import struct
import wave

import pytest

from callsign_reader.audio import AudioError, frames_to_mono_16bit, to_mono_16bit


def _write_wav(path, frames, channels, width, rate):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(frames)


def test_mono_16bit_passthrough(tmp_path):
    data = struct.pack("<4h", 0, 100, -100, 32767)
    p = tmp_path / "a.wav"
    _write_wav(p, data, 1, 2, 8000)
    assert to_mono_16bit(p) == (data, 8000)


def test_stereo_16bit_averaged(tmp_path):
    data = struct.pack("<4h", 100, 300, -50, 50)
    p = tmp_path / "s.wav"
    _write_wav(p, data, 2, 2, 44100)
    out, rate = to_mono_16bit(p)
    assert rate == 44100
    assert struct.unpack("<2h", out) == (200, 0)


def test_8bit_unsigned_scaled():
    out = frames_to_mono_16bit(bytes([128, 255, 0]), 1, 1)
    assert struct.unpack("<3h", out) == (0, 127 << 8, -128 << 8)


def test_24bit_and_32bit_scaled():
    v24 = (0x1234).to_bytes(3, "little", signed=False)  # top 16 bits = 0x0012
    out24 = frames_to_mono_16bit(b"\x00" + (0x1234).to_bytes(2, "little"), 1, 3)
    assert struct.unpack("<h", out24) == (0x1234,)
    assert len(v24) == 3
    out32 = frames_to_mono_16bit(struct.pack("<i", 0x12340000), 1, 4)
    assert struct.unpack("<h", out32) == (0x1234,)


def test_duration_preserved_and_partial_frame_dropped():
    out = frames_to_mono_16bit(b"\x01\x00\x02\x00\x03", 2, 2)
    assert len(out) == 2  # one complete stereo frame


def test_invalid_inputs(tmp_path):
    with pytest.raises(AudioError):
        frames_to_mono_16bit(b"", 0, 2)
    with pytest.raises(AudioError):
        frames_to_mono_16bit(b"", 1, 5)
    bad = tmp_path / "bad.wav"
    bad.write_bytes(b"not a wav")
    with pytest.raises(AudioError):
        to_mono_16bit(bad)
