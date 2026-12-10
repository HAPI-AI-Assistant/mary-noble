"""Unit tests for calendar.create_event: validation, payload shape, dry-run. host_service stubbed.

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


CREATE = {
    "calendar": "Personal",
    "title": "Dentist",
    "start": "2026-12-10T15:00:00+01:00",
    "end": "2026-12-10T15:30:00+01:00",
}


def test_end_before_start_rejected():
    args = dict(CREATE, end="2026-12-10T14:00:00+01:00")
    with pytest.raises(ValueError, match="end must be after start"):
        asyncio.run(_load().run(Ctx({"eventkit.write": {"id": "X", "created": True}}), args))


def test_payload_shape_and_receipt():
    ctx = Ctx({"eventkit.write": {"id": "EK-1", "created": True}})
    out = asyncio.run(_load().run(ctx, dict(CREATE, notes="n", location="loc")))
    ((name, payload),) = ctx.calls
    assert name == "eventkit.write"
    assert payload["op"] == "create_event" and payload["title"] == "Dentist"
    assert payload["notes"] == "n" and payload["location"] == "loc"
    assert out["created"] is True and out["id"] == "EK-1"
    assert ctx._receipt["id"] == "EK-1" and ctx._undo == {"available": True}


def test_dry_run_writes_nothing():
    ctx = Ctx(dry=True)
    out = asyncio.run(_load().run(ctx, CREATE))
    assert ctx.calls == [] and out["created"] is False
    assert "would create" in ctx._summary


def test_missing_event_id_is_error():
    with pytest.raises(RuntimeError, match="no event id"):
        asyncio.run(_load().run(Ctx({"eventkit.write": {"created": True}}), CREATE))
