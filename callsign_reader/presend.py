"""Pre-send summary and confirmation before audio goes to Amazon Transcribe.

Requirements 6.7, 12.4. Nothing may be sent unless ``confirm_send`` returns True.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable

# Amazon Transcribe streaming, US East, USD per minute. Billing is actually per
# second and a free tier may apply, so this is an estimate only.
STREAMING_PRICE_PER_MIN = 0.01


@dataclass(frozen=True)
class PreSendSummary:
    clip_count: int
    total_minutes: float
    estimated_cost: float


def summarize(items: Iterable[tuple[str, float]]) -> PreSendSummary:
    """Summarize (name, length_s) pairs."""
    lengths = [max(0.0, float(length)) for _, length in items]
    total_min = sum(lengths) / 60.0
    return PreSendSummary(
        clip_count=len(lengths),
        total_minutes=round(total_min, 1),
        estimated_cost=round(total_min * STREAMING_PRICE_PER_MIN, 2),
    )


def format_summary(summary: PreSendSummary) -> str:
    """Text shown to the operator before asking for confirmation."""
    noun = "recording" if summary.clip_count == 1 else "recordings"
    return (
        f"{summary.clip_count} {noun} to transcribe, "
        f"{summary.total_minutes:.1f} minutes of audio.\n"
        f"Estimated cost: ${summary.estimated_cost:.2f} "
        f"(at ${STREAMING_PRICE_PER_MIN:.2f}/min streaming, US East; "
        "billed per second, free tier may apply)."
    )


def _default_ask(prompt: str) -> str:
    try:
        return input(prompt)
    except EOFError:  # end of input counts as "no"
        return ""


def confirm_send(
    summary: PreSendSummary,
    ask: Callable[[str], object] | None = None,
) -> bool:
    """Return True only on an explicit yes. No clips means no prompt and False."""
    if summary.clip_count <= 0:
        return False
    ask = ask or _default_ask
    answer = ask(format_summary(summary) + "\nSend audio to Amazon Transcribe? [y/N] ")
    if isinstance(answer, bool):
        return answer
    return isinstance(answer, str) and answer.strip().lower() in ("y", "yes")
