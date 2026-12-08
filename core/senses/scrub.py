"""Second-pass secret scrubber for core ingest (SEN-021). Mirrors helpers/macos/helper Scrubber.swift (SEN-020);
both are tested against tests/fixtures/scrub_corpus.json so the two passes agree."""

from __future__ import annotations

import math
import re
from collections import Counter

REPLACEMENT = "[redacted]"
BUILTIN_PATTERNS = (
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----",
    r"\bsk-[A-Za-z0-9_\-]{16,}",
    r"\bAKIA[0-9A-Z]{16}\b",
    r"\bgh[pousr]_[A-Za-z0-9]{36,}\b",
    r"\bxox[abprs]-[A-Za-z0-9\-]{10,}",
    r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}",
    r"(?i)\b(?:password|passwd|pwd|secret|token|api[_-]?key)\s*[:=]\s*\S+",
    r"(?i)\bbearer\s+[A-Za-z0-9._\-]{16,}",
)
_TOKEN = re.compile(r"[A-Za-z0-9+/=_\-]{20,}")
MIN_ENTROPY = 3.5


def entropy(t: str) -> float:
    n = len(t)
    return -sum(k / n * math.log2(k / n) for k in Counter(t).values())


def looks_secret(t: str) -> bool:
    return any(c.isdigit() for c in t) and any(c.isalpha() for c in t) and entropy(t) >= MIN_ENTROPY


class Scrubber:
    def __init__(self, extra: tuple[str, ...] | list[str] = ()) -> None:
        self.patterns = [re.compile(p) for p in (*BUILTIN_PATTERNS, *extra)]  # extra can only add (SEN-022)

    def scrub(self, text: str) -> tuple[str, int]:
        count = 0
        for p in self.patterns:
            text, n = p.subn(REPLACEMENT, text)
            count += n

        def entropy_sub(m: re.Match[str]) -> str:
            nonlocal count
            if looks_secret(m.group(0)):
                count += 1
                return REPLACEMENT
            return m.group(0)

        return _TOKEN.sub(entropy_sub, text), count
