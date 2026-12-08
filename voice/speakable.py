"""speakable() — render text for speech (VOI-051): no tracebacks, no spelled-out URLs, speakable times."""

from __future__ import annotations

import re

_URL_RE = re.compile(r"https?://(?:www\.)?([a-zA-Z0-9.-]+\.[a-zA-Z]{2,})(?:/\S*)?")
_TIME24_RE = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
_WS_RE = re.compile(r"\s+")


def _speak_time(m: re.Match) -> str:
    h, minute = int(m.group(1)), int(m.group(2))
    suffix = "am" if h < 12 else "pm"
    h12 = h % 12 or 12
    if minute == 0:
        return f"{h12} {suffix}"
    if minute < 10:
        return f"{h12} oh {minute} {suffix}"
    return f"{h12}:{minute:02d} {suffix}"


def speakable(text: str, *, spell_urls: bool = False) -> str:
    """Transform text so it can be spoken honestly. Never raises; worst case is the input shortened."""
    out = text
    # tracebacks never reach the mouth (ARC-041): a traceback block runs from its marker
    # through the final `SomeError: ...` line; everything after that is normal text again.
    lines = []
    in_tb = False
    for line in out.splitlines():
        if "Traceback (most recent call last)" in line:
            prefix = line.split("Traceback (most recent call last)")[0].strip()
            if prefix:
                lines.append(prefix)
            in_tb = True
            continue
        if in_tb:
            if re.match(r"^[A-Za-z_][\w.]*Error\b", line.strip()):
                in_tb = False  # the error line is the end of the block — and is itself dropped
            continue
        lines.append(line)
    out = "\n".join(lines)
    if not spell_urls:
        out = _URL_RE.sub(lambda m: m.group(1), out)  # speak the domain only, never the full URL
    out = _TIME24_RE.sub(_speak_time, out)
    out = _WS_RE.sub(" ", out).strip()
    return out
