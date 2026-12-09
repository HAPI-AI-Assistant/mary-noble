"""P0.7 bus contract tests (ARC-T05/ARC-T06): auth, hello, typed commands, replay, origin, overflow behavior."""

import asyncio
import json

import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from core.app import Core
from core.bus import PROTOCOL, BusServer
from core.schemas import new_id


def hello_payload():
    return {
        "schema_version": 1,
        "protocol": 1,
        "persona": {"name": "Mary Noble"},
        "route": {"brain": "local", "local_model": "none", "cloud_model": None},
        "senses": {},
        "voice": {"mic": "off", "wake_word": "hey mary", "stt_max_audio_seconds": 30.0},
        "budgets": {},
        "policy_version": "pol_00000000000000000000000000",
        "safe_mode": False,
    }


def run(coro):
    return asyncio.run(coro)


async def server_and_uri(**kwargs):
    bus = BusServer(token="abc123", port=0, hello=hello_payload(), **kwargs)
    await bus.start()
    return bus, f"ws://127.0.0.1:{bus.port}/bus"


def test_token_and_subprotocol_auth():
    async def body():
        bus, uri = await server_and_uri()
        try:
            with pytest.raises(InvalidStatus, match="403"):
                async with connect(uri, subprotocols=[PROTOCOL, "token.bad"]):
                    pass
            with pytest.raises(InvalidStatus, match="403"):
                async with connect(uri, subprotocols=["token.abc123"]):
                    pass
            with pytest.raises(InvalidStatus, match="403"):
                async with connect(uri, subprotocols=[PROTOCOL]):  # bus protocol but no token at all
                    pass
            async with connect(uri, subprotocols=[PROTOCOL, "token.abc123"]) as ws:
                assert ws.subprotocol == PROTOCOL
                msg = json.loads(await ws.recv())
                assert msg["topic"] == "system.hello"
        finally:
            await bus.close()

    run(body())


def test_foreign_origin_rejected():
    async def body():
        bus, uri = await server_and_uri()
        try:
            with pytest.raises(InvalidStatus, match="403"):
                async with connect(
                    uri,
                    subprotocols=[PROTOCOL, "token.abc123"],
                    additional_headers={"Origin": "https://evil.example"},
                ):
                    pass
        finally:
            await bus.close()

    run(body())


def test_sync_replays_ring_without_duplicate_live_events():
    async def body():
        bus, uri = await server_and_uri()
        try:
            first = await bus.emit("turn.say", {"text": "first"}, trust="own_memory", sens="personal")
            assert first is not None
            async with connect(uri, subprotocols=[PROTOCOL, "token.abc123"]) as ws:
                hello = json.loads(await ws.recv())
                assert hello["topic"] == "system.hello"
                cmd = {
                    "v": 1,
                    "kind": "command",
                    "id": new_id("cmd"),
                    "name": "sync",
                    "data": {"since_seq": 0},
                }
                await ws.send(json.dumps(cmd))
                seen = []
                for _ in range(2):
                    seen.append(json.loads(await ws.recv()))
                replayed = [m for m in seen if m.get("kind") == "event" and m.get("topic") == "turn.say"]
                assert [m["seq"] for m in replayed] == [first["seq"]]
                assert any(m.get("kind") == "ack" and m.get("cmd") == cmd["id"] for m in seen)
        finally:
            await bus.close()

    run(body())


def test_unknown_command_returns_typed_error():
    async def body():
        bus, uri = await server_and_uri()
        try:
            async with connect(uri, subprotocols=[PROTOCOL, "token.abc123"]) as ws:
                json.loads(await ws.recv())
                cmd = {
                    "v": 1,
                    "kind": "command",
                    "id": new_id("cmd"),
                    "name": "shell.exec",
                    "data": {},
                }
                await ws.send(json.dumps(cmd))
                err = json.loads(await ws.recv())
                assert err["kind"] == "error"
                assert err["error"]["code"] == "core.unknown_command"
        finally:
            await bus.close()

    run(body())


def test_core_trivial_talker_path(tmp_path):
    async def body():
        run_dir = tmp_path / "run"
        run_dir.mkdir()
        token = "abc123"
        (run_dir / "bus.token").write_text(token)
        core = Core(face_data=tmp_path, bus_port=0, voice_enabled=False)
        await core.start()
        try:
            uri = f"ws://127.0.0.1:{core.bus.port}/bus"
            async with connect(uri, subprotocols=[PROTOCOL, f"token.{token}"]) as ws:
                json.loads(await ws.recv())
                cmd = {
                    "v": 1,
                    "kind": "command",
                    "id": new_id("cmd"),
                    "name": "user.text",
                    "data": {"text": "hello"},
                }
                await ws.send(json.dumps(cmd))
                msgs = []
                for _ in range(12):
                    msgs.append(json.loads(await asyncio.wait_for(ws.recv(), 2)))
                    if any(m.get("topic") == "turn.completed" for m in msgs):
                        break
                assert any(m.get("kind") == "ack" and m.get("cmd") == cmd["id"] for m in msgs)
                say = [m for m in msgs if m.get("topic") == "turn.say"]
                assert say and say[0]["data"]["text"] == "Hello, Adam."
                assert say[0]["trust"] == "own_memory"
                assert say[0]["sens"] == "personal"
                assert any(m.get("topic") == "turn.uncertainty" for m in msgs)
        finally:
            await core.stop()

    run(body())
