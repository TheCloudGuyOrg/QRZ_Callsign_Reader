"""Shared lookup result type. Pure standard library."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class LookupResult:
    call: str
    status: Literal["licensed", "not_found", "unknown"]
    name: str | None
    location: str | None
    email: str | None
    reason: str | None  # set when status is "unknown"
