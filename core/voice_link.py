"""Core-side link to the face-voice child process (spec/04 §4, spec/00 §3 table).

Design notes:
- core spawns `python -m voice` with a socketpair (same spawn-and-pass pattern as K-CORE).
- When core runs under core.sb, the voice child inherits the same sandbox — process trees
  are confined together. Model weights therefore live under FACE_DATA/voice/models (HF_HOME),
  which core.sb can read/write; ~/.cache/huggingface is NOT reachable from the sandbox.
- P0.8 keeps restart logic minimal: if voice dies, core runs text-only and reports degraded
  (spec/04 §6). Full supervision hardening is kernel-side work.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import socket
import struct
import sys
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

MAX_FRAME = 16 << 20


def encode_frame(obj: Any) -> bytes:
    body = json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode()
    if len(body) > MAX_FRAME:
        raise ValueError("outgoing frame too large")
    return struct.pack(">I", len(body)) + body


async def read_frame(reader: asyncio.StreamReader) -> bytes | None:
    try:
        head = await reader.readexactly(4)
    except asyncio.IncompleteReadError as e:
        if not e.partial:
            return None
        raise ConnectionError("truncated voice frame header") from e
    (length,) = struct.unpack(">I", head)
    if length > MAX_FRAME:
        raise ConnectionError("voice frame too large")
    try:
        return await reader.readexactly(length)
    except asyncio.IncompleteReadError as e:
        raise ConnectionError("truncated voice frame body") from e


class VoiceError(RuntimeError):
    pass


class VoiceLink:
    def __init__(self, *, face_data: Path, python_exe: str | None = None, repo: Path | None = None):
        self.face_data = face_data
        self.python_exe = python_exe or sys.executable
        self.repo = repo or Path(__file__).resolve().parents[1]
        self.proc: asyncio.subprocess.Process | None = None
        self.reader: asyncio.StreamReader | None = None
        self.writer: asyncio.StreamWriter | None = None
        self._next_id = 0
        self._pending: dict[int, asyncio.Future[Any]] = {}
        self._reader_task: asyncio.Task[None] | None = None
        self._write_lock = asyncio.Lock()
        self.degraded_reason: str | None = None

    @property
    def available(self) -> bool:
        return self.writer is not None and self.proc is not None and self.proc.returncode is None

    async def start(self) -> None:
        ours, theirs = socket.socketpair()
        fd = theirs.fileno()
        hf_home = self.face_data / "voice" / "models" / "hf"
        hf_home.mkdir(parents=True, exist_ok=True)
        env = {
            "PATH": "/usr/bin:/bin",
            "HOME": str(self.face_data),
            "TMPDIR": str(self.face_data / "tmp") + "/",
            "FACE_VOICE_FD": str(fd),
            "HF_HOME": str(hf_home),
        }
        (self.face_data / "tmp").mkdir(parents=True, exist_ok=True)
        try:
            self.proc = await asyncio.create_subprocess_exec(
                self.python_exe,
                "-m",
                "voice",
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(self.repo),
                env=env,
                pass_fds=(fd,),
            )
        except OSError as e:
            theirs.close()
            ours.close()
            self.degraded_reason = f"voice spawn failed: {e}"
            raise VoiceError(self.degraded_reason) from e
        finally:
            theirs.close()
        ours.setblocking(False)
        self.reader, self.writer = await asyncio.open_connection(sock=ours)
        self._reader_task = asyncio.create_task(self._read_loop(), name="voice-link-reader")

    async def stop(self) -> None:
        if self._reader_task is not None:
            self._reader_task.cancel()
        if self.proc is not None and self.proc.returncode is None:
            self.proc.terminate()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.proc.wait(), 2.0)
        if self.writer is not None:
            self.writer.close()

    async def call(self, method: str, params: dict[str, Any], timeout: float = 30.0) -> dict[str, Any]:
        if not self.available:
            raise VoiceError(self.degraded_reason or "voice process not running")
        self._next_id += 1
        id_ = self._next_id
        fut: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._pending[id_] = fut
        async with self._write_lock:
            assert self.writer is not None
            self.writer.write(encode_frame({"id": id_, "method": method, "params": params}))
            await self.writer.drain()
        try:
            return await asyncio.wait_for(fut, timeout)
        finally:
            self._pending.pop(id_, None)

    async def synthesize(self, text: str) -> list[dict[str, Any]]:
        resp = await self.call("synthesize", {"text": text})
        return resp["sentences"]

    async def transcribe(self, audio: bytes) -> str:
        resp = await self.call("transcribe", {"audio_b64": base64.b64encode(audio).decode()}, timeout=30.0)
        return resp["text"]

    async def _read_loop(self) -> None:
        assert self.reader is not None
        while True:
            frame = await read_frame(self.reader)
            if frame is None:
                break
            msg = json.loads(frame)
            fut = self._pending.get(msg.get("id"))
            if fut is None or fut.done():
                continue
            if msg.get("ok"):
                fut.set_result(msg["result"])
            else:
                err = msg.get("error", {})
                fut.set_exception(VoiceError(f"{err.get('code')}: {err.get('message')}"))
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(VoiceError("voice link closed"))
