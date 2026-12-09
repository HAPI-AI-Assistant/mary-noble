"""Ack library (VOI-010..014): fixed pregenerated phrases, selection without tape-loop repetition."""

from __future__ import annotations

import json
import random
from dataclasses import dataclass, field

LIBRARY_VERSION = 1

# Phrase text is fixed here in code; WAVs are generated artifacts (spec/04 §5).
# Kinds: ack (first response), nudge (waiting), done_notify (callbacks), error_soft (failure preambles), cancel.
PHRASES: list[dict] = [
    # 12 acks
    {"id": "ack_01", "kind": "ack", "text": "hm, let me check that.", "mood": "neutral"},
    {"id": "ack_02", "kind": "ack", "text": "on it.", "mood": "neutral"},
    {"id": "ack_03", "kind": "ack", "text": "one moment.", "mood": "neutral"},
    {"id": "ack_04", "kind": "ack", "text": "let me see.", "mood": "neutral"},
    {"id": "ack_05", "kind": "ack", "text": "checking.", "mood": "neutral"},
    {"id": "ack_06", "kind": "ack", "text": "right, give me a second.", "mood": "neutral"},
    {"id": "ack_07", "kind": "ack", "text": "looking into it.", "mood": "neutral"},
    {"id": "ack_08", "kind": "ack", "text": "let me look at that.", "mood": "neutral"},
    {"id": "ack_09", "kind": "ack", "text": "okay, working on it.", "mood": "neutral"},
    {"id": "ack_10", "kind": "ack", "text": "hm, interesting, checking.", "mood": "neutral"},
    {"id": "ack_11", "kind": "ack", "text": "give me a moment.", "mood": "neutral"},
    {"id": "ack_12", "kind": "ack", "text": "let me figure that out.", "mood": "neutral"},
    # 10 nudges — generic honest, never invented task content (VOI-012)
    {"id": "nudge_01", "kind": "nudge", "text": "still on it.", "mood": "neutral"},
    {"id": "nudge_02", "kind": "nudge", "text": "that's taking a moment.", "mood": "neutral"},
    {"id": "nudge_03", "kind": "nudge", "text": "still working.", "mood": "neutral"},
    {"id": "nudge_04", "kind": "nudge", "text": "almost there.", "mood": "neutral"},
    {"id": "nudge_05", "kind": "nudge", "text": "this one is a bit slow.", "mood": "neutral"},
    {"id": "nudge_06", "kind": "nudge", "text": "still checking.", "mood": "neutral"},
    {"id": "nudge_07", "kind": "nudge", "text": "I have not forgotten you.", "mood": "neutral"},
    {"id": "nudge_08", "kind": "nudge", "text": "working through it.", "mood": "neutral"},
    {"id": "nudge_09", "kind": "nudge", "text": "that is still going.", "mood": "neutral"},
    {"id": "nudge_10", "kind": "nudge", "text": "a little longer.", "mood": "neutral"},
    # 6 done_notify
    {"id": "done_01", "kind": "done_notify", "text": "finished.", "mood": "happy"},
    {"id": "done_02", "kind": "done_notify", "text": "that is done.", "mood": "happy"},
    {"id": "done_03", "kind": "done_notify", "text": "all done.", "mood": "happy"},
    {"id": "done_04", "kind": "done_notify", "text": "it is ready.", "mood": "happy"},
    {"id": "done_05", "kind": "done_notify", "text": "completed.", "mood": "happy"},
    {"id": "done_06", "kind": "done_notify", "text": "wrapped up.", "mood": "happy"},
    # 6 error_soft — generic preambles; the plain user_message follows (VOI-051, ARC-041)
    {"id": "err_01", "kind": "error_soft", "text": "something went wrong on my end.", "mood": "neutral"},
    {"id": "err_02", "kind": "error_soft", "text": "that did not work.", "mood": "neutral"},
    {"id": "err_03", "kind": "error_soft", "text": "I hit a problem.", "mood": "neutral"},
    {"id": "err_04", "kind": "error_soft", "text": "that failed, sorry.", "mood": "neutral"},
    {"id": "err_05", "kind": "error_soft", "text": "hm, that broke.", "mood": "neutral"},
    {"id": "err_06", "kind": "error_soft", "text": "I could not do that.", "mood": "neutral"},
    {"id": "cancel_01", "kind": "cancel", "text": "okay, dropped it.", "mood": "neutral"},
    {"id": "cancel_02", "kind": "cancel", "text": "stopped.", "mood": "neutral"},
    {"id": "cancel_03", "kind": "cancel", "text": "okay, I let that go.", "mood": "neutral"},
    {"id": "cancel_04", "kind": "cancel", "text": "cancelled.", "mood": "neutral"},
    {"id": "cancel_05", "kind": "cancel", "text": "right, that is off.", "mood": "neutral"},
    {"id": "cancel_06", "kind": "cancel", "text": "never mind, dropped.", "mood": "neutral"},
]

KINDS = ("ack", "nudge", "done_notify", "error_soft", "cancel")
NO_REPEAT_WINDOW = 4  # VOI-011: last 4 per kind excluded


@dataclass
class AckSelector:
    """Random without replacement within a kind; last 4 played per kind excluded (VOI-T07)."""

    rng: random.Random = field(default_factory=random.Random)
    _history: dict[str, list[str]] = field(default_factory=lambda: {k: [] for k in KINDS})

    def select(self, kind: str) -> dict:
        if kind not in KINDS:
            raise ValueError(f"unknown ack kind {kind!r}")
        pool = [p for p in PHRASES if p["kind"] == kind]
        recent = self._history[kind][-NO_REPEAT_WINDOW:]
        fresh = [p for p in pool if p["id"] not in recent]
        if not fresh:  # kind smaller than window — degenerate but never crash
            fresh = pool
        pick = self.rng.choice(fresh)
        self._history[kind].append(pick["id"])
        return pick


def manifest(voice: str, durations_ms: dict[str, int]) -> dict:
    return {
        "version": LIBRARY_VERSION,
        "voice": voice,
        "phrases": [{**p, "wav": f"{p['id']}.wav", "ms": durations_ms.get(p["id"], 0)} for p in PHRASES],
    }


def generate(out_dir, voice: str, synthesize) -> dict:
    """Synthesize every phrase once and write manifest.json + wavs. `synthesize` injected for testability."""
    import wave as wave_mod
    from pathlib import Path

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    durations: dict[str, int] = {}
    for phrase in PHRASES:
        parts = synthesize(phrase["text"])
        wav_bytes = parts[0].wav if isinstance(parts, list) else parts
        (out / f"{phrase['id']}.wav").write_bytes(wav_bytes)
        import io

        with wave_mod.open(io.BytesIO(wav_bytes), "rb") as w:
            durations[phrase["id"]] = int(w.getnframes() / w.getframerate() * 1000)
    m = manifest(voice, durations)
    (out / "manifest.json").write_text(json.dumps(m, indent=2))
    return m
