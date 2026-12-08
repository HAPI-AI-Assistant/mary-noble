"""`python -m voice.ackgen --out FACE/voice/ack` — regenerate the ack library (VOI-014)."""

from __future__ import annotations

import argparse
import sys


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True, help="output dir, e.g. FACE/voice/ack")
    p.add_argument("--voice", default=None, help="Kokoro voice id (default: config.KOKORO_VOICE)")
    args = p.parse_args()
    from voice import acklib, config, tts

    voice = args.voice or config.KOKORO_VOICE
    if voice != config.KOKORO_VOICE:
        config.KOKORO_VOICE = voice
    m = acklib.generate(args.out, voice, tts.synthesize)
    print(f"ack library written to {args.out}: {len(m['phrases'])} phrases, voice={voice}")


if __name__ == "__main__":
    sys.exit(main())
