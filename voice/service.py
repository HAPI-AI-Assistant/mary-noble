"""face-voice process protocol (spec/04 §4): framed JSON over the core socketpair.

Frames: 4-byte big-endian length + UTF-8 JSON — same wire format as kernel RPC but a
plain request/response shape (no JSON-RPC ceremony; this channel is internal, one peer).
Methods: synthesize(text) → sentences[wav_b64+word timings], transcribe(audio_b64) → text,
wake_detect(pcm_b64) → bool. Wake detection is an honest stub: the engine spike is Phase 5
(VOI-060); returning False means "never fires", which fails safe (nothing transcribed).
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import struct
from typing import Any

log = logging.getLogger(__name__)

MAX_FRAME = 16 << 20  # audio payloads: 8 MiB pcm + base64 overhead, bounded (VOI-040)


class FrameError(Exception):
    pass


def encode_frame(obj: Any) -> bytes:
    body = json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode()
    if len(body) > MAX_FRAME:
        raise FrameError("frame too large")
    return struct.pack(">I", len(body)) + body


async def read_frame(reader: asyncio.StreamReader) -> bytes | None:
    try:
        head = await reader.readexactly(4)
    except asyncio.IncompleteReadError as e:
        if not e.partial:
            return None
        raise FrameError("truncated frame header") from e
    (length,) = struct.unpack(">I", head)
    if length > MAX_FRAME:
        raise FrameError(f"frame of {length} bytes exceeds {MAX_FRAME}")
    try:
        return await reader.readexactly(length)
    except asyncio.IncompleteReadError as e:
        raise FrameError("truncated frame body") from e


def synthesize_payload(text: str) -> dict[str, Any]:
    from voice import tts

    sentences = []
    for speech in tts.synthesize(text):
        sentences.append(
            {
                "wav_b64": base64.b64encode(speech.wav).decode(),
                "words": speech.words,
                "wtimes": speech.wtimes,
                "wdurations": speech.wdurations,
            }
        )
    return {"sentences": sentences}


def transcribe_payload(audio_b64: str) -> dict[str, Any]:
    from voice import stt

    audio = base64.b64decode(audio_b64)
    return {"text": stt.transcribe(audio)}


def wake_detect_payload(_pcm_b64: str) -> dict[str, Any]:
    # VOI-060: engine choice is a Phase-5 spike (openWakeWord vs Apple Speech). False = fail-safe.
    return {"fired": False, "engine": "stub", "note": "wake word engine not built (Phase 5)"}


HANDLERS = {
    "synthesize": lambda p: synthesize_payload(p["text"]),
    "transcribe": lambda p: transcribe_payload(p["audio_b64"]),
    "wake_detect": lambda p: wake_detect_payload(p["pcm_b64"]),
}


async def handle(request: dict[str, Any]) -> dict[str, Any]:
    id_ = request.get("id")
    method = request.get("method")
    handler = HANDLERS.get(method or "")
    if handler is None:
        return {
            "id": id_,
            "ok": False,
            "error": {"code": "voice.unknown_method", "message": f"unknown method {method!r}"},
        }
    try:
        result = await asyncio.to_thread(handler, request.get("params") or {})
        return {"id": id_, "ok": True, "result": result}
    except Exception as e:
        return {"id": id_, "ok": False, "error": {"code": type(e).__name__, "message": str(e)[:300]}}


async def serve_connection(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while True:
            frame = await read_frame(reader)
            if frame is None:
                return
            try:
                request = json.loads(frame)
            except ValueError:
                writer.write(
                    encode_frame(
                        {"id": None, "ok": False, "error": {"code": "voice.bad_frame", "message": "invalid JSON"}}
                    )
                )
                await writer.drain()
                continue
            response = await handle(request)
            writer.write(encode_frame(response))
            await writer.drain()
    except (ConnectionError, FrameError, asyncio.CancelledError):
        pass
    finally:
        writer.close()


async def run_service(fd: int) -> None:
    """Serve on an inherited socketpair fd (spawn-and-pass from core, same pattern as K-CORE)."""
    import socket

    sock = socket.socket(fileno=fd)
    sock.setblocking(False)
    reader, writer = await asyncio.open_connection(sock=sock)
    log.info("face-voice serving on inherited fd")
    await serve_connection(reader, writer)


def main() -> None:
    import os

    logging.basicConfig(level=logging.INFO, format="face-voice %(levelname)s %(message)s")
    fd = os.environ.get("FACE_VOICE_FD")
    if fd is None:
        raise SystemExit("FACE_VOICE_FD not set — face-voice is spawned by core, not run standalone")
    asyncio.run(run_service(int(fd)))


if __name__ == "__main__":
    main()
