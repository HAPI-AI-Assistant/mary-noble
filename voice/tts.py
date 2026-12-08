"""Kokoro TTS — port of legacy Face/server/tts.py nearly verbatim (spec/04 §3.6, VOI-050).

Heavy deps (torch/kokoro) are lazy imports: the module imports cleanly without them so
contract tests run hermetically; synthesis raises VoiceUnavailable when they are missing.
"""

from __future__ import annotations

import io
import logging
import re
import wave
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

SAMPLE_RATE = 24000
_pipeline = None
_pipeline_device = None
_force_cpu = False
_SENT_RE = re.compile(r"[^.!?\n]+[.!?]*")


class VoiceUnavailable(RuntimeError):
    pass


def _device_availability():
    try:
        import torch
    except ImportError as e:
        raise VoiceUnavailable("torch is not installed — voice runs text-only (spec/04 §6)") from e
    try:
        cuda = torch.cuda.is_available()
    except Exception:
        cuda = False
    mps_backend = getattr(torch.backends, "mps", None)
    try:
        mps = bool(
            mps_backend
            and mps_backend.is_available()
            and (not hasattr(mps_backend, "is_built") or mps_backend.is_built())
        )
    except Exception:
        mps = False
    return cuda, mps


def resolve_kokoro_device(requested: str | None = None) -> str:
    from voice import config

    requested = (requested or config.KOKORO_DEVICE or "auto").lower()
    cuda, mps = _device_availability()
    if requested == "auto":
        return "cuda" if cuda else "cpu"  # mps opt-in only: measured slower on varied text (legacy)
    if requested == "cuda" and cuda:
        return "cuda"
    if requested == "mps" and mps:
        return "mps"
    if requested in {"cuda", "mps"}:
        log.warning("Kokoro device %r requested but unavailable; falling back to cpu", requested)
    elif requested != "cpu":
        log.warning("unknown Kokoro device %r; falling back to cpu", requested)
    return "cpu"


def _get_pipeline():
    global _pipeline, _pipeline_device, _force_cpu
    if _pipeline is None:
        try:
            from kokoro import KPipeline
        except ImportError as e:
            raise VoiceUnavailable("kokoro is not installed — voice runs text-only (spec/04 §6)") from e
        device = "cpu" if _force_cpu else resolve_kokoro_device()
        log.info("loading Kokoro pipeline on %s", device)
        try:
            _pipeline = KPipeline(lang_code="a", device=device)
            _pipeline_device = device
        except Exception:
            if device == "cpu":
                raise
            log.exception("Kokoro init failed on %s; falling back to cpu", device)
            _pipeline = KPipeline(lang_code="a", device="cpu")
            _pipeline_device = "cpu"
            _force_cpu = True
    return _pipeline


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENT_RE.findall(text) if s.strip()]


@dataclass
class Speech:
    wav: bytes
    words: list[str] = field(default_factory=list)
    wtimes: list[int] = field(default_factory=list)  # ms
    wdurations: list[int] = field(default_factory=list)  # ms


def _to_wav(audio) -> bytes:
    import numpy as np

    pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def _chunk_audio(chunk):
    import numpy as np

    a = getattr(chunk, "audio", None)
    if a is None and hasattr(chunk, "output"):
        a = getattr(chunk.output, "audio", None)
    if a is None:  # tuple-style (gs, ps, audio)
        a = chunk[2]
    return np.asarray(a, dtype=np.float32)


def _word_times(chunk, offset_s: float) -> tuple[list, list, list]:
    """Word timings from Kokoro tokens (start_ts/end_ts in seconds), offset applied."""
    words, wtimes, wdurations = [], [], []
    for t in getattr(chunk, "tokens", None) or []:
        text = getattr(t, "text", None)
        start, end = getattr(t, "start_ts", None), getattr(t, "end_ts", None)
        if text and text.strip() and start is not None and end is not None:
            words.append(text.strip())
            wtimes.append(int((offset_s + start) * 1000))
            wdurations.append(max(1, int((end - start) * 1000)))
    return words, wtimes, wdurations


def _synthesize_once(text: str) -> list[Speech]:
    import numpy as np

    from voice import config

    pipeline = _get_pipeline()
    out = []
    for sentence in split_sentences(text):
        parts, words, wtimes, wdurations = [], [], [], []
        offset_s = 0.0
        for chunk in pipeline(sentence, voice=config.KOKORO_VOICE):
            audio = _chunk_audio(chunk)
            w, wt, wd = _word_times(chunk, offset_s)
            words += w
            wtimes += wt
            wdurations += wd
            offset_s += len(audio) / SAMPLE_RATE
            parts.append(audio)
        if parts:
            out.append(
                Speech(
                    wav=_to_wav(np.concatenate(parts)),
                    words=words,
                    wtimes=wtimes,
                    wdurations=wdurations,
                )
            )
    return out


def synthesize(text: str) -> list[Speech]:
    """Synthesize text -> one Speech per sentence, with word timings. First sentence streams first (VOI-050)."""
    global _pipeline, _pipeline_device, _force_cpu
    try:
        return _synthesize_once(text)
    except RuntimeError:
        if _force_cpu or _pipeline_device not in {"mps", "cuda"}:
            raise
        log.exception("Kokoro inference failed on %s; retrying on cpu", _pipeline_device)
        _pipeline = None
        _pipeline_device = None
        _force_cpu = True
        return _synthesize_once(text)
