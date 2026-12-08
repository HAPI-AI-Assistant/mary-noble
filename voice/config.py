"""Voice configuration (spec/04 §8). Env-first for P0.8; face.toml wiring arrives with the shell."""

from __future__ import annotations

import os

WHISPER_MODEL = os.getenv("WHISPER_MODEL", "base.en")
WHISPER_BEAM_SIZE = int(os.getenv("WHISPER_BEAM_SIZE", "2"))
WHISPER_CPU_THREADS = int(os.getenv("WHISPER_CPU_THREADS", "4"))
STT_MAX_AUDIO_SECONDS = float(os.getenv("STT_MAX_AUDIO_SECONDS", "30"))
STT_MAX_AUDIO_BYTES = int(os.getenv("STT_MAX_AUDIO_BYTES", str(8 * 1024 * 1024)))
KOKORO_VOICE = os.getenv("KOKORO_VOICE", "af_heart")
KOKORO_DEVICE = os.getenv("KOKORO_DEVICE", "auto")
ACK_LIBRARY_PATH = os.getenv("ACK_LIBRARY_PATH", "")
NUDGE_FIRST_S = float(os.getenv("NUDGE_FIRST_S", "4"))
NUDGE_INTERVAL_S = float(os.getenv("NUDGE_INTERVAL_S", "8"))
NUDGE_MAX = int(os.getenv("NUDGE_MAX", "3"))
