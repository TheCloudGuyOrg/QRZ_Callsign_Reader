"""Rank callsign candidates by lookup status. Pure standard library."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Sequence

from callsign_reader.callsign_parser import Candidate, Source
from callsign_reader.lookup_types import LookupResult


@dataclass(frozen=True)
class RankedCandidate:
    """One distinct call with every source it was found in."""

    call: str
    sources: tuple[Source, ...]
    confidence: float | None  # highest confidence among the merged candidates
    lookup: LookupResult


@dataclass(frozen=True)
class Ranked:
    ordered: tuple[RankedCandidate, ...]

    @property
    def licensed(self) -> tuple[RankedCandidate, ...]:
        return tuple(c for c in self.ordered if c.lookup.status == "licensed")

    @property
    def needs_manual_entry(self) -> bool:
        return not self.licensed


def rank(
    cands: Sequence[Candidate], lookups: Mapping[str, LookupResult]
) -> Ranked:
    """Licensed candidates first, then the rest, each group in input order.

    Identical calls are merged and keep all their sources. A call with no
    lookup entry is treated as status "unknown". Nothing is ever picked:
    every licensed candidate is returned.
    """
    merged: dict[str, tuple[list[Source], float | None]] = {}
    for c in cands:
        sources, conf = merged.setdefault(c.call, ([], None))
        if c.source not in sources:
            sources.append(c.source)
        if c.confidence is not None and (conf is None or c.confidence > conf):
            merged[c.call] = (sources, c.confidence)

    items: list[RankedCandidate] = []
    for call, (sources, conf) in merged.items():
        lookup = lookups.get(call) or LookupResult(
            call, "unknown", None, None, None, "no lookup result"
        )
        items.append(RankedCandidate(call, tuple(sources), conf, lookup))

    licensed = [i for i in items if i.lookup.status == "licensed"]
    others = [i for i in items if i.lookup.status != "licensed"]
    return Ranked(tuple(licensed + others))
