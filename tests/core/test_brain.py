"""P0.9 brain tests: Talker/Doer split, handoff, nudge, cancel, callback.

Model calls are faked at the kernel-link boundary — the gateway itself is kernel-tested;
these tests pin the core-side role machinery (BRN-T01/02/04, VOI-T02/04/05).
"""

import asyncio
import json

from websockets.asyncio.client import connect

from core.app import Core
from core.bus import PROTOCOL
from core.roles import doer as doer_mod
from core.schemas import new_id


def talker_output(say: str, handoff: dict | None = None) -> str:
    return json.dumps(
        {
            "schema_version": 1,
            "role": "talker",
            "say": say,
            "mood": "neutral",
            "thought": "fake model thought",
            "actions": [],
            "uncertainty": [],
            "handoff": handoff,
        }
    )


class FakeLink:
    """Scripted kernel link: maps user-text substrings to canned model outputs."""

    def __init__(self, script: dict[str, str], default: str):
        self.script = script
        self.default = default
        self.calls: list[dict] = []

    async def connect(self):
        pass

    async def notify(self, *a, **k):
        pass

    async def close(self):
        pass

    async def call(self, method, params=None, timeout=10.0):
        if method != "model.complete":
            return {}
        self.calls.append(params)
        user = next((m["content"] for m in reversed(params["messages"]) if m["role"] == "user"), "")
        for key, out in self.script.items():
            if key in user:
                return {"content": out, "usage": {"prompt": 1, "completion": 1}, "route": "fast", "model": "fake"}
        return {"content": self.default, "usage": {}, "route": "fast", "model": "fake"}


async def run_turn(core, ws, text: str, collect: int = 30, timeout: float = 5.0):
    cmd = {"v": 1, "kind": "command", "id": new_id("cmd"), "name": "user.text", "data": {"text": text}}
    await ws.send(json.dumps(cmd))
    msgs = []
    try:
        for _ in range(collect):
            msgs.append(json.loads(await asyncio.wait_for(ws.recv(), timeout)))
    except TimeoutError:
        pass
    return msgs


def make_core(tmp_path, link):
    run_dir = tmp_path / "run"
    run_dir.mkdir(exist_ok=True)
    (run_dir / "bus.token").write_text("abc123")
    return Core(face_data=tmp_path, bus_port=0, voice_enabled=False, kernel_link=link)


async def connect_client(core):
    uri = f"ws://127.0.0.1:{core.bus.port}/bus"
    ws = await connect(uri, subprotocols=[PROTOCOL, "token.abc123"])
    json.loads(await ws.recv())
    return ws


def topics(msgs):
    return [m.get("topic") for m in msgs if m.get("kind") == "event"]


def test_brn_t01_chitchat_never_creates_doer_task(tmp_path):
    async def body():
        link = FakeLink({}, talker_output("I am well, thank you!"))
        core = make_core(tmp_path, link)
        await core.start()
        try:
            async with await connect_client(core) as ws:
                msgs = await run_turn(core, ws, "hi how are you")
                assert "task.created" not in topics(msgs)
                assert not core.doer.tasks, "chit-chat must not create a DoerTask (BRN-T01)"
                say = next(m for m in msgs if m.get("topic") == "turn.say")
                assert say["data"]["text"] == "I am well, thank you!"
        finally:
            await core.stop()

    asyncio.run(body())


def test_brn061_mood_alias_normalizes_before_schema_validation(tmp_path):
    async def body():
        output = json.loads(talker_output("mood test"))
        output["mood"] = "excited"
        link = FakeLink({}, json.dumps(output))
        core = make_core(tmp_path, link)
        await core.start()
        try:
            async with await connect_client(core) as ws:
                msgs = await run_turn(core, ws, "mood test")
                mood = next(m for m in msgs if m.get("topic") == "turn.mood")
                assert mood["data"]["mood"] == "happy"
                say = next(m for m in msgs if m.get("topic") == "turn.say")
                assert say["data"]["text"] == "mood test"
        finally:
            await core.stop()

    asyncio.run(body())


def test_brn_t02_action_request_handoff_within_one_turn(tmp_path):
    async def body():
        handoff = {"request": "book train Vienna Friday", "expected_duration": "medium"}
        link = FakeLink({}, talker_output("On it — checking trains.", handoff=handoff))
        core = make_core(tmp_path, link)
        await core.start()
        try:
            async with await connect_client(core) as ws:
                msgs = await run_turn(core, ws, "book train Vienna Friday")
                t = topics(msgs)
                assert "task.created" in t, "handoff must create a DoerTask (BRN-T02)"
                created = next(m for m in msgs if m.get("topic") == "task.created")
                assert created["data"]["request"] == "book train Vienna Friday"
                # task.created inside the same turn window (before turn.completed)
                assert t.index("task.created") < t.index("turn.completed")
                # talker actions empty: nothing in schema allows otherwise — validated in Talker
                for call in link.calls:
                    assert call["role"] == "talker"
        finally:
            await core.stop()

    asyncio.run(body())


def test_brn_t04_malformed_output_twice_fallback_line(tmp_path):
    async def body():
        link = FakeLink({}, "this is not json at all")
        core = make_core(tmp_path, link)
        await core.start()
        try:
            async with await connect_client(core) as ws:
                msgs = await run_turn(core, ws, "anything")
                say = next(m for m in msgs if m.get("topic") == "turn.say")
                assert "glitched" in say["data"]["text"]
                assert "turn.failed" not in topics(msgs)  # no crash — honest fallback (BRN-T04)
                completed = next(m for m in msgs if m.get("topic") == "turn.completed")
                assert completed["data"]["responder"] == "deterministic-fallback"
                assert completed["data"]["fallback"] is True
                assert completed["data"]["status"] == "degraded"
                assert len(link.calls) == 2  # exactly one corrective retry
        finally:
            await core.stop()

    asyncio.run(body())


def test_voi_t02_slow_task_exactly_one_nudge(tmp_path, monkeypatch):
    async def body():
        monkeypatch.setattr(doer_mod, "NUDGE_AFTER_S", 0.15)

        async def slow_worker(task):
            await asyncio.sleep(0.6)
            return "done eventually"

        handoff = {"request": "slow thing", "expected_duration": "long"}
        link = FakeLink({}, talker_output("working on it.", handoff=handoff))
        core = make_core(tmp_path, link)
        core._doer_worker = slow_worker
        await core.start()
        try:
            async with await connect_client(core) as ws:
                msgs = await run_turn(core, ws, "do the slow thing", timeout=2.0)
                nudges = [m for m in msgs if m.get("topic") == "task.progress" and m["data"].get("nudge")]
                assert len(nudges) == 1, f"exactly one nudge expected, got {len(nudges)} (VOI-T02)"
        finally:
            await core.stop()

    asyncio.run(body())


def test_voi_t04_cancel_mid_task_result_never_spoken(tmp_path):
    async def body():
        async def slow_worker(task):
            await asyncio.sleep(5.0)
            return "SECRET RESULT THAT MUST NOT BE SPOKEN"

        handoff = {"request": "long task", "expected_duration": "long"}
        link = FakeLink({}, talker_output("starting now.", handoff=handoff))
        core = make_core(tmp_path, link)
        core._doer_worker = slow_worker
        await core.start()
        try:
            async with await connect_client(core) as ws:
                cmd = {
                    "v": 1,
                    "kind": "command",
                    "id": new_id("cmd"),
                    "name": "user.text",
                    "data": {"text": "long task"},
                }
                await ws.send(json.dumps(cmd))
                # wait for task.created then cancel
                for _ in range(30):
                    m = json.loads(await asyncio.wait_for(ws.recv(), 3))
                    if m.get("topic") == "task.created":
                        break
                cancel = {"v": 1, "kind": "command", "id": new_id("cmd"), "name": "user.cancel", "data": {}}
                await ws.send(json.dumps(cancel))
                msgs = []
                try:
                    for _ in range(20):
                        msgs.append(json.loads(await asyncio.wait_for(ws.recv(), 1.5)))
                except TimeoutError:
                    pass
                assert any(m.get("topic") == "task.cancelled" for m in msgs), "cancel must be logged (VOI-T04)"
                spoken = [m["data"].get("text", "") for m in msgs if m.get("topic") in {"turn.say", "proactive.speak"}]
                assert not any("SECRET RESULT" in t for t in spoken), "cancelled result must never be spoken"
        finally:
            await core.stop()

    asyncio.run(body())


def test_voi_t05_callback_arrives_once(tmp_path):
    async def body():
        handoff = {"request": "quick task", "expected_duration": "short"}
        default = talker_output("on it.", handoff=handoff)
        link = FakeLink({"[task completed]": talker_output("Your quick task is done.")}, default)
        core = make_core(tmp_path, link)
        await core.start()
        try:
            async with await connect_client(core) as ws:
                msgs = await run_turn(core, ws, "quick task", timeout=2.0)
                callbacks = [m for m in msgs if m.get("topic") == "proactive.speak"]
                assert len(callbacks) == 1, f"callback must arrive exactly once, got {len(callbacks)} (VOI-T05)"
                assert callbacks[0]["data"]["kind"] == "callback"
                completed = [m for m in msgs if m.get("topic") == "task.completed"]
                assert len(completed) == 1
        finally:
            await core.stop()

    asyncio.run(body())


def test_handoff_preserves_original_user_text_not_model_paraphrase(tmp_path):
    async def body():
        handoff = {"request": "badly compressed model paraphrase", "expected_duration": "short"}
        link = FakeLink({}, talker_output("On it.", handoff=handoff))
        core = make_core(tmp_path, link)
        await core.start()
        try:
            async with await connect_client(core) as ws:
                msgs = await run_turn(core, ws, "echo exact user words")
                created = next(m for m in msgs if m.get("topic") == "task.created")
                assert created["data"]["request"] == "echo exact user words"
        finally:
            await core.stop()

    asyncio.run(body())


def test_explicit_echo_is_routed_even_when_talker_forgets_handoff(tmp_path):
    async def body():
        link = FakeLink({}, talker_output("I will just chat instead."))
        core = make_core(tmp_path, link)
        await core.start()
        try:
            async with await connect_client(core) as ws:
                msgs = await run_turn(core, ws, "echo explicit routing")
                created = next(m for m in msgs if m.get("topic") == "task.created")
                assert created["data"]["request"] == "echo explicit routing"
                uncertainty = [m for m in msgs if m.get("topic") == "turn.uncertainty"]
                assert any("routed deterministically" in m["data"]["what"] for m in uncertainty)
        finally:
            await core.stop()

    asyncio.run(body())
