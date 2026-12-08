"""Core-side framed JSON-RPC client for the K-CORE socketpair.

Duplicated from kernel/rpc by design: core.sb must not read or import kernel/ (KER-001).
"""

from __future__ import annotations

import asyncio
import json
import logging
import socket
import struct
from typing import Any

MAX_FRAME = 8 << 20

log = logging.getLogger(__name__)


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
        raise ConnectionError("truncated frame header") from e
    (length,) = struct.unpack(">I", head)
    if length > MAX_FRAME:
        raise ConnectionError("frame too large")
    try:
        return await reader.readexactly(length)
    except asyncio.IncompleteReadError as e:
        raise ConnectionError("truncated frame body") from e


class KernelLink:
    """Small async JSON-RPC client; kernel owns the socket and ACL, core only consumes it."""

    def __init__(self, fd: int):
        self.fd = fd
        self.notification_handler = None
        self.reader: asyncio.StreamReader | None = None
        self.writer: asyncio.StreamWriter | None = None
        self._next_id = 0
        self._pending: dict[int, asyncio.Future[Any]] = {}
        self._reader_task: asyncio.Task[None] | None = None
        self._write_lock = asyncio.Lock()

    async def connect(self) -> None:
        sock = socket.socket(fileno=self.fd)
        sock.setblocking(False)
        self.reader, self.writer = await asyncio.open_connection(sock=sock)
        self._reader_task = asyncio.create_task(self._read_loop(), name="kernel-link-reader")

    async def close(self) -> None:
        if self._reader_task is not None:
            self._reader_task.cancel()
        if self.writer is not None:
            self.writer.close()

    async def call(self, method: str, params: dict[str, Any] | None = None, timeout: float = 10.0) -> Any:
        self._next_id += 1
        id_ = self._next_id
        fut: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._pending[id_] = fut
        await self._send({"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}})
        try:
            return await asyncio.wait_for(fut, timeout)
        finally:
            self._pending.pop(id_, None)

    async def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        await self._send({"jsonrpc": "2.0", "method": method, "params": params or {}})

    async def _send(self, obj: dict[str, Any]) -> None:
        if self.writer is None:
            raise ConnectionError("kernel link is not connected")
        async with self._write_lock:
            self.writer.write(encode_frame(obj))
            await self.writer.drain()

    async def _read_loop(self) -> None:
        assert self.reader is not None
        while True:
            frame = await read_frame(self.reader)
            if frame is None:
                break
            msg = json.loads(frame)
            id_ = msg.get("id")
            fut = self._pending.get(id_)
            if fut is not None and not fut.done():
                if "error" in msg:
                    err = msg["error"]
                    fut.set_exception(RuntimeError(f"{err.get('code')}: {err.get('message')}"))
                else:
                    fut.set_result(msg.get("result"))
                continue
            if "method" in msg and self.notification_handler is not None:
                try:
                    await self.notification_handler(msg["method"], msg.get("params") or {})
                except Exception:
                    log.exception("kernel notification relay failed: %s", msg.get("method"))
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(ConnectionError("kernel link closed"))
