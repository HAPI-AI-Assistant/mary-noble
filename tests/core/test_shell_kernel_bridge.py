"""P0.10 bridge tests: real Core + real kernel RPC/gateway/notification path.

Network egress is the only fake boundary in these tests (a byte-level Ollama response);
the bus, K-CORE JSON-RPC link, Talker validation, gateway policy/audit path, approval
manager and kernel broadcast machinery are real.
"""

import asyncio
import io
import json
import os

from websockets.asyncio.client import connect

from core.app import Core
from core.bus import PROTOCOL
from core.kernel_link import KernelLink
from core.schemas import new_id, validate
from tests.kernel.helpers import booted


def gateway_opener(payload_text: str):
    def opener(req, timeout=None, **kw):
        body = {
            "message": {"content": payload_text},
            "done": True,
            "prompt_eval_count": 10,
            "eval_count": 5,
        }
        return io.BytesIO((json.dumps(body) + "\n").encode())

    return opener


def turn_output(say: str) -> str:
    return json.dumps(
        {
            "schema_version": 1,
            "role": "talker",
            "say": say,
            "mood": "neutral",
            "thought": "real gateway test thought",
            "actions": [],
            "uncertainty": [],
        }
    )


async def make_attached_core(b, tmp_path):
    child = b.kernel.attach_core()
    link = KernelLink(os.dup(child.fileno()))
    child.close()
    face_data = tmp_path / "face-data"
    (face_data / "run").mkdir(parents=True)
    (face_data / "run" / "bus.token").write_text("abc123")
    core = Core(face_data=face_data, kernel_link=link, bus_port=0, voice_enabled=False)
    await core.start()
    return core


async def connect_bus(core):
    uri = f"ws://127.0.0.1:{core.bus.port}/bus"
    ws = await connect(uri, subprotocols=[PROTOCOL, "token.abc123"])
    hello = json.loads(await ws.recv())
    assert hello["topic"] == "system.hello"
    validate("hello", hello["data"])
    assert hello["data"]["route"]["brain"] == "local"
    assert hello["data"]["route"]["local_model"]
    assert hello["data"]["voice"]["mic"] in {"off", "ptt", "wake_armed"}
    return ws


async def next_topic(ws, topic: str, timeout: float = 5.0, limit: int = 30):
    for _ in range(limit):
        msg = json.loads(await asyncio.wait_for(ws.recv(), timeout))
        if msg.get("topic") == topic:
            return msg
    raise AssertionError(f"topic {topic} not seen")


def test_typed_chat_uses_real_kernel_gateway_path(tmp_path):
    async def body():
        async with booted() as b:
            b.kernel.gateway._urlopen = gateway_opener(turn_output("real gateway answer"))
            core = await make_attached_core(b, tmp_path)
            try:
                async with await connect_bus(core) as ws:
                    cmd = {
                        "v": 1,
                        "kind": "command",
                        "id": new_id("cmd"),
                        "name": "user.text",
                        "data": {"text": "hello"},
                    }
                    await ws.send(json.dumps(cmd))
                    say = await next_topic(ws, "turn.say")
                    assert say["data"]["text"] == "real gateway answer"
                    completed = await next_topic(ws, "turn.completed")
                    assert completed["data"]["responder"] == "talker"
                rows = [r.record for r in b.kernel.audit.rows("model_call")]
                assert rows and rows[-1]["status"] == "ok"
                assert rows[-1]["route"] == "local"
                assert rows[-1]["role"] == "talker"
                assert "hello" not in json.dumps(rows[-1]), "gateway audit stores hashes, not prompt text"
            finally:
                await core.stop()

    asyncio.run(body())


def test_kernel_approval_notifications_relay_display_only_to_bus(tmp_path):
    async def body():
        async with booted() as b:
            core = await make_attached_core(b, tmp_path)
            try:
                async with await connect_bus(core) as ws:
                    call = await b.execute("notes.fixture_append", {"folder": "Inbox", "text": "synthetic note"})
                    assert call["status"] == "pending_approval"
                    mirror = await next_topic(ws, "approval.requested")
                    assert mirror["data"]["id"] == call["approval_id"]
                    assert mirror["data"]["summary_plain"]
                    assert mirror["data"]["facts"]
                    assert "nonce" not in mirror["data"]
                    assert "payload_hash" not in mirror["data"], "core/bus mirror is display-only (ARC-031)"

                    pending = await b.pending(call["approval_id"])
                    await b.ui.call("approval.respond", b.decision(pending, "reject"))
                    decided = await next_topic(ws, "approval.decided")
                    assert decided["data"]["approval_id"] == call["approval_id"]
                    assert decided["data"]["decision"] == "reject"
            finally:
                await core.stop()

    asyncio.run(body())


def test_kernel_sense_indicator_relays_to_bus(tmp_path):
    async def body():
        async with booted() as b:
            core = await make_attached_core(b, tmp_path)
            try:
                async with await connect_bus(core) as ws:
                    await b.ui.call("senses.pause", {})
                    paused = await next_topic(ws, "sense.indicator")
                    assert paused["data"]["senses"] == "paused"
                    await b.ui.call("senses.resume", {})
                    resumed = await next_topic(ws, "sense.indicator")
                    assert resumed["data"]["senses"] == "on"
            finally:
                await core.stop()

    asyncio.run(body())


def test_initial_mic_state_is_honestly_off_until_shell_capture_exists(tmp_path):
    async def body():
        async with booted() as b:
            core = await make_attached_core(b, tmp_path)
            try:
                async with await connect_bus(core) as ws:
                    cmd = {
                        "v": 1,
                        "kind": "command",
                        "id": new_id("cmd"),
                        "name": "sync",
                        "data": {"since_seq": 0},
                    }
                    await ws.send(json.dumps(cmd))
                    mic = await next_topic(ws, "voice.mic")
                    assert mic["data"]["state"] == "off"
                    assert "no mic capture" in mic["data"]["reason"]
            finally:
                await core.stop()

    asyncio.run(body())
