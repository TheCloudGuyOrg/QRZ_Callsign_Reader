"""Rank callsign candidates by lookup status. Pure standard library."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Sequence

from callsign_reader.callsign_parser import Candidate, Source
from callsign_reader.filtering import normalize_call
from callsign_reader.lookup_types import LookupResult


@dataclass(frozen=True)
class RankedCandidate:
    """One distinct call with every source it was found in."""

    call: str
    sources: tuple[Source, ...]
    confidence: float | None  # highest confidence among the merged candidates
    lookup: LookupResult


def _edit_distance_is_one(a: str, b: str) -> bool:
    """True when a and b differ by exactly one insert, delete or substitution."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    i = 0
    while i < len(short) and short[i] == long_[i]:
        i += 1
    return short[i:] == long_[i + 1:]


def near_match(a: str, b: str) -> bool:
    """True when two calls could be the same station heard differently.

    Calls are compared after ``normalize_call``. They match when equal, when
    one contains the other (KM4PE in KM4PEH), or at Levenshtein distance 1.
    """
    na, nb = normalize_call(a), normalize_call(b)
    if not na or not nb:
        return False
    return na == nb or na in nb or nb in na or _edit_distance_is_one(na, nb)


def conflicts(candidates: Sequence[str]) -> list[tuple[str, str]]:
    """Each unordered pair of distinct calls that near-match, in input order."""
    calls = list(dict.fromkeys(candidates))
    return [
        (a, b)
        for i, a in enumerate(calls)
        for b in calls[i + 1:]
        if near_match(a, b)
    ]


@dataclass(frozen=True)
class Ranked:
    ordered: tuple[RankedCandidate, ...]

    @property
    def conflicts(self) -> list[tuple[str, str]]:
        return conflicts([c.call for c in self.ordered])

    @property
    def preselected(self) -> str | None:
        return preselect(self)

    @property
    def preselect_ok(self) -> bool:
        return self.preselected is not None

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


def preselect(ranked: Ranked) -> str | None:
    """The call to prefill, or None when it would be a guess.

    A call is returned only when exactly one candidate is licensed and no
    other candidate, licensed or not, is a near match of it.
    """
    licensed = ranked.licensed
    if len(licensed) != 1:
        return None
    call = licensed[0].call
    for c in ranked.ordered:
        if c.call != call and near_match(call, c.call):
            return None
    return call
