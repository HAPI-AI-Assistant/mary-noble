"""Authenticated loopback event bus (spec/00 §6, ARC-021..031)."""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from websockets.asyncio.server import Server, ServerConnection, serve
from websockets.datastructures import Headers
from websockets.http11 import Response

from core.schemas import new_id, now_ts, validate

log = logging.getLogger(__name__)

PROTOCOL = "face.bus.v1"
TOKEN_PREFIX = "token."
RING_SIZE = 1000
RING_AGE_S = 300.0
OUTBOUND_CAP = 256
DATA_CAP = 256 * 1024
AUDIO_CAP = 64 * 1024
OVERFLOW_CLOSE = 4008

EVENT_TOPICS = frozenset(
    {
        # spec/00 §7.1 system
        "system.hello",
        "system.health",
        "system.redaction",
        "system.shutdown",
        # spec/00 §7.2 conversation and voice (S→C side; user.barge_in is both directions)
        "user.barge_in",
        "user.wake",
        "voice.stt.transcript",
        "voice.ack",
        "voice.tts.audio",
        "voice.tts.done",
        "voice.mic",
        "turn.started",
        "turn.say",
        "turn.mood",
        "turn.thought",
        "turn.uncertainty",
        "turn.completed",
        "turn.failed",
        "status.state",
        # spec/00 §7.3 tasks and actions
        "task.created",
        "task.progress",
        "task.completed",
        "task.failed",
        "task.cancelled",
        "action.proposed",
        "action.result",
        "action.undone",
        # spec/00 §7.4 approvals and policy
        "approval.requested",
        "approval.decided",
        "approval.expired",
        "policy.draft",
        "policy.changed",
        # spec/00 §7.5 senses, memory, proactivity
        "sense.indicator",
        "sense.context",
        "memory.written",
        "memory.deleted",
        "suggestion.created",
        "suggestion.accepted",
        "suggestion.dismissed",
        "proactive.speak",
        # spec/00 §7.6 workshop and self-edit
        "workshop.proposal.created",
        "workshop.proposal.stage",
        "workshop.proposal.review",
        "workshop.proposal.decided",
        "selfedit.merged",
        "selfedit.rolledback",
        "selfedit.digest",
        # spec/00 §7.7 UI control
        "ui.hud.command",
        "ui.hud.outcome",
        "ui.panel.command",
        "ui.panel.outcome",
        "ui.panel.note",
    }
)

COMMAND_NAMES = frozenset(
    {
        # spec/00 §7 C→S directions: sync (ARC-025) plus the client-side commands.
        "sync",
        "user.text",
        "user.audio",
        "user.barge_in",
        "user.cancel",
        "ui.hud.outcome",
        "ui.panel.outcome",
        "suggestion.accepted",
        "suggestion.dismissed",
    }
)

# Metadata is required on events that can carry human/model content; infrastructural events are exempt.
LABELED_TOPICS = frozenset(t for t in EVENT_TOPICS if not t.startswith(("system.", "status.", "approval.")))


class BusError(Exception):
    def __init__(self, code: str, message: str, *, retryable: bool = False, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code, self.message, self.retryable, self.details = code, message, retryable, details or {}


@dataclass(eq=False)
class Client:
    ws: ServerConnection
    profile: str = "shell"
    queue: asyncio.Queue[dict[str, Any]] = field(default_factory=lambda: asyncio.Queue(maxsize=OUTBOUND_CAP))
    writer: asyncio.Task[None] | None = None
    queued_seqs: set[int] = field(default_factory=set)


CommandHandler = Callable[[dict[str, Any]], Awaitable[None]]


class BusServer:
    """Single-process bus. Transport auth is required unless `dev_open=True`; the flag is constructor-only."""

    def __init__(
        self,
        *,
        token: str,
        host: str = "127.0.0.1",
        port: int = 8000,
        allowed_origins: set[str] | None = None,
        dev_open: bool = False,
        hello: dict[str, Any] | None = None,
        command_handler: CommandHandler | None = None,
        binary_handler: CommandHandler | None = None,
        static_root: Path | None = None,
    ):
        if dev_open and host not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("dev-open bus is loopback-only")
        self.token, self.host, self.requested_port, self.dev_open = token, host, port, dev_open
        self.allowed_origins = allowed_origins or {f"http://{host}:{port}"}
        self.hello = hello or {}
        self.command_handler = command_handler or self._no_command_handler
        self.binary_handler = binary_handler
        self.static_root = static_root.resolve() if static_root is not None else None
        self._server: Server | None = None
        self._clients: set[Client] = set()
        self._ring: deque[tuple[float, dict[str, Any]]] = deque(maxlen=RING_SIZE)
        self._seq = 0
        self._redactions = 0

    @property
    def port(self) -> int:
        if self._server is None or not self._server.sockets:
            return self.requested_port
        return int(self._server.sockets[0].getsockname()[1])

    async def start(self) -> None:
        self._server = await serve(
            self._connection,
            self.host,
            self.requested_port,
            subprotocols=[PROTOCOL],
            process_request=self._authorize,
            max_size=DATA_CAP + 4096,
        )

    async def close(self) -> None:
        for client in list(self._clients):
            await self._close_client(client, 1001, "bus stopping")
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()

    def _authorize(self, conn: ServerConnection, request) -> object | None:
        if urlsplit(request.path).path != "/bus":
            return self._static_response(request)
        origin = request.headers.get("Origin")
        own_origin = f"http://{self.host}:{self.port}"
        if origin is not None and origin not in self.allowed_origins and origin != own_origin:
            return conn.respond(403, "foreign origin\n")
        offered = [p.strip() for p in (request.headers.get("Sec-WebSocket-Protocol") or "").split(",")]
        if PROTOCOL not in offered:
            return conn.respond(403, "missing bus subprotocol\n")
        if not self.dev_open:
            tokens = [p[len(TOKEN_PREFIX) :] for p in offered if p.startswith(TOKEN_PREFIX)]
            if not any(hmac.compare_digest(t, self.token) for t in tokens):
                return conn.respond(403, "bad bus token\n")
        return None

    def _static_response(self, request) -> Response:
        """Local shell static assets on the bus origin (ARC-022, spec/00 §6.3).

        This is deliberately tiny: no directory listing, no hidden files, no symlink escape,
        fixed content types, no-cache and a local-only CSP. The bus remains the only dynamic
        surface; these bytes are exactly the reviewed files under shell/renderer.
        """
        if self.static_root is None:
            return Response(404, "Not Found", Headers(), b"not found\n")
        target = urlsplit(request.path).path
        if target == "/healthz":
            body = b'{"ok":true}\n'
            headers = Headers()
            headers["Content-Type"] = "application/json"
            headers["Cache-Control"] = "no-cache"
            headers["Content-Length"] = str(len(body))
            return Response(200, "OK", headers, body)
        if target in {"", "/"}:
            target = "/index.html"
        rel = unquote(target.lstrip("/"))
        candidate = (self.static_root / rel).resolve()
        try:
            candidate.relative_to(self.static_root)
        except ValueError:
            return Response(403, "Forbidden", Headers(), b"forbidden\n")
        types = {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "text/javascript; charset=utf-8",
            ".mjs": "text/javascript; charset=utf-8",
            ".json": "application/json",
            ".png": "image/png",
            ".wav": "audio/wav",
            ".glb": "model/gltf-binary",
        }
        if candidate.name.startswith(".") or not candidate.is_file() or candidate.suffix not in types:
            return Response(404, "Not Found", Headers(), b"not found\n")
        body = candidate.read_bytes()
        headers = Headers()
        headers["Content-Type"] = types[candidate.suffix]
        headers["Cache-Control"] = "no-cache"
        headers["Content-Length"] = str(len(body))
        headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; style-src 'self'; "
            "script-src 'self' 'wasm-unsafe-eval' 'sha256-irxSIB093WnVJkYP0VE3H08pL6ZJ/dcTamOSR6d7mIQ='; "
            "connect-src 'self' blob: ws://127.0.0.1:* ws://localhost:*; worker-src 'self' blob:; "
            "object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
        )
        headers["X-Content-Type-Options"] = "nosniff"
        if getattr(request, "method", "GET") == "HEAD":
            body = b""
        return Response(200, "OK", headers, body)

    async def _connection(self, ws: ServerConnection) -> None:
        client = Client(ws)
        client.writer = asyncio.create_task(self._writer(client), name="bus-client-writer")
        self._clients.add(client)
        try:
            await self._enqueue(client, self._event("system.hello", self.hello, ring=False))
            async for raw in ws:
                await self._message(client, raw)
        finally:
            self._clients.discard(client)
            if client.writer is not None:
                client.writer.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await client.writer

    async def _writer(self, client: Client) -> None:
        while True:
            msg = await client.queue.get()
            await client.ws.send(json.dumps(msg, separators=(",", ":"), ensure_ascii=False))

    async def _enqueue(self, client: Client, msg: dict[str, Any]) -> bool:
        try:
            client.queue.put_nowait(msg)
        except asyncio.QueueFull:
            if msg.get("topic") == "voice.tts.audio":
                return False
            await self._close_client(client, OVERFLOW_CLOSE, "resync")
            return False
        seq = msg.get("seq")
        if isinstance(seq, int):
            client.queued_seqs.add(seq)
        return True

    async def _close_client(self, client: Client, code: int, reason: str) -> None:
        with contextlib.suppress(Exception):
            await client.ws.close(code=code, reason=reason)

    def _event(
        self,
        topic: str,
        data: dict[str, Any],
        *,
        ring: bool = True,
        conv: str | None = None,
        turn: str | None = None,
        cause: str | None = None,
        trust: str | None = None,
        sens: str | None = None,
    ) -> dict[str, Any]:
        if topic not in EVENT_TOPICS:
            raise ValueError(f"topic outside catalogue: {topic}")
        payload_size = len(json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode())
        cap = AUDIO_CAP if topic == "voice.tts.audio" else DATA_CAP
        if payload_size > cap:
            raise ValueError(f"event data exceeds {cap} bytes")
        if topic in LABELED_TOPICS and (trust is None or sens is None):
            raise ValueError(f"{topic} requires trust and sensitivity labels")
        self._seq += 1
        msg: dict[str, Any] = {
            "v": 1,
            "kind": "event",
            "id": new_id("evt"),
            "seq": self._seq,
            "ts": now_ts(),
            "topic": topic,
            "data": data,
        }
        if conv is not None:
            msg["conv"] = conv
        if turn is not None:
            msg["turn"] = turn
        if cause is not None:
            msg["cause"] = cause
        if trust is not None:
            msg["trust"] = trust
        if sens is not None:
            msg["sens"] = sens
        validate("event_envelope", msg)
        if ring:
            self._ring.append((time.time(), msg))
        return msg

    async def emit(self, topic: str, data: dict[str, Any], **meta: Any) -> dict[str, Any] | None:
        """Validate, ring-buffer and fan out one event; secret-labelled input is dropped and counted."""
        if meta.get("sens") == "secret":
            self._redactions += 1
            if topic != "system.redaction":
                return await self.emit("system.redaction", {"count": self._redactions, "source": topic})
            return None
        msg = self._event(topic, data, **meta)
        for client in list(self._clients):
            if client.profile == "telegram-relay" and msg.get("sens") == "personal":
                continue
            await self._enqueue(client, msg)
        return msg

    async def _message(self, client: Client, raw: str | bytes) -> None:
        if isinstance(raw, bytes):
            if self.binary_handler is None:
                await self._close_client(client, 1003, "binary audio not accepted")
                return
            try:
                await self.binary_handler(raw)
            except Exception as e:
                log.exception("binary audio handling failed")
                with contextlib.suppress(Exception):
                    await self.emit("system.redaction", {"count": 0, "source": f"user.audio error: {type(e).__name__}"})
            return
        try:
            msg = json.loads(raw)
            validate("event_envelope", msg)
        except Exception as e:
            await self._close_client(client, 1002, f"invalid frame: {str(e)[:80]}")
            return
        if msg.get("kind") != "command":
            await self._close_client(client, 1002, "only commands are accepted client-to-server")
            return
        cmd = msg["name"]
        try:
            if cmd not in COMMAND_NAMES:
                raise BusError("core.unknown_command", f"unknown command {cmd!r}")
            if cmd == "sync":
                await self._sync(client, msg)
            else:
                await self.command_handler(msg)
            await self._send(client, {"v": 1, "kind": "ack", "cmd": msg["id"]})
        except BusError as e:
            await self._send(
                client,
                {
                    "v": 1,
                    "kind": "error",
                    "cmd": msg["id"],
                    "error": {"code": e.code, "message": e.message, "retryable": e.retryable, "details": e.details},
                },
            )
        except Exception as e:
            log.exception("bus command failed")
            await self._send(
                client,
                {
                    "v": 1,
                    "kind": "error",
                    "cmd": msg["id"],
                    "error": {"code": "core.internal", "message": str(e)[:300], "retryable": True},
                },
            )

    async def _send(self, client: Client, msg: dict[str, Any]) -> None:
        validate("event_envelope", msg)
        await self._enqueue(client, msg)

    async def _sync(self, client: Client, cmd: dict[str, Any]) -> None:
        since = cmd.get("data", {}).get("since_seq", 0)
        if not isinstance(since, int) or since < 0:
            raise BusError("core.invalid_sync", "since_seq must be a non-negative integer")
        cutoff = time.time() - RING_AGE_S
        while self._ring and self._ring[0][0] < cutoff:
            self._ring.popleft()
        available = [msg for _, msg in self._ring if msg["seq"] > since]
        if since and self._ring and since < self._ring[0][1]["seq"] - 1 and available:
            raise BusError(
                "core.sync_expired",
                "ring buffer no longer reaches since_seq; timeline recovery is P1",
                retryable=False,
            )
        for msg in available:
            if msg["seq"] in client.queued_seqs:
                continue
            if client.profile == "telegram-relay" and msg.get("sens") == "personal":
                continue
            await self._enqueue(client, msg)

    @staticmethod
    async def _no_command_handler(_cmd: dict[str, Any]) -> None:
        return None
