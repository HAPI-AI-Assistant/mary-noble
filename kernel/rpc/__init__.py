"""Framed JSON-RPC 2.0 (spec/00 §8): 4-byte big-endian length + UTF-8 JSON, per-channel method ACLs (ARC-031)."""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
import secrets
import struct
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from kernel import face_schemas as fs
from kernel.errors import KernelError

MAX_FRAME = 8 << 20  # [ASSUMPTION] 8 MiB; worker output is capped at 1 MiB well below this
K_CORE, KUI = "K-CORE", "KUI"

PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, KERNEL_ERROR = -32700, -32600, -32601, -32000


class FrameError(Exception):
    pass


async def read_frame(reader: asyncio.StreamReader) -> bytes | None:
    """Next frame payload, or None on clean EOF between frames."""
    try:
        header = await reader.readexactly(4)
    except asyncio.IncompleteReadError as e:
        if not e.partial:
            return None
        raise FrameError("truncated frame header") from e
    (length,) = struct.unpack(">I", header)
    if length > MAX_FRAME:
        raise FrameError(f"frame of {length} bytes exceeds {MAX_FRAME}")
    try:
        return await reader.readexactly(length)
    except asyncio.IncompleteReadError as e:
        raise FrameError("truncated frame body") from e


def encode_frame(obj: Any) -> bytes:
    body = json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(body) > MAX_FRAME:
        raise FrameError("outgoing frame too large")
    return struct.pack(">I", len(body)) + body


Handler = Callable[[Any, "Connection"], Awaitable[Any]]


@dataclass(frozen=True)
class Method:
    handler: Handler
    channels: frozenset[str]
    params_schema: str | None = None


@dataclass(eq=False)
class Connection:
    channel: str
    writer: asyncio.StreamWriter
    authenticated: bool = False
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def send(self, obj: Any) -> None:
        async with self.lock:
            self.writer.write(encode_frame(obj))
            await self.writer.drain()

    async def notify(self, method: str, params: Any) -> None:
        await self.send({"jsonrpc": "2.0", "method": method, "params": params})


def _error(id_: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": id_, "error": err}


class RpcServer:
    """Dispatches framed requests. KUI connections must authenticate with `session.hello{token}` first."""

    def __init__(
        self,
        methods: dict[str, Method],
        *,
        ui_token: Callable[[], str | None] = lambda: None,
        on_session: Callable[[Connection], Awaitable[None]] | None = None,
    ) -> None:
        self.methods = methods
        self.ui_token = ui_token
        self.on_session = on_session  # called once a session is usable (K-CORE attach, KUI hello)
        self._hooks: set[asyncio.Task[None]] = set()
        self.connections: set[Connection] = set()

    async def broadcast(self, channel: str, method: str, params: Any) -> None:
        """Server-initiated notification to every authenticated connection on `channel` (display-only mirrors)."""
        for conn in list(self.connections):
            if conn.channel == channel and conn.authenticated:
                with contextlib.suppress(Exception):
                    await conn.notify(method, params)

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, channel: str) -> None:
        conn = Connection(channel, writer, authenticated=channel != KUI)
        self.connections.add(conn)
        tasks: set[asyncio.Task[None]] = set()
        if conn.authenticated:
            self._session_started(conn)
        try:
            while True:
                try:
                    frame = await read_frame(reader)
                except FrameError as e:
                    await conn.send(_error(None, PARSE_ERROR, str(e)))
                    break
                if frame is None:
                    break
                t = asyncio.create_task(self._handle(frame, conn))
                tasks.add(t)
                t.add_done_callback(tasks.discard)
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            self.connections.discard(conn)
            for t in tasks:
                t.cancel()
            with contextlib.suppress(Exception):
                writer.close()

    def _session_started(self, conn: Connection) -> None:
        if self.on_session is None:
            return

        async def run() -> None:
            with contextlib.suppress(Exception):
                await self.on_session(conn)  # type: ignore[misc]

        t = asyncio.get_running_loop().create_task(run())
        self._hooks.add(t)
        t.add_done_callback(self._hooks.discard)

    async def _handle(self, frame: bytes, conn: Connection) -> None:
        response = await self.dispatch(frame, conn)
        if response is not None:
            with contextlib.suppress(ConnectionError):
                await conn.send(response)

    async def dispatch(self, frame: bytes, conn: Connection) -> dict[str, Any] | None:
        try:
            msg = json.loads(frame)
        except ValueError:
            return _error(None, PARSE_ERROR, "invalid JSON")
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
            return _error(msg.get("id") if isinstance(msg, dict) else None, INVALID_REQUEST, "invalid request")
        id_, name, params = msg.get("id"), msg["method"], msg.get("params", {})
        is_notification = "id" not in msg
        try:
            result = await self._call(name, params, conn)
        except KernelError as e:
            return None if is_notification else _error(id_, KERNEL_ERROR, e.message, e.to_object())
        except LookupError:
            return None if is_notification else _error(id_, METHOD_NOT_FOUND, f"method {name!r} not found")
        return None if is_notification else {"jsonrpc": "2.0", "id": id_, "result": result}

    async def _call(self, name: str, params: Any, conn: Connection) -> Any:
        method = self.methods.get(name)
        if method is None:
            raise LookupError(name)
        if conn.channel not in method.channels:
            raise KernelError("policy.denied", f"{name} is not callable on {conn.channel} (ARC-031)")
        if not conn.authenticated:
            token = self.ui_token()
            given = params.get("token") if isinstance(params, dict) else None
            if name != "session.hello" or not token or not isinstance(given, str):
                raise KernelError("policy.denied", "KUI session not authenticated")
            if not secrets.compare_digest(given, token):
                raise KernelError("policy.denied", "invalid KUI session token")
            conn.authenticated = True
            self._session_started(conn)
        if method.params_schema:
            try:
                fs.validate(method.params_schema, params)
            except fs.SchemaValidationError as e:
                raise KernelError("schema.invalid", str(e)[:500]) from e
        return await method.handler(params, conn)


class RpcClientError(Exception):
    def __init__(self, error: dict[str, Any]) -> None:
        super().__init__(error.get("message"))
        self.error = error
        self.code = (error.get("data") or {}).get("code")


class RpcClient:
    """Minimal client for the framed protocol (tests, CLI, core)."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader, self.writer = reader, writer
        self._ids = itertools.count(1)
        self._waiting: dict[int, asyncio.Future[Any]] = {}
        self.notifications: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._pump = asyncio.create_task(self._read_loop())

    async def _read_loop(self) -> None:
        try:
            while (frame := await read_frame(self.reader)) is not None:
                msg = json.loads(frame)
                fut = self._waiting.pop(msg.get("id"), None) if "id" in msg else None
                if fut is not None and not fut.done():
                    fut.set_result(msg)
                elif "method" in msg:
                    await self.notifications.put(msg)
        except (FrameError, ConnectionError, asyncio.CancelledError):
            pass
        finally:
            for fut in self._waiting.values():
                if not fut.done():
                    fut.set_exception(ConnectionError("rpc connection closed"))

    async def call(self, method: str, params: Any = None) -> Any:
        id_ = next(self._ids)
        fut: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._waiting[id_] = fut
        self.writer.write(encode_frame({"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}}))
        await self.writer.drain()
        msg = await fut
        if "error" in msg:
            raise RpcClientError(msg["error"])
        return msg["result"]

    async def close(self) -> None:
        self._pump.cancel()
        with contextlib.suppress(Exception):
            self.writer.close()
