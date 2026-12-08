"""Identifiers and timestamps per spec/00 §9 and spec/01 §2.2 (`Ulid`, `PrefixedId`, `Ts`)."""

from __future__ import annotations

import re
import secrets
import time
from datetime import UTC, datetime

CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_PREFIX = re.compile(r"^[a-z]{2,6}$")


def new_ulid(ms: int | None = None) -> str:
    """26-char Crockford base32 ULID: 48-bit ms timestamp + 80 random bits."""
    if ms is None:
        ms = time.time_ns() // 1_000_000
    if not 0 <= ms < 1 << 48:
        raise ValueError("ULID timestamp out of range")
    value = (ms << 80) | secrets.randbits(80)
    return "".join(CROCKFORD[(value >> shift) & 0x1F] for shift in range(125, -1, -5))


def new_id(prefix: str, ms: int | None = None) -> str:
    if not _PREFIX.match(prefix):
        raise ValueError(f"id prefix must match {_PREFIX.pattern}: {prefix!r}")
    return f"{prefix}_{new_ulid(ms)}"


def now_ts(dt: datetime | None = None) -> str:
    """RFC 3339 UTC with exactly millisecond precision, e.g. 2026-05-11T09:30:00.000Z."""
    dt = (dt or datetime.now(UTC)).astimezone(UTC)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"
