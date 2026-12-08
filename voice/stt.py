"""faster-whisper STT — port of legacy Face/server/stt.py nearly verbatim (spec/04 §3.5).

Lazy heavy imports as in tts.py; VOI-040 limits enforced: 30 s max audio, 8 MiB max payload —
excess raises, never silent truncation.
"""

from __future__ import annotations

import logging
import tempfile

log = logging.getLogger(__name__)

_model = None


class AudioTooLongError(ValueError):
    pass


class STTUnavailable(RuntimeError):
    pass


def _get_model():
    global _model
    if _model is None:
        try:
            from faster_whisper import WhisperModel
        except ImportError as e:
            raise STTUnavailable("faster-whisper is not installed") from e
        from voice import config

        log.info("loading whisper model %s", config.WHISPER_MODEL)
        _model = WhisperModel(
            config.WHISPER_MODEL,
            device="cpu",
            compute_type="int8",
            cpu_threads=config.WHISPER_CPU_THREADS,
        )
    return _model


def _decode_to_pcm16k(path: str, max_seconds: float | None = None):
    """Decode any ffmpeg-supported container to 16kHz mono float32."""
    import av
    import numpy as np

    resampler = av.audio.resampler.AudioResampler(format="s16", layout="mono", rate=16000)
    frames = []
    total_samples = 0
    max_samples = int(max_seconds * 16000) if max_seconds and max_seconds > 0 else None
    with av.open(path, mode="r") as container:
        for frame in container.decode(audio=0):
            for resampled in resampler.resample(frame):
                samples = resampled.to_ndarray()
                total_samples += samples.size
                if max_samples is not None and total_samples > max_samples:
                    raise AudioTooLongError(f"audio exceeds {max_seconds:g}s limit")
                frames.append(samples)
    if not frames:
        return np.zeros(0, dtype=np.float32)
    pcm = np.concatenate(frames, axis=-1).reshape(-1).astype(np.float32)
    return pcm / 32768.0


def transcribe(audio: bytes, suffix: str = ".webm") -> str:
    """Transcribe browser-recorded audio (webm/opus) to text. VOI-040: payload cap checked by caller too."""
    from voice import config

    if len(audio) > config.STT_MAX_AUDIO_BYTES:
        raise AudioTooLongError(f"audio payload exceeds {config.STT_MAX_AUDIO_BYTES} bytes")
    model = _get_model()
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=True) as f:
        f.write(audio)
        f.flush()
        pcm = _decode_to_pcm16k(f.name, config.STT_MAX_AUDIO_SECONDS)
    if pcm.size == 0:
        return ""
    segments, _ = model.transcribe(pcm, beam_size=config.WHISPER_BEAM_SIZE, vad_filter=True)
    return " ".join(s.text.strip() for s in segments).strip()
