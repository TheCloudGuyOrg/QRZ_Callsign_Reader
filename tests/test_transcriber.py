"""Sanity tests for transcriber.py using fakes only. No AWS calls."""

import threading
import time
from types import SimpleNamespace as NS

import pytest

from callsign_reader.callsign_parser import Transcript
from callsign_reader.transcriber import (
    MAX_FRAME_BYTES,
    AwsStreamingTranscriber,
    frame_bytes,
    transcribe_all,
)


class FakeTranscriber:
    def __init__(self, fail_on=(), delay=0.0):
        self.fail_on = set(fail_on)
        self.delay = delay
        self.active = 0
        self.max_active = 0
        self.lock = threading.Lock()

    def transcribe(self, pcm, rate):
        with self.lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            time.sleep(self.delay)
            if pcm in self.fail_on:
                raise RuntimeError("boom")
            return [Transcript([(pcm.decode(), 0.9)])]
        finally:
            with self.lock:
                self.active -= 1


def test_batch_order_and_error_capture():
    items = [("a", b"a", 8000), ("b", b"b", 8000), ("c", b"c", 8000)]
    res = transcribe_all(items, FakeTranscriber(fail_on={b"b"}), concurrency=2)
    assert [r.name for r in res] == ["a", "b", "c"]
    assert res[0].ok and res[2].ok
    assert not res[1].ok
    assert res[1].error.name == "b" and "boom" in res[1].error.message
    assert res[0].transcripts[0].alternatives == [("a", 0.9)]


def test_concurrency_is_bounded():
    fake = FakeTranscriber(delay=0.05)
    items = [(str(i), b"x", 8000) for i in range(8)]
    res = transcribe_all(items, fake, concurrency=3)
    assert all(r.ok for r in res)
    assert 1 < fake.max_active <= 3


def test_empty_and_bad_concurrency():
    assert transcribe_all([], FakeTranscriber()) == []
    with pytest.raises(ValueError):
        transcribe_all([("a", b"a", 8000)], FakeTranscriber(), concurrency=0)


# --- AwsStreamingTranscriber with a mocked streaming client -----------------


class FakeInput:
    def __init__(self):
        self.chunks = []
        self.ended = False

    async def send_audio_event(self, audio_chunk):
        self.chunks.append(audio_chunk)

    async def end_stream(self):
        self.ended = True


def _alt(text, confs):
    items = [NS(item_type="pronunciation", confidence=c) for c in confs]
    items.append(NS(item_type="punctuation", confidence=None))
    return NS(transcript=text, items=items)


class FakeOutput:
    def __init__(self, events):
        self.events = events

    def __aiter__(self):
        return self._gen()

    async def _gen(self):
        for e in self.events:
            yield e


class FakeClient:
    def __init__(self, events):
        self.events = events
        self.kwargs = None
        self.input = FakeInput()

    async def start_stream_transcription(self, **kwargs):
        self.kwargs = kwargs
        return NS(input_stream=self.input, output_stream=FakeOutput(self.events))


def test_aws_transcriber_with_mock_client():
    events = [
        NS(transcript=NS(results=[NS(is_partial=True, alternatives=[_alt("k r", [0.5])])])),
        NS(
            transcript=NS(
                results=[
                    NS(
                        is_partial=False,
                        alternatives=[_alt("kilo romeo", [0.9, 0.7]), _alt("", [])],
                    )
                ]
            )
        ),
    ]
    client = FakeClient(events)
    t = AwsStreamingTranscriber(vocabulary_name="vocab1", client=client)
    pcm = b"\x00\x01" * 20000
    out = t.transcribe(pcm, 16000)
    assert client.kwargs == {
        "language_code": "en-US",
        "media_sample_rate_hz": 16000,
        "media_encoding": "pcm",
        "vocabulary_name": "vocab1",
    }
    assert b"".join(client.input.chunks) == pcm and client.input.ended
    assert len(out) == 1
    (text, conf), = out[0].alternatives
    assert text == "kilo romeo" and conf == pytest.approx(0.8)


def test_aws_transcriber_defaults():
    t = AwsStreamingTranscriber()
    assert t.region == "us-east-1" and t.vocabulary_name is None
    client = FakeClient([])
    AwsStreamingTranscriber(client=client).transcribe(b"\x00\x00", 8000)
    assert "vocabulary_name" not in client.kwargs


# --- Frame size (task 16.1) --------------------------------------------------


def test_frame_bytes_values():
    assert frame_bytes(8000) == 1600  # 100 ms
    assert frame_bytes(16000) == 3200


@pytest.mark.parametrize("rate", [1, 7, 8000, 11025, 16000, 44100, 48000, 10_000_000])
def test_frame_bytes_even_and_bounded(rate):
    n = frame_bytes(rate)
    assert n % 2 == 0 and 2 <= n <= MAX_FRAME_BYTES


def test_streaming_loop_sends_frames_with_remainder():
    client = FakeClient([])
    pcm = b"\x01\x02" * 2000 + b"\x03\x04" * 100  # 4200 bytes at 8 kHz
    AwsStreamingTranscriber(client=client).transcribe(pcm, 8000)
    chunks = client.input.chunks
    assert [len(c) for c in chunks] == [1600, 1600, 1000]
    assert b"".join(chunks) == pcm and client.input.ended
