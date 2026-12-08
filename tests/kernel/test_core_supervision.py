"""P0.7: the kernel can spawn core under core.sb and reach the authenticated bus."""

import asyncio
import contextlib
import json
import os

os.environ["FACE_BRAIN_OFF"] = "1"  # hermetic: restart mechanics, not brain latency
import shutil
import signal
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


@needs_sandbox
def test_core_kill_restart_sync_no_duplicates():
    """ARC-T06: kill core mid-conversation; kernel restarts it; shell reconnects + syncs; no duplicates."""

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
            assert k.core_supervisor is not None
            token = (paths.face_data / "run" / "bus.token").read_text()
            uri = f"ws://127.0.0.1:{port}/bus"
            subs = [PROTOCOL, f"token.{token}"]

            async def connect_ready():
                for _ in range(50):
                    try:
                        return await connect(uri, subprotocols=subs)
                    except (ConnectionRefusedError, OSError):
                        await asyncio.sleep(0.1)
                raise AssertionError("core bus did not accept connections")

            # turn 1 on the first core process
            ws1 = await connect_ready()
            json.loads(await ws1.recv())  # hello
            from core.schemas import new_id

            cmd = {"v": 1, "kind": "command", "id": new_id("cmd"), "name": "user.text", "data": {"text": "hello"}}
            await ws1.send(json.dumps(cmd))
            first_say = None
            for _ in range(12):
                m = json.loads(await asyncio.wait_for(ws1.recv(), 3))
                if m.get("topic") == "turn.say":
                    first_say = m
                if m.get("topic") == "turn.completed":
                    break
            assert first_say is not None
            pid1 = k.core_supervisor.proc.pid

            # kill core mid-conversation; supervisor must restart it
            os.kill(pid1, signal.SIGKILL)
            with contextlib.suppress(Exception):
                await ws1.close()
            for _ in range(100):
                proc = k.core_supervisor.proc
                if proc is not None and proc.pid != pid1 and proc.returncode is None:
                    break
                await asyncio.sleep(0.1)
            else:
                raise AssertionError("supervisor did not restart core")
            assert k.core_supervisor.restarts >= 1

            # shell reconnects and syncs; restart means an empty in-memory ring (timeline durability is P1),
            # so the honest P0.7 assertions are: reconnect works, sync is acked, nothing is delivered twice,
            # and the restarted core answers a new turn.
            ws2 = await connect_ready()
            hello2 = json.loads(await ws2.recv())
            assert hello2["topic"] == "system.hello"
            sync_cmd = {
                "v": 1,
                "kind": "command",
                "id": new_id("cmd"),
                "name": "sync",
                "data": {"since_seq": first_say["seq"] - 1},
            }
            await ws2.send(json.dumps(sync_cmd))
            cmd2 = {"v": 1, "kind": "command", "id": new_id("cmd"), "name": "user.text", "data": {"text": "hello"}}
            await ws2.send(json.dumps(cmd2))
            seen_ids: set[str] = set()
            saw_sync_ack = False
            saw_new_say = False
            for _ in range(16):
                m = json.loads(await asyncio.wait_for(ws2.recv(), 3))
                if m.get("kind") == "event":
                    assert m["id"] not in seen_ids, "duplicate event delivery on reconnected shell"
                    seen_ids.add(m["id"])
                if m.get("kind") == "ack" and m.get("cmd") == sync_cmd["id"]:
                    saw_sync_ack = True
                if m.get("topic") == "turn.say":
                    saw_new_say = True
                if m.get("topic") == "turn.completed":
                    break
            assert saw_sync_ack
            assert saw_new_say
            await ws2.close()
        finally:
            await k.stop()
            shutil.rmtree(base, ignore_errors=True)

    asyncio.run(body())
