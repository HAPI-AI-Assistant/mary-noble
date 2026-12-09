"""P0.8 voice-loop bus-level tests (spec/04).

Honest scope note: VOI-T01's real target is end-to-end first sound at the speaker, which
needs the shell playback path (P0.10). What is measurable now — and asserted here — is the
bus-level emission latency: user.text command in → voice.ack event out. If this is ever
slow, no shell can rescue the budget; if it is fast, playback cost is additive and measured
in P0.10. Documented in status.md rather than faked.
"""

import asyncio
import json
import statistics
import time

from websockets.asyncio.client import connect

from core.app import Core
from core.bus import PROTOCOL
from core.schemas import new_id


def test_voice_ack_precedes_turn_and_carries_library_id(tmp_path):
    async def body():
        run_dir = tmp_path / "run"
        run_dir.mkdir()
        (run_dir / "bus.token").write_text("abc123")
        core = Core(face_data=tmp_path, bus_port=0, voice_enabled=False)
        await core.start()
        try:
            uri = f"ws://127.0.0.1:{core.bus.port}/bus"
            async with connect(uri, subprotocols=[PROTOCOL, "token.abc123"]) as ws:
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
                ack = next((m for m in msgs if m.get("topic") == "voice.ack"), None)
                assert ack is not None, "no voice.ack emitted"
                assert ack["data"]["phrase_id"].startswith("ack_")
                assert ack["data"]["mood"] == "neutral"
                # ordering: voice.ack must arrive before the turn content (VOI-013)
                topics = [m.get("topic") for m in msgs if m.get("kind") == "event"]
                assert topics.index("voice.ack") < topics.index("turn.say")
        finally:
            await core.stop()

    asyncio.run(body())


def test_ack_emission_latency_p95(tmp_path):
    """VOI-T01 bus-level half: 20 typed inputs, voice.ack emission p95 well under the 300 ms budget."""

    async def body():
        run_dir = tmp_path / "run"
        run_dir.mkdir()
        (run_dir / "bus.token").write_text("abc123")
        core = Core(face_data=tmp_path, bus_port=0, voice_enabled=False)
        await core.start()
        try:
            uri = f"ws://127.0.0.1:{core.bus.port}/bus"
            async with connect(uri, subprotocols=[PROTOCOL, "token.abc123"]) as ws:
                json.loads(await ws.recv())
                latencies = []
                for _ in range(20):
                    cmd = {
                        "v": 1,
                        "kind": "command",
                        "id": new_id("cmd"),
                        "name": "user.text",
                        "data": {"text": "latency probe"},
                    }
                    t0 = time.perf_counter()
                    await ws.send(json.dumps(cmd))
                    while True:
                        m = json.loads(await asyncio.wait_for(ws.recv(), 2))
                        if m.get("topic") == "voice.ack" and m.get("cause") == cmd["id"]:
                            latencies.append((time.perf_counter() - t0) * 1000)
                            break
                        if m.get("topic") == "turn.completed":
                            break
                    # drain the rest of the turn so the lock is free for the next probe
                    for _ in range(12):
                        m = json.loads(await asyncio.wait_for(ws.recv(), 2))
                        if m.get("topic") == "turn.completed":
                            break
                assert len(latencies) == 20, f"only {len(latencies)} acks observed"
                p95 = sorted(latencies)[int(len(latencies) * 0.95) - 1]
                median = statistics.median(latencies)
                assert p95 < 300, f"bus-level ack emission p95 {p95:.1f} ms (median {median:.1f})"
                print(f"\nVOI-T01 bus-level: median {median:.1f} ms, p95 {p95:.1f} ms over 20 runs")
        finally:
            await core.stop()

    asyncio.run(body())


def test_barge_in_invalidates_unsent_tts_chunks(tmp_path):
    """VOI-020/023 core half: after user.barge_in, no stale queued TTS chunks are emitted."""

    class FakeVoice:
        available = True
        degraded_reason = None

        def __init__(self):
            self.release = asyncio.Event()

        async def synthesize(self, _text):
            await self.release.wait()
            sentence = {"wav_b64": "UklGRg==", "words": ["x"], "wtimes": [0.0], "wdurations": [0.1]}
            return [sentence, sentence]

    async def body():
        run_dir = tmp_path / "run"
        run_dir.mkdir()
        (run_dir / "bus.token").write_text("abc123")
        core = Core(face_data=tmp_path, bus_port=0, voice_enabled=False)
        fake = FakeVoice()
        core.voice = fake
        await core.start()
        try:
            uri = f"ws://127.0.0.1:{core.bus.port}/bus"
            async with connect(uri, subprotocols=[PROTOCOL, "token.abc123"]) as ws:
                json.loads(await ws.recv())
                speak = asyncio.create_task(
                    core._speak(
                        "two sentences",
                        {"conv": core.conv_id, "turn": new_id("turn"), "trust": "own_memory", "sens": "personal"},
                    )
                )
                await asyncio.sleep(0)  # let _speak enter the blocked synthesize call
                cmd = {"v": 1, "kind": "command", "id": new_id("cmd"), "name": "user.barge_in", "data": {}}
                await ws.send(json.dumps(cmd))
                while True:
                    msg = json.loads(await asyncio.wait_for(ws.recv(), 2))
                    if msg.get("topic") == "user.barge_in":
                        break
                fake.release.set()
                await speak
                # live bus traffic after the barge-in must not contain stale audio for that generation
                try:
                    while True:
                        msg = json.loads(await asyncio.wait_for(ws.recv(), 0.15))
                        assert msg.get("topic") != "voice.tts.audio", "stale chunk emitted after barge-in"
                except TimeoutError:
                    pass
        finally:
            await core.stop()

    asyncio.run(body())
