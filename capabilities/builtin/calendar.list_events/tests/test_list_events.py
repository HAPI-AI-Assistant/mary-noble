"""Unit tests for calendar.list_events: validation, payload shape, dry-run. host_service stubbed.

End-to-end coverage (sandbox + kernel mediation + undo) is tests/kernel/test_service_bridge.py."""

import asyncio
import importlib.util
from pathlib import Path


def _load():
    spec = importlib.util.spec_from_file_location("run", Path(__file__).resolve().parents[1] / "run.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Ctx:
    def __init__(self, replies=None, dry=False):
        self.replies = replies or {}
        self.dry_run = dry
        self.calls = []
        self._receipt = None
        self._undo = None
        self._summary = None

    async def host_service(self, name, payload):
        self.calls.append((name, payload))
        v = self.replies.get(name)
        if isinstance(v, Exception):
            raise v
        return v

    def receipt(self, data, undo=None):
        self._receipt, self._undo = data, undo

    def dry_run_summary(self, t):
        self._summary = str(t)


def test_read_payload_and_cap_at_200():
    events = [{"id": str(i), "title": str(i)} for i in range(250)]
    ctx = Ctx({"eventkit.read": {"events": events}})
    out = asyncio.run(_load().run(ctx, {"start": "2026-12-10T00:00:00+01:00", "end": "2026-12-11T00:00:00+01:00"}))
    ((name, payload),) = ctx.calls
    assert name == "eventkit.read" and payload["kind"] == "events"
    assert len(out["events"]) == 200


def test_dry_run_still_reads_but_says_so():
    ctx = Ctx({"eventkit.read": {"events": []}}, dry=True)
    asyncio.run(_load().run(ctx, {"start": "s", "end": "e"}))
    assert "would list" in ctx._summary
