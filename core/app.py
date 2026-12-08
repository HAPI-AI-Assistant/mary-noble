"""P0.7 core skeleton: bus ownership, kernel health, and the deterministic Talker path."""

from __future__ import annotations

import asyncio
import contextlib
import os
from pathlib import Path
from typing import Any

from core.bus import BusError, BusServer
from core.kernel_link import KernelLink
from core.schemas import new_id, now_ts, validate
from core.voice_link import VoiceLink
from voice.acklib import AckSelector

ZERO_POLICY = "pol_00000000000000000000000000"


class Core:
    def __init__(
        self,
        *,
        face_data: Path,
        kernel_link: KernelLink | None = None,
        dev_open_bus: bool = False,
        voice_enabled: bool = True,
        bus_port: int = 8000,
    ):
        self.face_data = face_data
        token_path = face_data / "run" / "bus.token"
        token = token_path.read_text(encoding="utf-8").strip() if token_path.exists() else ""
        if not token and not dev_open_bus:
            raise RuntimeError(f"bus token missing: {token_path}")
        self.link = kernel_link
        self.conv_id = new_id("conv")
        self._turn_lock = asyncio.Lock()
        self._health_task: asyncio.Task[None] | None = None
        self._turn_tasks: set[asyncio.Task[None]] = set()
        self.ack_selector = AckSelector()
        self.kernel_hello: dict[str, Any] = {}
        self.bus = BusServer(
            token=token,
            port=bus_port,
            dev_open=dev_open_bus,
            hello=self._hello(),
            command_handler=self.handle_command,
            binary_handler=self.handle_audio,
        )
        self.voice = VoiceLink(face_data=face_data)
        self.voice_enabled = voice_enabled

    def _hello(self) -> dict[str, Any]:
        return {
            "schema_versions": {"event_envelope": 1, "turn_output": 1, "health": 1, "hello": 1},
            "policy_version": ZERO_POLICY,
            "core_version": "0.0.0+p0.7",
            "kernel_version": "unknown",
            "persona": {"name": "Mary Noble", "voice": "undecided", "mood": "neutral"},
            "local_model": {"id": "not-selected", "version": "0", "quant": "none", "ram_mb": 0},
            "budgets": {"tokens": 0, "latency_ms": 0},
        }

    async def start(self) -> None:
        if self.link is not None:
            await self.link.connect()
            self.kernel_hello = await self.link.call("session.hello", {})
            try:
                policy = await self.link.call("policy.get_effective", {})
                version = policy.get("policy", {}).get("meta", {}).get("version")
                self.bus.hello["policy_version"] = version or self.bus.hello["policy_version"]
            except Exception:
                pass  # hello still valid with the zero-policy placeholder; kernel health loop reports reality
            self.bus.hello["kernel_version"] = self.kernel_hello.get("kernel_version", "unknown")
            schemas = self.kernel_hello.get("schema_versions")
            if isinstance(schemas, dict) and schemas:
                self.bus.hello["schema_versions"] = schemas
            self._health_task = asyncio.create_task(self._health_loop(), name="core-health")
        await self.bus.start()
        if self.voice_enabled:
            try:
                await self.voice.start()
            except Exception as e:
                # spec/04 §6: Kokoro/whisper missing or crashing ⇒ text-only mode, visibly degraded
                self.voice.degraded_reason = str(e)[:300]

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
            task = asyncio.create_task(self._respond(text.strip(), cmd["id"]), name="core-trivial-talker")
            self._turn_tasks.add(task)
            task.add_done_callback(self._turn_tasks.discard)
            return
        if name in {"ui.hud.outcome", "suggestion.accepted", "suggestion.dismissed"}:
            return  # accepted for forward-compatible shell clients; semantics arrive with their owners
        raise BusError("core.unimplemented_command", f"{name} is declared but not implemented in P0.7", retryable=False)

    async def _speak(self, text: str, meta: dict[str, Any]) -> None:
        """Synthesize and stream TTS when voice is up; silently skip in text-only degraded mode."""
        if not self.voice.available:
            return
        try:
            sentences = await self.voice.synthesize(text)
        except Exception as e:
            self.voice.degraded_reason = str(e)[:300]
            return
        for i, sentence in enumerate(sentences):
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
        await self.bus.emit("voice.tts.done", {"sentences": len(sentences)}, **meta)

    async def _respond(self, text: str, cause: str) -> None:
        async with self._turn_lock:
            turn_id = new_id("turn")
            conv = self.conv_id
            meta = {"conv": conv, "turn": turn_id, "cause": cause, "trust": "own_memory", "sens": "personal"}
            await self.bus.emit("turn.started", {"input": "user.text"}, **meta)
            await self.bus.emit("status.state", {"state": "thinking"}, conv=conv, turn=turn_id, cause=cause)
            if text.lower() in {"hi", "hello", "hey", "szia", "helló"}:
                say = "Hello, Adam."
            else:
                say = "I heard you. The deterministic P0.7 responder is running; model reasoning is not wired yet."
            output = {
                "schema_version": 1,
                "role": "talker",
                "actions": [],
                "say": say,
                "mood": "neutral",
                "thought": "Trivial Talker path; no model call, no memory write, no capability execution.",
                "uncertainty": [
                    {
                        "what": "Full conversational intelligence is outside the P0.7 skeleton.",
                        "kind": "scope",
                        "owner": "mary",
                        "resolution_hint": "P0.9 wires the real Talker and model gateway path.",
                    }
                ],
            }
            validate("turn_output", output)
            await self.bus.emit("turn.thought", {"text": output["thought"]}, **meta)
            await self.bus.emit("turn.say", {"text": output["say"]}, **meta)
            await self._speak(output["say"], meta)
            await self.bus.emit("turn.mood", {"mood": output["mood"]}, **meta)
            for uncertainty in output["uncertainty"]:
                await self.bus.emit("turn.uncertainty", uncertainty, **meta)
            await self.bus.emit("turn.completed", {"status": "ok", "responder": "deterministic-p0.7"}, **meta)
            await self.bus.emit("status.state", {"state": "idle"}, conv=conv, turn=turn_id, cause=cause)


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
        )
        await core.start()
        try:
            await asyncio.Event().wait()
        finally:
            await core.stop()

    asyncio.run(main())
