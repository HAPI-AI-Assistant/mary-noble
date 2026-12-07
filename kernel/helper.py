"""Spawn and talk to face-helper (spec/05 §3.1, spec/00 §4 ARC-010).

The kernel creates two socketpairs and passes the child ends to the helper. It keeps the K-HELPER-ACT end and
only *holds* the K-HELPER-READ end, to hand to core at spawn; the kernel itself never reads screen context.
"""

from __future__ import annotations

import asyncio
import contextlib
import socket
from pathlib import Path
from typing import Any

from kernel.rpc import RpcClient


class HelperUnavailable(Exception):
    pass


class HelperLink:
    def __init__(self, binary: Path, ready_timeout_s: float = 10.0) -> None:
        self.binary = binary
        self.ready_timeout_s = ready_timeout_s
        self.proc: asyncio.subprocess.Process | None = None
        self.act: RpcClient | None = None
        self.read_end: socket.socket | None = None
        self.ready: dict[str, Any] = {}

    async def start(self, senses: dict[str, Any]) -> None:
        read_k, read_h = socket.socketpair()
        act_k, act_h = socket.socketpair()
        try:
            self.proc = await asyncio.create_subprocess_exec(
                str(self.binary),
                "--read-fd",
                str(read_h.fileno()),
                "--act-fd",
                str(act_h.fileno()),
                pass_fds=(read_h.fileno(), act_h.fileno()),
                env={},
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
        finally:
            read_h.close()
            act_h.close()
        self.read_end = read_k
        r, w = await asyncio.open_connection(sock=act_k)
        self.act = RpcClient(r, w)
        try:
            msg = await asyncio.wait_for(self.act.notifications.get(), self.ready_timeout_s)
        except TimeoutError as e:
            await self.stop()
            raise HelperUnavailable("face-helper did not send helper.ready") from e
        if msg.get("method") != "helper.ready":
            await self.stop()
            raise HelperUnavailable(f"unexpected first message {msg.get('method')!r}")
        self.ready = msg.get("params") or {}
        await self.call(
            "helper.configure",
            {
                "denylist_apps": list(senses.get("denylist_apps", [])),
                "denylist_url_patterns": list(senses.get("denylist_url_patterns", [])),
            },
        )

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.returncode is None

    async def call(self, method: str, params: dict[str, Any] | None = None) -> Any:
        if self.act is None or not self.alive:
            raise HelperUnavailable("face-helper is not running")
        try:
            return await asyncio.wait_for(self.act.call(method, params or {}), 15)
        except (ConnectionError, TimeoutError) as e:
            raise HelperUnavailable(str(e) or "face-helper did not answer") from e

    def take_read_end(self) -> socket.socket:
        """The K-HELPER-READ end, given once to core (ARC-010)."""
        if self.read_end is None:
            raise HelperUnavailable("read channel already handed out")
        s, self.read_end = self.read_end, None
        return s

    async def stop(self) -> None:
        if self.act is not None:
            await self.act.close()
        if self.read_end is not None:
            self.read_end.close()
        if self.proc is not None and self.proc.returncode is None:
            self.proc.terminate()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.proc.wait(), 5)
            if self.proc.returncode is None:
                self.proc.kill()
                await self.proc.wait()
