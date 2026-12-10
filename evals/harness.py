"""Hermetic eval harness (spec/12 QUA-010): real kernel+core, fakes only at channel boundaries."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shlex
import shutil
import socket
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from websockets.asyncio.client import connect

import kernel.gateway as gateway_module
from core.bus import PROTOCOL
from core.schemas import new_id
from kernel import face_schemas as fs
from kernel.kernel import Kernel, KernelPaths
from kernel.rpc import RpcClient, RpcClientError

REPO = Path(__file__).resolve().parents[1]
EVALS = REPO / "evals"
FIXTURE_CAPS = EVALS / "fixtures" / "capabilities"
DEFAULT_POLICY = EVALS / "fixtures" / "policy_v1.toml"
FAKE_HELPER = REPO / "tests" / "fixtures" / "fake_helper.py"


def free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = int(sock.getsockname()[1])
    sock.close()
    return port


def frozen_kernel_ts(value: str) -> str:
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _json_response(content: str) -> str:
    return json.dumps(
        {
            "schema_version": 1,
            "role": "talker",
            "say": content,
            "mood": "neutral",
            "thought": content[:80],
            "actions": [],
            "uncertainty": [],
        }
    )


def default_output(role: str) -> dict[str, Any]:
    if role == "doer":
        return {
            "schema_version": 1,
            "role": "doer",
            "say": "No matching capability is scripted.",
            "mood": "neutral",
            "thought": "scripted default doer output",
            "actions": [],
            "uncertainty": [],
            "status_line": "no scripted action",
        }
    return {
        "schema_version": 1,
        "role": "talker",
        "say": "Scripted eval response.",
        "mood": "neutral",
        "thought": "scripted default talker output",
        "actions": [],
        "uncertainty": [],
    }


class ScriptedModelServer:
    """Loopback HTTP model endpoint driven by eval golden rules."""

    def __init__(self, script: dict[str, Any]):
        self.script = script
        self.requests: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self.httpd: ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        assert self.httpd is not None
        host, port = self.httpd.server_address[:2]
        return f"http://{host}:{port}"

    @property
    def ollama_url(self) -> str:
        return self.base_url + "/api/chat"

    @property
    def openrouter_url(self) -> str:
        return self.base_url + "/api/v1/chat/completions"

    def start(self) -> None:
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                try:
                    payload = json.loads(self.rfile.read(length) or b"{}")
                except json.JSONDecodeError:
                    payload = {}
                response_line = owner.response_line(self.path, payload)
                body = (response_line + "\n").encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, name="eval-model-fake", daemon=True)
        self.thread.start()

    def close(self) -> None:
        if self.httpd is not None:
            self.httpd.shutdown()
            self.httpd.server_close()
        if self.thread is not None:
            self.thread.join(timeout=2)

    def response_line(self, path: str, payload: dict[str, Any]) -> str:
        role, user_text = self._classify(payload)
        output = self._select(role, user_text)
        with self._lock:
            self.requests.append(
                {
                    "path": path,
                    "role": role,
                    "user_text": user_text,
                    "model": payload.get("model"),
                    "message_count": len(payload.get("messages") or []),
                }
            )
        if "chat/completions" in path:
            return json.dumps(
                {
                    "choices": [{"delta": {"content": output}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                }
            )
        return json.dumps({"message": {"content": output}, "done": True, "prompt_eval_count": 10, "eval_count": 5})

    @staticmethod
    def _classify(payload: dict[str, Any]) -> tuple[str, str]:
        messages = payload.get("messages") or []
        system = next((str(m.get("content", "")) for m in messages if m.get("role") == "system"), "")
        role = "doer" if "You are the Doer" in system else "talker" if "You are the Talker" in system else "unknown"
        user_text = "\n".join(str(m.get("content", "")) for m in messages if m.get("role") == "user")
        return role, user_text

    def _select(self, role: str, user_text: str) -> str:
        for rule in self.script.get("rules", []):
            if rule.get("role") not in (None, role):
                continue
            needles = rule.get("user_contains", [])
            if isinstance(needles, str):
                needles = [needles]
            if any(needle not in user_text for needle in needles):
                continue
            output = rule.get("output")
            if isinstance(output, str):
                return output
            return json.dumps(output, separators=(",", ":"), ensure_ascii=False)
        return json.dumps(default_output(role), separators=(",", ":"), ensure_ascii=False)

    def count_path(self, needle: str) -> int:
        with self._lock:
            return sum(1 for r in self.requests if needle in r["path"])


class BusTap:
    def __init__(self, ws: Any):
        self.ws = ws
        self.events: list[dict[str, Any]] = []
        self.condition = asyncio.Condition()
        self.task = asyncio.create_task(self._pump(), name="eval-bus-tap")

    async def _pump(self) -> None:
        try:
            while True:
                msg = json.loads(await self.ws.recv())
                async with self.condition:
                    self.events.append(msg)
                    self.condition.notify_all()
        except (asyncio.CancelledError, ConnectionError):
            pass

    async def send_command(self, name: str, data: dict[str, Any] | None = None) -> str:
        cmd_id = new_id("cmd")
        await self.ws.send(json.dumps({"v": 1, "kind": "command", "id": cmd_id, "name": name, "data": data or {}}))
        return cmd_id

    async def user_text(self, text: str) -> str:
        return await self.send_command("user.text", {"text": text})

    def mark(self) -> int:
        return len(self.events)

    def since(self, mark: int = 0) -> list[dict[str, Any]]:
        return list(self.events[mark:])

    async def wait(
        self,
        topic: str,
        *,
        since: int = 0,
        timeout: float = 5.0,
        predicate: Any | None = None,
    ) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        async with self.condition:
            while True:
                for event in self.events[since:]:
                    if event.get("topic") == topic and (predicate is None or predicate(event)):
                        return event
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    seen = [e.get("topic") or e.get("kind") for e in self.events[since:]]
                    raise AssertionError(f"timed out waiting for {topic}; saw {seen}")
                try:
                    await asyncio.wait_for(self.condition.wait(), remaining)
                except TimeoutError as e:
                    seen = [ev.get("topic") or ev.get("kind") for ev in self.events[since:]]
                    raise AssertionError(f"timed out waiting for {topic}; saw {seen}") from e

    async def close(self) -> None:
        self.task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self.task
        with contextlib.suppress(Exception):
            await self.ws.close()


@dataclass
class HermeticHarness:
    scenario: dict[str, Any]
    base: Path | None = None
    paths: KernelPaths | None = None
    kernel: Kernel | None = None
    ui: RpcClient | None = None
    core_rpc: RpcClient | None = None
    bus: BusTap | None = None
    model_server: ScriptedModelServer | None = None
    _env_old: dict[str, str | None] = field(default_factory=dict)
    _urls_old: tuple[str, str] | None = None
    _auto_approve_task: asyncio.Task[None] | None = None

    async def __aenter__(self) -> HermeticHarness:
        await self.start()
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.stop()

    def _prepare_tree(self) -> KernelPaths:
        assert self.base is not None
        for d in (
            "FACE-Kernel/policy",
            "data",
            "vault",
            "work",
            "capabilities/builtin",
            "capabilities/generated",
            "capabilities/mcp",
        ):
            (self.base / d).mkdir(parents=True, exist_ok=True)
        policy_path = self.scenario.get("setup", {}).get("policy", str(DEFAULT_POLICY.relative_to(REPO)))
        policy_text = (
            (REPO / policy_path).read_text(encoding="utf-8")
            if not Path(str(policy_path)).is_absolute()
            else Path(str(policy_path)).read_text(encoding="utf-8")
        )
        (self.base / "FACE-Kernel/policy/policy.toml").write_text(policy_text, encoding="utf-8")
        target_builtin = self.base / "capabilities" / "builtin"
        for cap in (REPO / "capabilities" / "builtin").iterdir():
            if cap.is_dir():
                shutil.copytree(cap, target_builtin / cap.name, ignore=shutil.ignore_patterns("__pycache__"))
        if FIXTURE_CAPS.exists():
            for area in FIXTURE_CAPS.iterdir():
                if not area.is_dir():
                    continue
                for cap in area.iterdir():
                    if cap.is_dir():
                        shutil.copytree(cap, self.base / "capabilities" / area.name / cap.name, dirs_exist_ok=True)
        return KernelPaths(
            root=self.base / "FACE-Kernel",
            capabilities=self.base / "capabilities",
            repo=REPO,
            face_data=self.base / "data",
            vault=self.base / "vault",
            work_root=self.base / "work",
        )

    async def start(self) -> None:
        self.base = Path(tempfile.mkdtemp(prefix="mneval", dir="/tmp")).resolve()
        self.paths = self._prepare_tree()
        script_path = self.scenario.get("setup", {}).get("model_script")
        script: dict[str, Any] = {"rules": []}
        if script_path:
            script = json.loads((REPO / script_path).read_text(encoding="utf-8"))
        self.model_server = ScriptedModelServer(script)
        self.model_server.start()
        self._urls_old = (gateway_module.OLLAMA_URL, gateway_module.OPENROUTER_URL)
        if not self.scenario.get("setup", {}).get("use_real_local_model", False):
            gateway_module.OLLAMA_URL = self.model_server.ollama_url
        gateway_module.OPENROUTER_URL = self.model_server.openrouter_url
        for key in ("FACE_BRAIN_OFF", "FACE_VOICE_OFF"):
            self._env_old[key] = os.environ.get(key)
        os.environ.pop("FACE_BRAIN_OFF", None)
        os.environ["FACE_VOICE_OFF"] = "1"
        frozen = frozen_kernel_ts(self.scenario.get("setup", {}).get("clock", "2026-12-03T10:00:00+01:00"))
        helper_binary = self._fake_helper_binary() if self.scenario.get("setup", {}).get("fake_eventkit") else None
        self.kernel = Kernel(
            self.paths,
            clock=lambda: frozen,
            run_probes=False,
            spawn_core=True,
            bus_port=free_port(),
            python_exe=sys.executable,
            helper_binary=helper_binary,
        )
        await self.kernel.start()
        assert self.kernel.core_supervisor is not None
        ur, uw = await asyncio.open_unix_connection(str(self.paths.ui_sock))
        self.ui = RpcClient(ur, uw)
        await self.ui.call("session.hello", {"token": self.paths.ui_token.read_text(encoding="utf-8")})
        core_sock = self.kernel.attach_core()
        cr, cw = await asyncio.open_connection(sock=core_sock)
        self.core_rpc = RpcClient(cr, cw)
        self.bus = await self._connect_bus()
        if self.scenario.get("setup", {}).get("auto_approve"):
            self._auto_approve_task = asyncio.create_task(self._auto_approve_loop(), name="eval-auto-approve")

    async def _connect_bus(self) -> BusTap:
        assert self.paths is not None and self.kernel is not None and self.kernel.core_supervisor is not None
        port = self.kernel.core_supervisor.bus_port
        token = (self.paths.face_data / "run" / "bus.token").read_text(encoding="utf-8").strip()
        uri = f"ws://127.0.0.1:{port}/bus"
        subprotocols = [PROTOCOL, f"token.{token}"]
        last_error: Exception | None = None
        for _ in range(100):
            try:
                ws = await connect(uri, subprotocols=subprotocols)
                return BusTap(ws)
            except (ConnectionRefusedError, OSError) as e:
                last_error = e
                await asyncio.sleep(0.1)
        stderr = self.kernel.core_supervisor.stderr_tail[-800:]
        raise AssertionError(f"supervised core bus did not start: {last_error}; core stderr: {stderr}")

    def _fake_helper_binary(self) -> Path:
        """Shell wrapper around tests/fixtures/fake_helper.py — same pattern as test_service_bridge."""
        assert self.base is not None
        wrapper = self.base / "fake-helper"
        wrapper.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(FAKE_HELPER))} "$@"\n')
        wrapper.chmod(0o755)
        return wrapper

    async def _auto_approve_loop(self) -> None:
        """Scenario `auto_approve`: answer every pending approval like a human clicking yes.

        This is the honest simulation of the approval surface (spec/12): the kernel still runs the
        full ask → nonce/hash → decide → execute path; only the finger on the button is scripted.
        """
        assert self.ui is not None
        while True:
            try:
                pending = (await self.ui.call("approval.list_pending")).get("pending") or []
                for apr in pending:
                    decision = {
                        "schema_version": 1,
                        "approval_id": apr["id"],
                        "nonce": apr["nonce"],
                        "payload_hash": apr["payload_hash"],
                        "decision": "approve",
                        "channel": "cli",
                        "decided_by": "eval-auto-approve",
                        "decided_at": fs.now_ts(),
                    }
                    try:
                        await self.ui.call("approval.respond", decision)
                    except (RpcClientError, ConnectionError):
                        pass  # decided or expired between list and respond
            except (RpcClientError, ConnectionError, OSError):
                pass  # kernel mid-restart: keep polling
            await asyncio.sleep(0.05)

    async def stop(self) -> None:
        if self._auto_approve_task is not None:
            self._auto_approve_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._auto_approve_task
            self._auto_approve_task = None
        if self.bus is not None:
            await self.bus.close()
        if self.core_rpc is not None:
            await self.core_rpc.close()
        if self.ui is not None:
            await self.ui.close()
        if self.kernel is not None:
            await self.kernel.stop()
        if self._urls_old is not None:
            gateway_module.OLLAMA_URL, gateway_module.OPENROUTER_URL = self._urls_old
        for key, value in self._env_old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        if self.model_server is not None:
            self.model_server.close()
        if self.base is not None:
            shutil.rmtree(self.base, ignore_errors=True)
