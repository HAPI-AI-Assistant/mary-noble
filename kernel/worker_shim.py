"""Worker-side shim, passed to the sandboxed interpreter with `-c` (never imported by the kernel at runtime).

Protocol (spec/07 §3.2): one `call` JSON line on stdin; `progress` lines then exactly one `result` or `error`
line on stdout. Every line carries the call token so the kernel can check it matches the spawn (CAP-010).

`run(ctx, args)` (or undo.py's `undo(ctx, receipt_data)`, CAP-020) returns the output (validated by the kernel
against schema/output.json). Receipt data and the dry-run summary are reported through `ctx.receipt(...)` /
`ctx.dry_run_summary(...)` **[ASSUMPTION: spec/07 fixes the line format
but not how run.py hands these to the shim]**.
"""

import asyncio
import importlib.util
import json
import sys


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
        raise RuntimeError(f"host service {name!r} is not available yet")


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
