"""Kernel supervision of the Zone-1 core process (spec/00 §2, spec/02 §3)."""

from __future__ import annotations

import asyncio
import contextlib
import os
import secrets
import signal
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from kernel import sandbox

if TYPE_CHECKING:
    from kernel.kernel import Kernel


def _write_private(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)


class CoreSupervisor:
    """Spawn-and-pass core under core.sb, restart it with backoff, and never let it escape the sandbox."""

    def __init__(self, kernel: Kernel, *, python_exe: str, bus_port: int = 8000, restart: bool = True):
        self.kernel, self.python_exe, self.bus_port, self.restart = kernel, python_exe, bus_port, restart
        self.proc: asyncio.subprocess.Process | None = None
        self.restarts = 0
        self.last_error: str | None = None
        self._stopping = False
        self._watch_task: asyncio.Task[None] | None = None
        self.stderr_tail = ""
        self._stderr_tasks: set[asyncio.Task[None]] = set()

    @property
    def token_path(self) -> Path:
        return self.kernel.paths.face_data / "run" / "bus.token"

    async def start(self) -> None:
        if not (self.kernel.paths.run_dir / "core.sb").exists():
            raise RuntimeError("core.sb missing; refusing to spawn unsandboxed core")
        _write_private(self.token_path, secrets.token_hex(32))
        self._stopping = False
        await self._spawn()
        self._watch_task = asyncio.create_task(self._watch(), name="core-supervisor")

    async def stop(self) -> None:
        self._stopping = True
        if self._watch_task is not None:
            self._watch_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._watch_task
        await self._terminate()
        self.token_path.unlink(missing_ok=True)

    async def _spawn(self) -> None:
        child_sock = self.kernel.attach_core()
        fd = child_sock.fileno()
        purelib = subprocess.check_output(
            [self.python_exe, "-c", 'import sysconfig; print(sysconfig.get_paths()["purelib"])'], text=True
        ).strip()
        env = {
            "PATH": "/usr/bin:/bin",
            "PYTHONPATH": f"{self.kernel.paths.repo}:{purelib}",
            "HOME": str(self.kernel.paths.face_data),
            "TMPDIR": str(self.kernel.paths.face_data / "tmp") + "/",
            "FACE_CORE_FD": str(fd),
        }
        # test/ops knob pass-through: hermetic brain-off for restart-mechanics tests and CI runners without ollama
        if os.environ.get("FACE_BRAIN_OFF"):
            env["FACE_BRAIN_OFF"] = os.environ["FACE_BRAIN_OFF"]
        if os.environ.get("FACE_VOICE_OFF"):
            env["FACE_VOICE_OFF"] = os.environ["FACE_VOICE_OFF"]
        (self.kernel.paths.face_data / "tmp").mkdir(parents=True, exist_ok=True)
        exe = sandbox.interpreter_paths(self.python_exe)[0][0]
        try:
            self.proc = await asyncio.create_subprocess_exec(
                sandbox.SANDBOX_EXEC,
                "-f",
                str(self.kernel.paths.run_dir / "core.sb"),
                exe,
                "-m",
                "core",
                "--face-data",
                str(self.kernel.paths.face_data),
                "--bus-port",
                str(self.bus_port),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(self.kernel.paths.repo),
                env=env,
                pass_fds=(fd,),
                start_new_session=True,
            )
        except OSError as e:
            self.last_error = str(e)[:300]
            self.proc = None
            raise
        finally:
            child_sock.close()
        if self.proc is not None and self.proc.stderr is not None:
            task = asyncio.create_task(self._drain_stderr(self.proc), name="core-stderr")
            self._stderr_tasks.add(task)
            task.add_done_callback(self._stderr_tasks.discard)

    async def _drain_stderr(self, proc: asyncio.subprocess.Process) -> None:
        assert proc.stderr is not None
        chunks: list[bytes] = []
        total = 0
        while chunk := await proc.stderr.read(4096):
            chunks.append(chunk)
            total += len(chunk)
            if total > 16384:
                chunks = chunks[-4:]
                total = sum(len(c) for c in chunks)
        self.stderr_tail = b"".join(chunks).decode(errors="replace")[-4000:]
        self.last_error = self.stderr_tail[-300:] or self.last_error

    async def _watch(self) -> None:
        backoff = 0.5
        while not self._stopping:
            if self.proc is None:
                await asyncio.sleep(backoff)
            else:
                rc = await self.proc.wait()
                self.kernel.audit.append(
                    "system", {"event": "core.exited", "ts": self.kernel.clock(), "returncode": rc}
                )
            if self._stopping or not self.restart:
                return
            self.restarts += 1
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 5.0)
            try:
                await self._spawn()
                backoff = 0.5
                self.kernel.audit.append(
                    "system", {"event": "core.restarted", "ts": self.kernel.clock(), "count": self.restarts}
                )
            except OSError as e:
                self.last_error = str(e)[:300]

    async def _terminate(self) -> None:
        proc = self.proc
        if proc is None or proc.returncode is not None:
            return
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGTERM)
        try:
            await asyncio.wait_for(proc.wait(), 2.0)
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(proc.pid, signal.SIGKILL)
            await proc.wait()

    def status(self) -> dict[str, object]:
        rc = None if self.proc is None else self.proc.returncode
        return {
            "state": "up" if self.proc is not None and rc is None else "down",
            "pid": None if self.proc is None else self.proc.pid,
            "restarts": self.restarts,
            "last_error": self.last_error,
            "stderr_tail": self.stderr_tail[-500:],
        }
