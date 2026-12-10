"""Unit tests for calendar.cancel_event: payload shape, snapshot receipt, dry-run. host_service stubbed.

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


SNAPSHOT = {
    "id": "EK-9",
    "calendar": "Personal",
    "title": "Dentist",
    "start": "2026-12-11T09:00:00+01:00",
    "end": "2026-12-11T09:30:00+01:00",
    "all_day": False,
    "location": None,
    "has_invitees": True,
}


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


def test_cancel_payload_and_snapshot_receipt():
    ctx = Ctx({"eventkit.write": {"deleted": True, "snapshot": SNAPSHOT}})
    out = asyncio.run(_load().run(ctx, {"id": "EK-9"}))
    ((name, payload),) = ctx.calls
    assert name == "eventkit.write"
    assert payload == {"op": "delete_event", "id": "EK-9"}
    assert out["cancelled"] is True
    assert out["had_invitees"] is True
    assert ctx._receipt["id"] == "EK-9"
    assert ctx._receipt["snapshot"] == SNAPSHOT
    assert ctx._undo == {"available": True}


def test_cancel_helper_not_confirmed_raises():
    ctx = Ctx({"eventkit.write": {"deleted": False}})
    with pytest.raises(RuntimeError):
        asyncio.run(_load().run(ctx, {"id": "EK-9"}))


def test_cancel_dry_run_writes_nothing():
    ctx = Ctx(dry=True)
    out = asyncio.run(_load().run(ctx, {"id": "EK-9"}))
    assert ctx.calls == []
    assert out["cancelled"] is False
    assert "EK-9" in ctx._summary


def test_undo_recreates_from_snapshot():
    spec = importlib.util.spec_from_file_location(
        "undo", Path(__file__).resolve().parents[1] / "undo.py"
    )
    undo_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(undo_mod)
    ctx = Ctx({"eventkit.write": {"created": True, "id": "EK-NEW"}})
    out = asyncio.run(undo_mod.undo(ctx, {"id": "EK-9", "snapshot": SNAPSHOT}))
    ((name, payload),) = ctx.calls
    assert name == "eventkit.write"
    assert payload["op"] == "create_event"
    assert payload["title"] == "Dentist"
    assert payload["start"] == SNAPSHOT["start"]
    assert out == {"restored": True, "id": "EK-9", "new_id": "EK-NEW"}
