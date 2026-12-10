"""P0.7 core skeleton: bus ownership, kernel health, and the deterministic Talker path."""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
from pathlib import Path
from typing import Any

from core.bus import BusError, BusServer
from core.kernel_link import KernelLink
from core.roles.doer import DoerRunner, DoerTask
from core.roles.doer_planner import DoerPlanner, deterministic_actions
from core.roles.talker import Talker
from core.schemas import new_id, now_ts, validate
from core.voice_link import VoiceLink
from voice.acklib import AckSelector
from voice.config import STT_MAX_AUDIO_SECONDS

ZERO_POLICY = "pol_00000000000000000000000000"


class Core:
    def __init__(
        self,
        *,
        face_data: Path,
        kernel_link: KernelLink | None = None,
        dev_open_bus: bool = False,
        voice_enabled: bool = True,
        brain_enabled: bool = True,
        bus_port: int = 8000,
        static_root: Path | None = None,
    ):
        self.face_data = face_data
        token_path = face_data / "run" / "bus.token"
        token = token_path.read_text(encoding="utf-8").strip() if token_path.exists() else ""
        if not token and not dev_open_bus:
            raise RuntimeError(f"bus token missing: {token_path}")
        self.link = kernel_link
        if self.link is not None:
            self.link.notification_handler = self._kernel_notification
        self.conv_id = new_id("conv")
        self._turn_lock = asyncio.Lock()
        self._health_task: asyncio.Task[None] | None = None
        self._turn_tasks: set[asyncio.Task[None]] = set()
        self._audio_generation = 0
        self._hud_outcome_waiters: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self.ack_selector = AckSelector()
        self.kernel_hello: dict[str, Any] = {}
        self.bus = BusServer(
            token=token,
            port=bus_port,
            dev_open=dev_open_bus,
            hello=self._hello(),
            command_handler=self.handle_command,
            binary_handler=self.handle_audio,
            static_root=static_root or Path(__file__).resolve().parents[1] / "shell" / "renderer",
        )
        self.voice = VoiceLink(face_data=face_data)
        self.voice_enabled = voice_enabled
        self.talker = Talker(kernel_link) if (kernel_link is not None and brain_enabled) else None
        self.doer_planner = DoerPlanner(kernel_link) if kernel_link is not None else None
        self.doer = DoerRunner(self.bus_emitter())

    def _hello(self) -> dict[str, Any]:
        hello = {
            "schema_version": 1,
            "protocol": 1,
            "persona": {"name": "Mary Noble"},
            "route": {"brain": "local", "local_model": "none", "cloud_model": None},
            "senses": {},
            "voice": {"mic": "off", "wake_word": "hey mary", "stt_max_audio_seconds": STT_MAX_AUDIO_SECONDS},
            "budgets": {},
            "policy_version": ZERO_POLICY,
            "safe_mode": False,
        }
        validate("hello", hello)
        return hello

    def _apply_policy_hello(self, policy_doc: dict[str, Any]) -> None:
        """Populate the spec-shaped hello route/sense/voice facts from effective policy."""
        egress = policy_doc.get("egress") or {}
        routes = egress.get("route") or []
        default_name = egress.get("default_route")
        default_route = next((r for r in routes if r.get("name") == default_name), None) or (
            routes[0] if routes else {}
        )
        local_route = next((r for r in routes if r.get("kind") == "local"), {})
        cloud_route = next((r for r in routes if r.get("kind") == "cloud"), {})
        local_models = local_route.get("models") or []
        cloud_models = cloud_route.get("models") or []
        route = {
            "brain": "cloud" if default_route.get("kind") == "cloud" else "local",
            "local_model": local_models[0] if local_models else "none",
            "cloud_model": cloud_models[0] if cloud_models else None,
        }
        senses_doc = policy_doc.get("senses") or {}
        senses = {
            key: bool(senses_doc.get(key))
            for key in ("s0_context", "s1_screen_text", "s2_screenshot")
            if key in senses_doc
        }
        mic_mode = senses_doc.get("s3_mic", "off")
        mic = {"off": "off", "ptt": "ptt", "wake": "wake_armed"}.get(mic_mode, "off")
        self.bus.hello.update(
            {
                "route": route,
                "senses": senses,
                "voice": {
                    "mic": mic,
                    "wake_word": senses_doc.get("wake_word", "hey mary"),
                    "stt_max_audio_seconds": STT_MAX_AUDIO_SECONDS,
                },
                "budgets": {"monthly_budget_usd": float(egress.get("monthly_budget_usd") or 0.0)},
            }
        )
        validate("hello", self.bus.hello)

    def bus_emitter(self):
        async def emit(topic, data, **meta):
            await self.bus.emit(topic, data, **meta)
            if topic == "task.completed":
                await self._task_callback(data, meta)

        return emit

    async def _task_callback(self, data: dict[str, Any], meta: dict[str, Any]) -> None:
        """VOI-T05: long task finished ⇒ callback arrives once, spoken in persona."""
        if self.talker is None:
            return
        conv = meta.get("conv") or self.conv_id
        turn = new_id("turn")
        cb_meta = {"conv": conv, "turn": turn, "trust": "own_memory", "sens": "personal"}
        try:
            task = self.doer.tasks.get(data["task_id"])
            output = await self.talker.relay_result(
                task.request if task else data.get("request", "the task"),
                data.get("result", ""),
                conv=conv,
                turn=turn,
            )
        except Exception:
            output = None
        text = output["say"] if output else f"Done: {str(data.get('result', ''))[:200]}"
        await self.bus.emit("proactive.speak", {"text": text, "kind": "callback"}, **cb_meta)
        await self._speak(text, cb_meta)

    async def start(self) -> None:
        if self.link is not None:
            await self.link.connect()
            self.kernel_hello = await self.link.call("session.hello", {})
            try:
                policy = await self.link.call("policy.get_effective", {})
                policy_doc = policy.get("policy", {})
                version = policy_doc.get("meta", {}).get("version")
                self.bus.hello["policy_version"] = version or self.bus.hello["policy_version"]
                self._apply_policy_hello(policy_doc)
            except Exception:
                pass  # hello still valid with the zero-policy placeholder; kernel health loop reports reality
            self.bus.hello["safe_mode"] = bool(self.kernel_hello.get("safe_mode"))
            validate("hello", self.bus.hello)
            self._health_task = asyncio.create_task(self._health_loop(), name="core-health")
        await self.bus.start()
        # P0.10 truth-in-UI: policy may target ptt/wake, but this typed-chat shell has no
        # renderer mic capture yet, so the runtime mic state is honestly off until capture ships.
        await self.bus.emit(
            "voice.mic",
            {"state": "off", "reason": "typed-chat shell has no mic capture yet"},
            trust="own_memory",
            sens="public",
        )
        if self.voice_enabled:
            try:
                await self.voice.start()
            except Exception as e:
                # spec/04 §6: Kokoro/whisper missing or crashing ⇒ text-only mode, visibly degraded
                self.voice.degraded_reason = str(e)[:300]
        await self._emit_health()

    async def stop(self) -> None:
        if self.voice_enabled:
            await self.voice.stop()
        if self._health_task is not None:
            self._health_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._health_task
        await self.bus.close()
        if self.link is not None:
            await self.link.close()

    async def _emit_health(self) -> None:
        """Best-effort local health mirror for the shell; kernel remains the authority for actions."""
        voice_state = "up" if self.voice.available else ("degraded" if self.voice_enabled else "down")
        components = {
            "core": {"state": "up"},
            "voice": {"state": voice_state},
        }
        if self.voice.degraded_reason:
            components["voice"]["reason"] = self.voice.degraded_reason[:200]
        if self.link is None:
            components["kernel"] = {"state": "down", "reason": "no kernel link; deterministic fallback"}
        else:
            components["kernel"] = {"state": "up"}
        await self.bus.emit(
            "system.health",
            {
                "schema_version": 1,
                "safe_mode": bool(self.kernel_hello.get("safe_mode")),
                "components": components,
            },
        )

    async def _kernel_notification(self, method: str, params: dict[str, Any]) -> None:
        """Relay kernel display-only notifications onto the bus (KUI authority stays kernel-side)."""
        if method == "approval.notify":
            await self.bus.emit("approval.requested", params)
        elif method in {"approval.decided", "approval.expired"}:
            await self.bus.emit(method, params)
        elif method == "sense.indicator":
            await self.bus.emit("sense.indicator", params, trust="own_memory", sens="public")
        elif method == "system.health":
            await self.bus.emit("system.health", params)

    async def _health_loop(self) -> None:
        assert self.link is not None
        while True:
            await self.link.notify(
                "health.report",
                {"service": "core", "status": "ok", "ts": now_ts()},
            )
            await asyncio.sleep(5.0)

    async def handle_audio(self, raw: bytes) -> None:
        """user.audio: one binary frame = one complete utterance blob (legacy webm/opus shape).

        [ASSUMPTION] streaming chunk assembly/VAD endpointing is shell-side work (P0.10);
        the wire shape matches the proven legacy browser path.
        """
        if not self.voice.available:
            return  # text-only degraded mode: audio dropped, health shows why
        text = await self.voice.transcribe(raw)
        if not text.strip():
            return
        await self.bus.emit(
            "voice.stt.transcript",
            {"text": text, "input_mode": "voice"},
            conv=self.conv_id,
            trust="user",
            sens="personal",
        )
        phrase = self.ack_selector.select("ack")
        await self.bus.emit(
            "voice.ack",
            {"phrase_id": phrase["id"], "mood": phrase["mood"]},
            conv=self.conv_id,
            trust="own_memory",
            sens="public",
        )
        task = asyncio.create_task(self._respond(text.strip(), "user.audio"), name="core-voice-turn")
        self._turn_tasks.add(task)
        task.add_done_callback(self._turn_tasks.discard)

    async def handle_command(self, cmd: dict[str, Any]) -> None:
        name = cmd["name"]
        if name == "user.text":
            data = cmd.get("data") or {}
            text = data.get("text")
            if not isinstance(text, str) or not text.strip():
                raise BusError("core.invalid_command", "user.text requires data.text")
            # VOI-013: the pregenerated ack is emitted before any model/work processing —
            # first sound depends only on the library, never on inference latency.
            phrase = self.ack_selector.select("ack")
            await self.bus.emit(
                "voice.ack",
                {"phrase_id": phrase["id"], "mood": phrase["mood"]},
                conv=self.conv_id,
                cause=cmd["id"],
                trust="own_memory",
                sens="public",
            )
            responder = self._respond_why if self._is_why_question(text) else self._respond
            task = asyncio.create_task(responder(text.strip(), cmd["id"]), name="core-trivial-talker")
            self._turn_tasks.add(task)
            task.add_done_callback(self._turn_tasks.discard)
            return
        if name == "user.barge_in":
            # VOI-020/023: shell playback stops locally; core must also invalidate any
            # not-yet-sent chunks for the interrupted generation so stale audio cannot follow.
            self._audio_generation += 1
            await self.bus.emit(
                "user.barge_in",
                {"reason": "user input"},
                conv=self.conv_id,
                cause=cmd["id"],
                trust="user",
                sens="public",
            )
            return
        if name == "user.cancel":
            cancelled = await self.doer.cancel_conv_tasks(self.conv_id)
            if cancelled:
                phrase = self.ack_selector.select("cancel")
                await self.bus.emit(
                    "voice.ack",
                    {"phrase_id": phrase["id"], "mood": phrase["mood"]},
                    conv=self.conv_id,
                    cause=cmd["id"],
                    trust="own_memory",
                    sens="public",
                )
                await self.bus.emit(
                    "turn.say",
                    {"text": phrase["text"]},
                    conv=self.conv_id,
                    trust="own_memory",
                    sens="personal",
                )
            else:
                await self.bus.emit(
                    "turn.say",
                    {"text": "Nothing is running right now."},
                    conv=self.conv_id,
                    trust="own_memory",
                    sens="personal",
                )
            return
        if name in ("ui.hud.outcome", "ui.panel.outcome"):
            data = cmd.get("data") or {}
            action_id = data.get("action_id")
            if isinstance(action_id, str):
                waiter = self._hud_outcome_waiters.get(action_id)
                if waiter is not None and not waiter.done():
                    waiter.set_result(data)
            return
        if name in {"suggestion.accepted", "suggestion.dismissed"}:
            return  # accepted for forward-compatible shell clients; semantics arrive with their owners
        raise BusError("core.unimplemented_command", f"{name} is declared but not implemented in P0.7", retryable=False)

    async def _speak(self, text: str, meta: dict[str, Any]) -> None:
        """Synthesize and stream TTS when voice is up; silently skip in text-only degraded mode."""
        if not self.voice.available:
            return
        generation = self._audio_generation
        try:
            sentences = await self.voice.synthesize(text)
        except Exception as e:
            self.voice.degraded_reason = str(e)[:300]
            await self._emit_health()
            return
        sent = 0
        for i, sentence in enumerate(sentences):
            if generation != self._audio_generation:
                break
            await self.bus.emit(
                "voice.tts.audio",
                {
                    "wav_b64": sentence["wav_b64"],
                    "words": sentence["words"],
                    "wtimes": sentence["wtimes"],
                    "wdurations": sentence["wdurations"],
                    "sentence_index": i,
                },
                **meta,
            )
            sent += 1
        if sent == len(sentences):
            await self.bus.emit("voice.tts.done", {"sentences": len(sentences)}, **meta)

    @staticmethod
    def _is_why_question(text: str) -> bool:
        return bool(re.search(r"\bwhy\s+(?:did|do)\s+(?:you|u)\b", text, flags=re.IGNORECASE))

    async def _respond_why(self, text: str, cause: str) -> None:
        async with self._turn_lock:
            turn_id = new_id("turn")
            conv = self.conv_id
            meta = {"conv": conv, "turn": turn_id, "cause": cause, "trust": "own_memory", "sens": "personal"}
            await self.bus.emit("turn.started", {"input": "user.text"}, **meta)
            await self.bus.emit("status.state", {"state": "thinking"}, conv=conv, turn=turn_id, cause=cause)
            answer, uncertainty = await self._answer_from_audit(text)
            await self.bus.emit("turn.thought", {"text": "Answered from kernel audit without model inference."}, **meta)
            await self.bus.emit("turn.say", {"text": answer}, **meta)
            await self._speak(answer, meta)
            await self.bus.emit("turn.mood", {"mood": "neutral"}, **meta)
            if uncertainty is not None:
                await self.bus.emit("turn.uncertainty", uncertainty, **meta)
            await self.bus.emit(
                "turn.completed",
                {"status": "ok", "responder": "audit-explain", "fallback": False},
                **meta,
            )
            await self.bus.emit("status.state", {"state": "idle"}, conv=conv, turn=turn_id, cause=cause)

    async def _answer_from_audit(self, text: str) -> tuple[str, dict[str, Any] | None]:
        if self.link is None:
            return "I cannot answer that because my kernel audit link is unavailable.", None
        try:
            rows = await self.link.call("audit.query", {"kind": "action", "limit": 20}, timeout=5.0)
        except Exception as e:
            return f"I cannot answer that because the audit query failed: {type(e).__name__}.", None
        records = [
            r
            for r in rows.get("records", [])
            if isinstance(r, dict) and isinstance(r.get("id"), str) and r.get("result", {}).get("status") != "started"
        ]
        if not records:
            return "I have no completed action in the audit record yet.", None

        def strings(value: Any) -> list[str]:
            if isinstance(value, str):
                return [value]
            if isinstance(value, dict):
                return [s for v in value.values() for s in strings(v)]
            if isinstance(value, list):
                return [s for v in value for s in strings(v)]
            return []

        low = text.lower()
        scored: list[tuple[int, dict[str, Any]]] = []
        for rec in records:
            capability = str(rec.get("capability", "")).split("@", 1)[0]
            leaf = capability.rsplit(".", 1)[-1]
            score = 0
            if capability and capability in low:
                score += 6
            elif leaf and leaf in low:
                score += 3
            for value in strings(rec.get("args") or {}):
                folded = " ".join(value.lower().split())
                if len(folded) >= 4 and folded in low:
                    score += 5
            if score:
                scored.append((score, rec))
        if scored:
            best_score = max(score for score, _rec in scored)
            best = [rec for score, rec in scored if score == best_score]
        elif len(records) == 1:
            best = records
        else:
            best = []
        if len(best) != 1:
            uncertainty = {
                "what": "The action reference is not precise enough to identify one audit record.",
                "kind": "scope",
                "owner": "user",
                "resolution_hint": "Name the capability or repeat a distinctive part of the action.",
            }
            return "I cannot tell exactly which action you mean, so I am not guessing.", uncertainty
        action_id = best[0]["id"]
        try:
            explanation = await self.link.call("audit.explain", {"id": action_id}, timeout=5.0)
        except Exception as e:
            return f"I found the action reference, but the audit explanation failed: {type(e).__name__}.", None
        actions = explanation.get("actions") or []
        if not explanation.get("found") or not actions:
            return "I found the action reference, but the detailed audit record is missing.", None
        last = actions[-1]
        capability = str(last.get("capability", "unknown capability")).split("@", 1)[0]
        status = str((last.get("result") or {}).get("status", "unknown"))
        why = str(last.get("why", ""))
        approval = str((last.get("approval") or {}).get("mode", "none"))
        answer = (
            f"Audit record {action_id}: {capability} ended {status}. "
            f"Why, exactly as recorded: {why} "
            f"Approval mode: {approval}."
        )
        return answer[:600], None

    async def _respond(self, text: str, cause: str) -> None:
        async with self._turn_lock:
            turn_id = new_id("turn")
            conv = self.conv_id
            meta = {"conv": conv, "turn": turn_id, "cause": cause, "trust": "own_memory", "sens": "personal"}
            await self.bus.emit("turn.started", {"input": "user.text"}, **meta)
            await self.bus.emit("status.state", {"state": "thinking"}, conv=conv, turn=turn_id, cause=cause)
            used_fallback = False
            if self.talker is not None:
                try:
                    output = await self.talker.respond(text, conv=conv, turn=turn_id)
                    used_fallback = bool(output.pop("_honest_fallback", False))
                except Exception as e:
                    # gateway down/unreachable: honest degradation, never a silent hang
                    output = self._fallback_output(f"model gateway unreachable: {type(e).__name__}", text)
                    used_fallback = True
            else:
                output = self._fallback_output("no kernel link; deterministic responder", text)
                used_fallback = True
            await self.bus.emit("turn.thought", {"text": output["thought"]}, **meta)
            await self.bus.emit("turn.say", {"text": output["say"]}, **meta)
            await self._speak(output["say"], meta)
            await self.bus.emit("turn.mood", {"mood": output["mood"]}, **meta)
            for uncertainty in output.get("uncertainty", []):
                await self.bus.emit("turn.uncertainty", uncertainty, **meta)
            handoff = output.get("handoff")
            if not handoff and deterministic_actions(text, {"shell.echo", "shell.hud", "shell.panel"}):
                # P0.11 narrow router safety-net: explicit echo/HUD/panel commands must not depend on
                # whether a small local model happens to emit the handoff key. This only routes;
                # planning, policy, approval and execution remain Doer/kernel responsibilities.
                handoff = {"request": text, "expected_duration": "short"}
                output.setdefault("uncertainty", []).append(
                    {
                        "what": "The explicit action command was routed deterministically after missed model handoff.",
                        "kind": "other",
                        "owner": "mary",
                        "resolution_hint": "Improve Talker handoff reliability for explicit action requests.",
                    }
                )
                await self.bus.emit("turn.uncertainty", output["uncertainty"][-1], **meta)
            if handoff:
                # BRN handoff is a trigger, not permission to paraphrase away the user's ask:
                # the Doer receives the original utterance verbatim, preserving faithfulness
                # even when a small local model summarizes badly.
                task = DoerTask(id=new_id("task"), request=text, conv=conv, turn=turn_id)
                await self.doer.start(task, self._doer_worker)
            await self.bus.emit(
                "turn.completed",
                {
                    "status": "degraded" if used_fallback else "ok",
                    "responder": "deterministic-fallback" if used_fallback else "talker",
                    "fallback": used_fallback,
                },
                **meta,
            )
            await self.bus.emit("status.state", {"state": "idle"}, conv=conv, turn=turn_id, cause=cause)

    @staticmethod
    def _fallback_output(reason: str, user_text: str = "") -> dict[str, Any]:
        greeting = user_text.lower() in {"hi", "hello", "hey", "szia", "helló"}
        output = {
            "schema_version": 1,
            "role": "talker",
            "actions": [],
            "say": "Hello, Adam." if greeting else "I heard you, but my model path is not available right now.",
            "mood": "neutral",
            "thought": f"Fallback responder: {reason[:120]}",
            "uncertainty": [
                {
                    "what": "Model reasoning was unavailable for this turn.",
                    "kind": "other",
                    "owner": "mary",
                    "resolution_hint": "Check kernel gateway health and route configuration.",
                }
            ],
        }
        validate("turn_output", output)
        return output

    async def _doer_worker(self, task: DoerTask) -> str:
        """Plan through the Doer role, then execute only through kernel capability.execute."""
        if self.link is None or self.doer_planner is None:
            return "I cannot act because the kernel link is unavailable; no capability was attempted."
        try:
            plan = await self.doer_planner.plan(task.request, conv=task.conv, turn=task.turn)
        except Exception as e:
            return f"Doer planning failed before any capability was attempted: {type(e).__name__}."
        status_line = plan.get("status_line")
        if isinstance(status_line, str) and status_line:
            await self.bus.emit(
                "task.progress",
                {"task_id": task.id, "status_line": status_line},
                conv=task.conv,
                turn=task.turn,
                trust="own_memory",
                sens="personal",
            )
        for uncertainty in (plan.get("uncertainty") or [])[:8]:
            await self.bus.emit(
                "turn.uncertainty",
                uncertainty,
                conv=task.conv,
                turn=task.turn,
                trust="own_memory",
                sens="personal",
            )
        actions = plan.get("actions") or []
        if not actions:
            return str(plan.get("say") or "No matching capability is available yet.")[:600]
        results = []
        for action in actions[:2]:
            results.append(await self._execute_planned_action(task, action))
        return " ".join(results)[:1800]

    async def _execute_planned_action(self, task: DoerTask, action: dict[str, Any]) -> str:
        capability = action["capability"]
        args = action.get("args") or {}
        why = action.get("why") or task.request[:200]
        await self.bus.emit(
            "action.proposed",
            {"capability": capability, "args": args, "why": why, "task_id": task.id},
            conv=task.conv,
            turn=task.turn,
            trust="own_memory",
            sens="personal",
        )
        req = {
            "schema_version": 1,
            "capability": capability,
            "args": args,
            "why": why,
            "actor": {"role": "doer"},
            "conv": task.conv,
            "turn": task.turn,
            "task": task.id,
            "context": [{"id": f"user-request:{task.turn}", "trust": "user", "sensitivity": "personal"}],
            "wait": "result",
        }
        if action.get("dry_run"):
            req["dry_run"] = True
        assert self.link is not None
        try:
            result = await self.link.call("capability.execute", req, timeout=620.0)
        except Exception as e:
            summary = f"{capability} could not be executed because the kernel call failed: {type(e).__name__}."
            await self._emit_action_result(task, capability, None, "error", summary)
            return summary
        status = result.get("status", "error")
        action_id = result.get("action_id")
        if status == "pending_approval":
            summary = f"{capability} is still waiting for human approval; nothing was executed."
        elif status == "denied":
            err = result.get("error") or {}
            summary = f"{capability} was denied: {err.get('message') or err.get('code') or 'policy denied'}."
        elif status == "error":
            err = result.get("error") or {}
            summary = f"{capability} failed: {err.get('user_message') or err.get('message') or 'worker error'}."
        elif status in {"ok", "dry_run"}:
            summary, end_to_end_status = await self._capability_success_summary(
                task, capability, result, dry=status == "dry_run"
            )
            # Kernel status says the worker completed; action.result must tell the user-visible truth.
            # For shell.hud that truth includes the shell actuator outcome after the worker validated the command.
            status = end_to_end_status
        else:
            summary = f"{capability} returned unexpected status {status!r}; no outcome is claimed."
        await self._emit_action_result(task, capability, action_id, status, summary)
        return summary

    async def _capability_success_summary(
        self, task: DoerTask, capability: str, result: dict[str, Any], *, dry: bool
    ) -> tuple[str, str]:
        output = result.get("output") or {}
        if capability == "shell.echo":
            echo = output.get("echo")
            if isinstance(echo, str):
                return ("Dry run echo: " if dry else "Echo: ") + echo[:400], "dry_run" if dry else "ok"
        if capability == "shell.hud":
            command = (output.get("command") or {}) if isinstance(output, dict) else {}
            if command.get("action") == "none":
                return "The HUD command was malformed or empty, so nothing was sent to the shell.", "error"
            if dry:
                return (
                    f"Dry run validated HUD command {command.get('action')}; nothing was sent to the shell.",
                    "dry_run",
                )
            outcome = await self._dispatch_ui_command(
                "ui.hud.command", result.get("action_id"), capability, command, task
            )
            if outcome is None:
                return (
                    f"Validated HUD command {command.get('action')} was emitted, but no shell outcome arrived; "
                    "execution is unconfirmed.",
                    "error",
                )
            shell_result = outcome.get("result") or {}
            if shell_result.get("ok"):
                return f"HUD command {command.get('action')} executed successfully.", "ok"
            reason = shell_result.get("error", "unknown")
            return f"HUD command {command.get('action')} was rejected by the shell: {reason}.", "error"
        if capability == "shell.panel":
            command = (output.get("command") or {}) if isinstance(output, dict) else {}
            if command.get("action") == "none":
                return "The panel command was malformed or empty, so nothing was sent to the shell.", "error"
            if dry:
                return (
                    f"Dry run validated panel command {command.get('action')}; nothing was sent to the shell.",
                    "dry_run",
                )
            outcome = await self._dispatch_ui_command(
                "ui.panel.command", result.get("action_id"), capability, command, task
            )
            if outcome is None:
                return (
                    f"Validated panel command {command.get('action')} was emitted, but no shell outcome arrived; "
                    "execution is unconfirmed.",
                    "error",
                )
            shell_result = outcome.get("result") or {}
            if shell_result.get("ok"):
                note = shell_result.get("note") or f"Panel command {command.get('action')} executed successfully."
                return note, "ok"
            reason = shell_result.get("error", "unknown")
            return f"Panel command {command.get('action')} was rejected by the shell: {reason}.", "error"
        return f"{capability} completed successfully.", "dry_run" if dry else "ok"

    async def _emit_action_result(
        self, task: DoerTask, capability: str, action_id: str | None, status: str, summary: str
    ) -> None:
        data = {"capability": capability, "status": status, "summary": summary[:500], "task_id": task.id}
        if action_id:
            data["action_id"] = action_id
        await self.bus.emit(
            "action.result",
            data,
            conv=task.conv,
            turn=task.turn,
            trust="own_memory",
            sens="personal",
        )

    async def _dispatch_ui_command(
        self, topic: str, action_id: str | None, capability: str, command: dict[str, Any], task: DoerTask
    ) -> dict[str, Any] | None:
        """Emit the validated command and wait for the actuator's outcome; absence is explicit."""
        correlation = action_id or new_id("act")
        waiter: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._hud_outcome_waiters[correlation] = waiter
        try:
            await self.bus.emit(
                topic,
                {"action_id": correlation, "capability": capability, "command": command},
                conv=task.conv,
                turn=task.turn,
                trust="own_memory",
                sens="personal",
            )
            try:
                return await asyncio.wait_for(waiter, timeout=15.0)
            except TimeoutError:
                return None
        finally:
            self._hud_outcome_waiters.pop(correlation, None)


def link_from_environment() -> KernelLink | None:
    fd = os.environ.get("FACE_CORE_FD")
    return KernelLink(int(fd)) if fd is not None else None


def run_core(*, face_data: Path, bus_port: int = 8000, dev_open_bus: bool = False) -> None:
    async def main() -> None:
        core = Core(
            face_data=face_data,
            kernel_link=link_from_environment(),
            dev_open_bus=dev_open_bus,
            bus_port=bus_port,
            brain_enabled=os.environ.get("FACE_BRAIN_OFF") != "1",
            voice_enabled=os.environ.get("FACE_VOICE_OFF") != "1",
        )
        await core.start()
        try:
            await asyncio.Event().wait()
        finally:
            await core.stop()

    asyncio.run(main())
