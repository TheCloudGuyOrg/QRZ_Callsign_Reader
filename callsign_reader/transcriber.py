"""Speech to text for recordings, behind a synchronous Transcriber protocol.

`AwsStreamingTranscriber` uses the amazon-transcribe streaming client. It
creates no AWS resources: audio goes over the streaming API only.
`transcribe_all` runs a batch with bounded concurrency and keeps going when
one clip fails (Requirements 6.5, 6.6, 6.8).

Notes on the installed amazon-transcribe (0.6.x) API:

- `TranscribeStreamingClient.start_stream_transcription` has no
  `max_alternatives` or `show_alternatives` argument, so alternatives cannot
  be requested. The transcriber keeps every alternative the service returns
  in each final result. Each alternative's confidence is the mean confidence
  of its pronunciation items, or None when the service gave none.
- The client takes a `region` but no profile. A profile is applied through a
  credential resolver built on the CRT profile provider. Credentials are
  never read or printed here.
"""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Protocol, Sequence

from callsign_reader.callsign_parser import Transcript

DEFAULT_REGION = "us-east-1"
LANGUAGE_CODE = "en-US"
MEDIA_ENCODING = "pcm"
MAX_FRAME_BYTES = 32 * 1024  # service limit per audio event
FRAME_SECONDS = 0.1  # docs recommend 50 to 200 ms per chunk for PCM


def frame_bytes(rate: int) -> int:
    """Bytes per audio event for mono 16-bit PCM: about 100 ms of audio.

    Always even (whole samples), at least 2, and never above the 32 KB limit.
    """
    n = int(round(rate * 2 * FRAME_SECONDS))
    n -= n % 2
    return max(2, min(n, MAX_FRAME_BYTES))


class Transcriber(Protocol):
    def transcribe(self, pcm: bytes, rate: int) -> list[Transcript]: ...


@dataclass(frozen=True)
class ClipError:
    name: str
    message: str


@dataclass(frozen=True)
class ClipResult:
    """Outcome for one clip: transcripts on success, an error otherwise."""

    name: str
    transcripts: list[Transcript] = field(default_factory=list)
    error: ClipError | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


def _alternative_confidence(alt: Any) -> float | None:
    scores = [
        item.confidence
        for item in (getattr(alt, "items", None) or [])
        if getattr(item, "item_type", None) == "pronunciation"
        and getattr(item, "confidence", None) is not None
    ]
    return sum(scores) / len(scores) if scores else None


def result_to_transcript(result: Any) -> Transcript | None:
    """Convert one streaming Result to a Transcript. Partial results give None."""
    if getattr(result, "is_partial", False):
        return None
    pairs: list[tuple[str, float | None]] = []
    for alt in result.alternatives or []:
        text = (alt.transcript or "").strip()
        if text:
            pairs.append((text, _alternative_confidence(alt)))
    return Transcript(alternatives=pairs) if pairs else None


def _make_profile_resolver(profile: str):
    from amazon_transcribe import AWSCRTEventLoop
    from amazon_transcribe.auth import CredentialResolver
    from awscrt.auth import AwsCredentialsProvider
    import asyncio as _asyncio

    class _ProfileResolver(CredentialResolver):
        def __init__(self) -> None:
            self._provider = AwsCredentialsProvider.new_profile(
                AWSCRTEventLoop().bootstrap, profile_name=profile
            )

        async def get_credentials(self):
            return await _asyncio.wrap_future(self._provider.get_credentials())

    return _ProfileResolver()


class AwsStreamingTranscriber:
    """Amazon Transcribe streaming client, en-US, PCM input."""

    def __init__(
        self,
        region: str = DEFAULT_REGION,
        profile: str | None = None,
        vocabulary_name: str | None = None,
        client: Any = None,
    ) -> None:
        self.region = region or DEFAULT_REGION
        self.profile = profile
        self.vocabulary_name = vocabulary_name
        self._client = client  # injectable for tests

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        from amazon_transcribe.client import TranscribeStreamingClient

        resolver = None
        if self.profile and self.profile != "default":
            resolver = _make_profile_resolver(self.profile)
        return TranscribeStreamingClient(
            region=self.region, credential_resolver=resolver
        )

    def transcribe(self, pcm: bytes, rate: int) -> list[Transcript]:
        return asyncio.run(self._transcribe(pcm, rate))

    async def _transcribe(self, pcm: bytes, rate: int) -> list[Transcript]:
        client = self._get_client()
        kwargs: dict[str, Any] = dict(
            language_code=LANGUAGE_CODE,
            media_sample_rate_hz=rate,
            media_encoding=MEDIA_ENCODING,
        )
        if self.vocabulary_name:
            kwargs["vocabulary_name"] = self.vocabulary_name
        stream = await client.start_stream_transcription(**kwargs)

        transcripts: list[Transcript] = []

        async def send() -> None:
            size = frame_bytes(rate)
            for i in range(0, len(pcm), size):
                await stream.input_stream.send_audio_event(
                    audio_chunk=pcm[i : i + size]
                )
            await stream.input_stream.end_stream()

        async def receive() -> None:
            async for event in stream.output_stream:
                transcript = getattr(event, "transcript", None)
                for result in getattr(transcript, "results", None) or []:
                    t = result_to_transcript(result)
                    if t is not None:
                        transcripts.append(t)

        await asyncio.gather(send(), receive())
        return transcripts


def transcribe_all(
    items: Sequence[tuple[str, bytes, int]],
    transcriber: Transcriber,
    concurrency: int = 5,
) -> list[ClipResult]:
    """Transcribe (name, pcm, rate) items, at most `concurrency` at a time.

    Returns one ClipResult per item, in input order. A failing clip yields a
    ClipResult with an error and does not stop the others.
    """
    if concurrency < 1:
        raise ValueError("concurrency must be at least 1")
    if not items:
        return []

    async def run() -> list[ClipResult]:
        sem = asyncio.Semaphore(concurrency)
        loop = asyncio.get_running_loop()
        with ThreadPoolExecutor(max_workers=concurrency) as pool:

            async def one(name: str, pcm: bytes, rate: int) -> ClipResult:
                async with sem:
                    try:
                        out = await loop.run_in_executor(
                            pool, transcriber.transcribe, pcm, rate
                        )
                        return ClipResult(name, list(out))
                    except Exception as exc:  # per-clip isolation (Req 6.6)
                        msg = f"{type(exc).__name__}: {exc}".rstrip(": ")
                        return ClipResult(name, [], ClipError(name, msg))

            return list(await asyncio.gather(*(one(*it) for it in items)))

    return asyncio.run(run())
