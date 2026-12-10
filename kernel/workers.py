"""Worker spawner (spec/02 §3, spec/07 §3.2): sandboxed spawn, single-use call token, timeout kill, output cap."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import secrets
import shutil
import signal
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from kernel import sandbox
from kernel.errors import KernelError
from kernel.registry import Capability

OUTPUT_CAP_BYTES = 1 << 20  # spec/02 §10: 1 MiB [ASSUMPTION in spec]
STDERR_CAP_BYTES = 64 << 10
SHIM_SOURCE = (Path(__file__).resolve().parent / "worker_shim.py").read_text(encoding="utf-8")


@dataclass
class WorkerOutcome:
    status: str  # ok | error
    token: str
    output: dict[str, Any] | None = None
    receipt_data: dict[str, Any] | None = None
    undo: dict[str, Any] | None = None
    dry_run_summary: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    user_message: str | None = None
    truncated: bool = False
    duration_ms: int = 0
    progress: list[str] = field(default_factory=list)
    stderr_tail: str = ""


def new_call_token() -> str:
    from kernel.face_schemas import new_id

    return new_id("tok")


async def _read_capped(
    stream: asyncio.StreamReader, cap: int, on_overflow: Callable[[], None] | None = None
) -> tuple[bytes, bool]:
    """Keep the first `cap` bytes. On overflow call `on_overflow` once, then drain to EOF so the pipe can close."""
    buf = bytearray()
    truncated = False
    while chunk := await stream.read(65536):
        if truncated:
            continue
        buf += chunk
        if len(buf) > cap:
            del buf[cap:]
            truncated = True
            if on_overflow:
                on_overflow()
    return bytes(buf), truncated


def _kill(proc: asyncio.subprocess.Process) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)
    with contextlib.suppress(ProcessLookupError):
        proc.kill()


async def run_worker(
    cap: Capability,
    *,
    args: dict[str, Any],
    face_kernel: Path,
    run_dir: Path,
    work_root: Path,
    dry_run: bool = False,
    call_secrets: dict[str, str] | None = None,
    idempotency_key: str | None = None,
    timeout_s: float | None = None,
    output_cap: int = OUTPUT_CAP_BYTES,
    python_exe: str | None = None,
    service_handler: Callable[[str, dict], Any] | None = None,
) -> WorkerOutcome:
    token = new_call_token()
    # Worker temp dirs live OUTSIDE the kernel tree: worker.sb denies everything under <FACE_KERNEL>.
    work_root.mkdir(parents=True, exist_ok=True)
    worker_tmp = Path(tempfile.mkdtemp(prefix=f"w-{cap.id}-", dir=work_root))
    profile_path = run_dir / f"worker-{token}.sb"
    timeout = cap.timeout_s if timeout_s is None else timeout_s
    t0 = time.monotonic()
    try:
        sandbox.write_profile(
            profile_path,
            sandbox.worker_profile(
                cap_dir=cap.root,
                worker_tmp=worker_tmp,
                face_kernel=face_kernel,
                network=bool(cap.network),
                fs_read=cap.fs_read,
                fs_write=cap.fs_write,
                python_exe=python_exe,
            ),
        )
        exe = sandbox.interpreter_paths(python_exe)[0][0]
        try:
            proc = await asyncio.create_subprocess_exec(
                sandbox.SANDBOX_EXEC,
                "-f",
                str(profile_path),
                exe,
                "-I",
                "-c",
                SHIM_SOURCE,
                str(cap.entrypoint),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(worker_tmp),
                env={"PATH": "/usr/bin:/bin", "HOME": str(worker_tmp), "TMPDIR": str(worker_tmp) + "/"},
                start_new_session=True,
            )
        except OSError as e:
            return WorkerOutcome("error", token, error_code="sandbox.spawn_failed", error_message=str(e))
        call = {"type": "call", "token": token, "args": args, "dry_run": dry_run, "secrets": call_secrets or {}}
        if cap.function == "undo":
            call["fn"] = "undo"
        if idempotency_key:
            call["idempotency_key"] = idempotency_key
        assert proc.stdin and proc.stdout and proc.stderr
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            proc.stdin.write((json.dumps(call) + "\n").encode())
            await proc.stdin.drain()
        # stdin stays open: service_response frames are written while the worker runs (CAP-011a)
        out_task = asyncio.ensure_future(_pump_stdout(proc, token, output_cap, service_handler))
        err_task = asyncio.ensure_future(_read_capped(proc.stderr, STDERR_CAP_BYTES))
        try:
            async with asyncio.timeout(timeout):
                # shield: on timeout the readers must keep draining, or the pipes never close and wait() hangs
                stdout, truncated = await asyncio.shield(out_task)
                await proc.wait()
        except TimeoutError:
            _kill(proc)
            await proc.wait()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(out_task, 2.0)
            return WorkerOutcome(
                "error",
                token,
                error_code="cap.timeout",
                error_message=f"no result within {timeout:g}s",
                duration_ms=int((time.monotonic() - t0) * 1000),
                stderr_tail=await _tail(err_task),
            )
        finally:
            with contextlib.suppress(BrokenPipeError, ConnectionResetError, OSError):
                proc.stdin.close()
        stderr_tail = await _tail(err_task)
        outcome = _parse(stdout, token)
        outcome.truncated = truncated
        outcome.duration_ms = int((time.monotonic() - t0) * 1000)
        outcome.stderr_tail = stderr_tail
        if truncated:
            outcome.status, outcome.error_code = "error", "cap.failed"
            outcome.error_message = f"output exceeded {output_cap} bytes; truncated and killed"
            outcome.output = None
        return outcome
    finally:
        profile_path.unlink(missing_ok=True)
        shutil.rmtree(worker_tmp, ignore_errors=True)


async def _pump_stdout(
    proc: asyncio.subprocess.Process,
    token: str,
    output_cap: int,
    service_handler: Callable[[str, dict], Any] | None,
) -> tuple[bytes, bool]:
    """Read worker stdout line by line so service requests can be mediated while the worker still runs.

    Bytes are capped exactly as the previous bulk reader: overflow kills the worker once, then we drain to EOF.
    """
    lines: list[bytes] = []
    total = 0
    truncated = False
    buf = b""

    async def handle(line: bytes) -> None:
        try:
            msg = json.loads(line)
        except ValueError:
            return
        if isinstance(msg, dict) and msg.get("type") == "service_request":
            await _mediate(proc, token, msg, service_handler)

    while True:
        # chunk reads, not readline: a worker flooding without newlines must hit the byte cap
        # just the same — readline would wait for a newline that never comes and never count the bytes
        chunk = await proc.stdout.read(65536)  # type: ignore[union-attr]
        if not chunk:
            break
        total += len(chunk)
        if total > output_cap:
            if not truncated:
                truncated = True
                _kill(proc)
            continue  # drain to EOF without recording, exactly like the old bulk reader
        buf += chunk
        if b"\n" in buf:
            *done, buf = buf.split(b"\n")
            for part in done:
                lines.append(part + b"\n")
                await handle(part + b"\n")
    if buf:
        lines.append(buf)
        await handle(buf)
    return b"".join(lines), truncated


async def _mediate(
    proc: asyncio.subprocess.Process,
    token: str,
    msg: dict[str, Any],
    service_handler: Callable[[str, dict], Any] | None,
) -> None:
    """Answer one worker service_request on its stdin. Forged-token frames are dropped silently:
    _parse will fail the worker on token mismatch anyway, and answering would serve the forgery."""
    response: dict[str, Any] = {"type": "service_response", "id": msg.get("id")}
    if not secrets.compare_digest(str(msg.get("token", "")), token):
        return
    service = str(msg.get("service", ""))[:120]
    payload = msg.get("payload") if isinstance(msg.get("payload"), dict) else {}
    if service_handler is None:
        response.update(ok=False, code="helper.unavailable", message="host services are not available")
    else:
        try:
            result = await service_handler(service, payload)
            response.update(ok=True, result=result)
        except KernelError as e:
            response.update(ok=False, code=e.code, message=(e.user_message or e.message)[:300])
        except Exception as e:
            response.update(ok=False, code="cap.failed", message=f"{type(e).__name__}"[:120])
    with contextlib.suppress(BrokenPipeError, ConnectionResetError, OSError):
        if proc.stdin:
            proc.stdin.write((json.dumps(response) + "\n").encode())
            await proc.stdin.drain()


async def _tail(task: asyncio.Future[tuple[bytes, bool]]) -> str:
    try:
        data, _ = await asyncio.wait_for(task, 1.0)
    except (TimeoutError, asyncio.CancelledError):
        task.cancel()
        return ""
    return data.decode("utf-8", "replace")[-2000:]


def _parse(stdout: bytes, token: str) -> WorkerOutcome:
    progress: list[str] = []
    final: dict[str, Any] | None = None
    for raw in stdout.decode("utf-8", "replace").splitlines():
        if not raw.strip():
            continue
        try:
            msg = json.loads(raw)
        except ValueError:
            return WorkerOutcome("error", token, error_code="cap.failed", error_message="non-JSON line on stdout")
        if not isinstance(msg, dict) or not secrets.compare_digest(str(msg.get("token", "")), token):
            return WorkerOutcome("error", token, error_code="cap.failed", error_message="token mismatch (CAP-010)")
        if final is not None:
            return WorkerOutcome("error", token, error_code="cap.failed", error_message="output after final line")
        if msg.get("type") == "progress":
            progress.append(str(msg.get("message", ""))[:500])
        elif msg.get("type") == "service_request":
            continue  # mediated live by the pump; nothing to record in the outcome
        elif msg.get("type") in ("result", "error"):
            final = msg
        else:
            return WorkerOutcome("error", token, error_code="cap.failed", error_message="unknown line type")
    if final is None:
        return WorkerOutcome("error", token, error_code="cap.failed", error_message="worker exited without result")
    if final["type"] == "error":
        return WorkerOutcome(
            "error",
            token,
            error_code="cap.failed",
            error_message=str(final.get("message", ""))[:500],
            user_message=final.get("user_message"),
            progress=progress,
        )
    output = final.get("output")
    if not isinstance(output, dict):
        return WorkerOutcome("error", token, error_code="cap.failed", error_message="output is not an object")
    return WorkerOutcome(
        "ok",
        token,
        output=output,
        receipt_data=final.get("receipt_data"),
        undo=final.get("undo"),
        dry_run_summary=final.get("dry_run_summary"),
        progress=progress,
    )
