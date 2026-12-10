"""Unit tests for calendar.move_event: validation, payload shape, dry-run. host_service stubbed.

End-to-end coverage (sandbox + kernel mediation + undo) is tests/kernel/test_service_bridge.py."""

import asyncio
import importlib.util
from pathlib import Path

import pytest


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


def test_move_payload_shape():
    ctx = Ctx({"eventkit.write": {"id": "EK-1", "moved": True, "before": {"start": "a", "end": "b"}}})
    args = {"id": "EK-1", "start": "2026-12-10T16:00:00+01:00", "end": "2026-12-10T16:30:00+01:00"}
    out = asyncio.run(_load().run(ctx, args))
    ((name, payload),) = ctx.calls
    assert name == "eventkit.write"
    assert payload["op"] == "move_event" and payload["id"] == "EK-1"
    assert out["moved"] is True
    assert ctx._receipt["before_start"] == "a" and ctx._receipt["before_end"] == "b"
    assert ctx._undo == {"available": True}


def test_end_before_start_rejected():
    ctx = Ctx({"eventkit.write": {}})
    args = {"id": "EK-1", "start": "2026-12-10T16:00:00+01:00", "end": "2026-12-10T15:00:00+01:00"}
    with pytest.raises(ValueError):
        asyncio.run(_load().run(ctx, args))
    assert ctx.calls == []
