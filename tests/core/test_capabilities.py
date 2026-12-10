"""P0.11 core integration: Doer plan -> kernel capability.execute -> shell HUD outcome."""

import asyncio
import json

from websockets.asyncio.client import connect

from core.app import Core
from core.bus import PROTOCOL
from core.schemas import new_id
from tests.core.test_brain import connect_client, talker_output, topics


class CapabilityFakeLink:
    def __init__(self, handoff_request: str):
        self.handoff_request = handoff_request
        self.executed: list[dict] = []
        self.calls: list[dict] = []

    async def connect(self):
        pass

    async def notify(self, *a, **k):
        pass

    async def close(self):
        pass

    async def call(self, method, params=None, timeout=10.0):
        params = params or {}
        if method == "capability.list":
            return {
                "capabilities": [
                    {
                        "id": "shell.echo",
                        "version": "1.0.0",
                        "risk": "T0",
                        "summary": "Echo diagnostic",
                        "probation": False,
                    },
                    {
                        "id": "shell.hud",
                        "version": "1.0.0",
                        "risk": "T1",
                        "summary": "Control HUD",
                        "probation": False,
                    },
                ]
            }
        if method == "capability.execute":
            self.executed.append(params)
            if params["capability"] == "shell.echo":
                return {
                    "schema_version": 1,
                    "status": "ok",
                    "action_id": "act_" + "1" * 26,
                    "output": {"echo": params["args"]["text"]},
                }
            if params["capability"] == "shell.hud":
                return {
                    "schema_version": 1,
                    "status": "ok",
                    "action_id": "act_" + "2" * 26,
                    "output": {
                        "command": {
                            "action": params["args"]["action"],
                            **({"mode": params["args"]["mode"]} if "mode" in params["args"] else {}),
                        }
                    },
                }
        if method == "model.complete":
            self.calls.append(params)
            if params["role"] == "talker":
                if "[task completed]" in params["messages"][-1]["content"]:
                    return {"content": talker_output("Task finished."), "usage": {}, "route": "fast", "model": "fake"}
                return {
                    "content": talker_output(
                        "On it.", handoff={"request": self.handoff_request, "expected_duration": "short"}
                    ),
                    "usage": {},
                    "route": "fast",
                    "model": "fake",
                }
            # Malformed/no-action doer output: the narrow deterministic fallback is under test here.
            return {"content": talker_output("No model plan."), "usage": {}, "route": "fast", "model": "fake"}
        return {}


def make_core(tmp_path, link):
    run_dir = tmp_path / "run"
    run_dir.mkdir(exist_ok=True)
    (run_dir / "bus.token").write_text("abc123")
    return Core(face_data=tmp_path, bus_port=0, voice_enabled=False, kernel_link=link)


async def send_user_text(ws, text):
    cmd = {"v": 1, "kind": "command", "id": new_id("cmd"), "name": "user.text", "data": {"text": text}}
    await ws.send(json.dumps(cmd))


def test_echo_executes_through_capability_path(tmp_path):
    async def body():
        link = CapabilityFakeLink("echo hello kernel")
        core = make_core(tmp_path, link)
        await core.start()
        try:
            async with await connect_client(core) as ws:
                await send_user_text(ws, "echo hello kernel")
                msgs = []
                for _ in range(60):
                    msg = json.loads(await asyncio.wait_for(ws.recv(), 4))
                    msgs.append(msg)
                    if msg.get("topic") == "task.completed":
                        break
                assert link.executed, "Doer must call capability.execute"
                req = link.executed[0]
                assert req["capability"] == "shell.echo"
                assert req["args"] == {"text": "hello kernel"}
                assert req["actor"] == {"role": "doer"}
                assert req["wait"] == "result"
                t = topics(msgs)
                assert "action.proposed" in t and "action.result" in t
                uncertainty = next(
                    m for m in msgs if m.get("topic") == "turn.uncertainty" and "deterministic" in m["data"]["what"]
                )
                assert "degraded deterministic" in uncertainty["data"]["what"]
                result = next(m for m in msgs if m.get("topic") == "action.result")
                assert result["data"]["status"] == "ok"
                assert "Echo: hello kernel" in result["data"]["summary"]
                completed = next(m for m in msgs if m.get("topic") == "task.completed")
                assert "Echo: hello kernel" in completed["data"]["result"]
        finally:
            await core.stop()

    asyncio.run(body())


def test_hud_command_is_emitted_and_outcome_correlates(tmp_path):
    async def body():
        link = CapabilityFakeLink("hide the hud")
        core = make_core(tmp_path, link)
        await core.start()
        try:
            uri = f"ws://127.0.0.1:{core.bus.port}/bus"
            async with connect(uri, subprotocols=[PROTOCOL, "token.abc123"]) as ws:
                json.loads(await ws.recv())  # hello
                await send_user_text(ws, "please hide the hud")
                hud_event = None
                action_result = None
                completed = None
                for _ in range(80):
                    msg = json.loads(await asyncio.wait_for(ws.recv(), 4))
                    if msg.get("topic") == "ui.hud.command" and hud_event is None:
                        hud_event = msg
                        outcome = {
                            "v": 1,
                            "kind": "command",
                            "id": new_id("cmd"),
                            "name": "ui.hud.outcome",
                            "data": {
                                "action_id": msg["data"]["action_id"],
                                "capability": msg["data"]["capability"],
                                "command": msg["data"]["command"],
                                "result": {"ok": True},
                            },
                        }
                        await ws.send(json.dumps(outcome))
                    elif msg.get("topic") == "action.result":
                        action_result = msg
                    elif msg.get("topic") == "task.completed":
                        completed = msg
                        break
                assert hud_event is not None, "validated shell.hud output must become ui.hud.command"
                assert hud_event["data"]["capability"] == "shell.hud"
                assert hud_event["data"]["command"] == {"action": "hide"}
                assert action_result is not None
                assert action_result["data"]["status"] == "ok"
                assert "executed successfully" in action_result["data"]["summary"]
                assert completed is not None
                assert "executed successfully" in completed["data"]["result"]
        finally:
            await core.stop()

    asyncio.run(body())


def test_deterministic_parser_does_not_invent_move_target_or_expand_context():
    from core.roles.doer_planner import deterministic_actions

    caps = {"shell.echo", "shell.hud"}
    assert deterministic_actions("move the hud", caps) == []
    assert deterministic_actions("expand my notes", caps) == []
    assert deterministic_actions("expand the hud", caps)[0]["args"] == {
        "action": "set_mode",
        "mode": "expanded",
        "reason": "expand the hud",
    }


def test_deterministic_parser_panel_verbs():
    from core.roles.doer_planner import deterministic_actions

    caps = {"shell.echo", "shell.hud", "shell.panel"}
    # open: host-shaped resolves directly, content requests become a search panel
    assert deterministic_actions("open a panel with example.com", caps)[0]["args"] == {
        "action": "open",
        "url": "https://example.com",
    }
    weather = deterministic_actions("open a panel with the weather", caps)[0]
    assert weather["capability"] == "shell.panel"
    assert weather["args"]["url"].startswith("https://www.google.com/search?q=weather")
    # non-open verbs never invent a target and never fall through to hud-hide
    close = deterministic_actions("close the panel", caps)
    assert [a["capability"] for a in close] == ["shell.panel"]
    assert close[0]["args"] == {"action": "close"}
    assert deterministic_actions("list panels", caps)[0]["args"] == {"action": "list"}
    # hud visibility still works when no panel intent exists
    assert deterministic_actions("hide the hud", caps)[0]["capability"] == "shell.hud"


def test_hud_shell_rejection_is_not_reported_as_action_ok(tmp_path):
    async def body():
        link = CapabilityFakeLink("hide the hud")
        core = make_core(tmp_path, link)
        await core.start()
        try:
            uri = f"ws://127.0.0.1:{core.bus.port}/bus"
            async with connect(uri, subprotocols=[PROTOCOL, "token.abc123"]) as ws:
                json.loads(await ws.recv())
                await send_user_text(ws, "please hide the hud")
                action_result = None
                for _ in range(80):
                    msg = json.loads(await asyncio.wait_for(ws.recv(), 4))
                    if msg.get("topic") == "ui.hud.command":
                        outcome = {
                            "v": 1,
                            "kind": "command",
                            "id": new_id("cmd"),
                            "name": "ui.hud.outcome",
                            "data": {
                                "action_id": msg["data"]["action_id"],
                                "capability": msg["data"]["capability"],
                                "command": msg["data"]["command"],
                                "result": {"ok": False, "error": "window unavailable"},
                            },
                        }
                        await ws.send(json.dumps(outcome))
                    elif msg.get("topic") == "action.result":
                        action_result = msg
                        break
                assert action_result is not None
                assert action_result["data"]["status"] == "error"
                assert "rejected by the shell" in action_result["data"]["summary"]
        finally:
            await core.stop()

    asyncio.run(body())


def test_model_plan_wins_before_deterministic_fallback(tmp_path):
    class ModelPlanningLink(CapabilityFakeLink):
        async def call(self, method, params=None, timeout=10.0):
            params = params or {}
            if method == "model.complete" and params.get("role") == "doer":
                return {
                    "content": json.dumps(
                        {
                            "schema_version": 1,
                            "role": "doer",
                            "say": "Planned.",
                            "mood": "neutral",
                            "thought": "fake doer plan",
                            "actions": [
                                {"capability": "shell.echo", "args": {"text": "model planned"}, "why": "explicit echo"}
                            ],
                            "uncertainty": [],
                            "status_line": "planned",
                        }
                    ),
                    "usage": {},
                    "route": "work",
                    "model": "fake",
                }
            return await super().call(method, params, timeout)

    async def body():
        link = ModelPlanningLink("echo fallback text")
        core = make_core(tmp_path, link)
        await core.start()
        try:
            async with await connect_client(core) as ws:
                await send_user_text(ws, "echo fallback text")
                for _ in range(60):
                    msg = json.loads(await asyncio.wait_for(ws.recv(), 4))
                    if msg.get("topic") == "task.completed":
                        break
                assert link.executed[0]["args"] == {"text": "model planned"}
        finally:
            await core.stop()

    asyncio.run(body())


def test_doer_model_gets_one_corrective_retry_after_invalid_output():
    class RetryLink:
        def __init__(self):
            self.model_calls = 0

        async def call(self, method, params=None, timeout=10.0):
            if method == "capability.list":
                return {"capabilities": [{"id": "shell.echo", "risk": "T0", "summary": "Echo diagnostic"}]}
            if method == "model.complete":
                self.model_calls += 1
                if self.model_calls == 1:
                    return {"content": "not json"}
                return {
                    "content": json.dumps(
                        {
                            "schema_version": 1,
                            "role": "doer",
                            "say": "Planned.",
                            "mood": "neutral",
                            "thought": "corrected",
                            "actions": [
                                {"capability": "shell.echo", "args": {"text": "retry works"}, "why": "explicit echo"}
                            ],
                            "uncertainty": [],
                        }
                    )
                }
            return {}

    async def body():
        from core.roles.doer_planner import DoerPlanner

        link = RetryLink()
        plan = await DoerPlanner(link).plan("echo retry works", conv="conv", turn="turn")
        assert link.model_calls == 2
        assert plan["_planner"] == "model"
        assert plan["actions"][0]["args"] == {"text": "retry works"}

    asyncio.run(body())


def test_doer_action_why_quotes_user_words():
    from core.roles.doer_planner import deterministic_actions

    action = deterministic_actions("echo exact words", {"shell.echo"})[0]
    assert 'User said: "echo exact words"' in action["why"]
    assert len(action["why"]) <= 240
