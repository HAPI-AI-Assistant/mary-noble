"""P0.7: the kernel can spawn core under core.sb and reach the authenticated bus."""

import asyncio
import json
import shutil
import socket
import sys
from dataclasses import replace
from pathlib import Path

from websockets.asyncio.client import connect

from core.bus import PROTOCOL
from kernel.kernel import Kernel

from .helpers import make_paths, needs_sandbox, short_tmp

REPO = Path(__file__).resolve().parents[2]


@needs_sandbox
def test_kernel_spawned_core_bus():
    async def body():
        base = short_tmp()
        paths = replace(make_paths(base), repo=REPO)
        py = str(Path(sys.executable).absolute())
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        k = Kernel(paths, run_probes=False, spawn_core=True, bus_port=port, python_exe=py)
        try:
            await k.start()
            for _ in range(30):
                if k.core_supervisor and k.core_supervisor.status()["state"] == "up":
                    break
                await asyncio.sleep(0.1)
            assert k.core_supervisor is not None
            assert k.core_supervisor.status()["state"] == "up"
            token = (paths.face_data / "run" / "bus.token").read_text()
            for _ in range(30):
                try:
                    async with connect(f"ws://127.0.0.1:{port}/bus", subprotocols=[PROTOCOL, f"token.{token}"]) as ws:
                        assert json.loads(await ws.recv())["topic"] == "system.hello"
                        return
                except (ConnectionRefusedError, OSError):
                    await asyncio.sleep(0.1)
            raise AssertionError("supervised core bus did not accept connections")
        finally:
            await k.stop()
            shutil.rmtree(base, ignore_errors=True)

    asyncio.run(body())
