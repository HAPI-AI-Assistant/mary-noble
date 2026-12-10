"""Worker-side shim, passed to the sandboxed interpreter with `-c` (never imported by the kernel at runtime).

Protocol (spec/07 §3.2): one `call` JSON line on stdin; `progress`/`service_request` lines then exactly one
`result` or `error` line on stdout. Every line carries the call token so the kernel can check it matches the
spawn (CAP-010). Service requests are answered by the kernel with `service_response` lines on stdin (CAP-011a).

`run(ctx, args)` (or undo.py's `undo(ctx, receipt_data)`, CAP-020) returns the output (validated by the kernel
against schema/output.json). Receipt data and the dry-run summary are reported through `ctx.receipt(...)` /
`ctx.dry_run_summary(...)` **[ASSUMPTION: spec/07 fixes the line format
but not how run.py hands these to the shim]**.
"""

import asyncio
import importlib.util
import json
import queue
import sys
import threading


def _emit(obj):
    sys.stdout.write(json.dumps(obj, separators=(",", ":")) + "\n")
    sys.stdout.flush()


class Context:
    def __init__(self, call):
        self.call_id = call["token"]
        self.dry_run = bool(call.get("dry_run", False))
        self.secrets = dict(call.get("secrets") or {})
        self.idempotency_key = call.get("idempotency_key")
        self._receipt = None
        self._undo = None
        self._summary = None

    def progress(self, message):
        _emit({"type": "progress", "token": self.call_id, "message": str(message)[:500]})

    def receipt(self, data, undo=None):
        self._receipt, self._undo = data, undo

    def dry_run_summary(self, text):
        self._summary = str(text)

    async def host_service(self, name, payload):
        """Ask the kernel for a declared host service (CAP-011a). Serialized: one outstanding request at a time."""
        async with _bridge.lock:
            return await _bridge.call(self, name, payload)


class _ServiceBridge:
    """stdin reader thread + response dispatch. The kernel is the only writer after the initial call line,
    so responses arrive in request order; the async lock in Context keeps exactly one outstanding request."""

    def __init__(self):
        self.responses = queue.Queue()
        self.lock = asyncio.Lock()
        self.counter = 0
        self.started = False

    def _read_loop(self):
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                self.responses.put(json.loads(line))
            except ValueError:
                continue

    def start(self):
        if not self.started:
            self.started = True
            threading.Thread(target=self._read_loop, daemon=True).start()

    async def call(self, ctx, name, payload):
        self.start()
        self.counter += 1
        srv_id = f"srv_{self.counter}"
        _emit({"type": "service_request", "token": ctx.call_id, "id": srv_id, "service": name, "payload": payload})
        loop = asyncio.get_running_loop()
        while True:
            obj = await loop.run_in_executor(None, self.responses.get)
            if not isinstance(obj, dict) or obj.get("type") != "service_response" or obj.get("id") != srv_id:
                continue  # protocol is 1:1; anything unexpected is noise, never a answer for another id
            if obj.get("ok"):
                return obj.get("result")
            detail = f"{obj.get('code') or 'error'}: {obj.get('message') or ''}"
            raise RuntimeError(f"host service {name!r} failed: {detail}"[:300])


_bridge = _ServiceBridge()


def main():
    call = json.loads(sys.stdin.readline())
    ctx = Context(call)
    try:
        spec = importlib.util.spec_from_file_location("capability_run", sys.argv[1])
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        fn = getattr(mod, "undo" if call.get("fn") == "undo" else "run")
        output = asyncio.run(fn(ctx, call["args"]))
    except Exception as e:  # report, never crash silently
        _emit(
            {
                "type": "error",
                "token": ctx.call_id,
                "code": "cap.failed",
                "message": f"{type(e).__name__}: {e}"[:500],
                "user_message": "That didn't work.",
            }
        )
        return
    line = {"type": "result", "token": ctx.call_id, "output": output}
    if ctx._receipt is not None:
        line["receipt_data"] = ctx._receipt
        if ctx._undo is not None:
            line["undo"] = ctx._undo
    if ctx._summary is not None:
        line["dry_run_summary"] = ctx._summary
    _emit(line)


main()
