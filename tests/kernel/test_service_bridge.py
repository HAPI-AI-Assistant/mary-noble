"""P1.2 service bridge (CAP-011a) + calendar.* through the real kernel path with a fake helper.

The fake helper is an in-memory EventKit twin speaking the real framed protocol over inherited
socketpair fds — the kernel cannot tell it apart from the Swift binary. Hermetic: no TCC, no real calendar.
"""

import asyncio
import shlex
import shutil
import sys
import tempfile
from pathlib import Path

from tests.kernel.helpers import booted, grant_order, needs_sandbox, standing_order_draft

REPO_CAPS = Path(__file__).resolve().parents[2] / "capabilities"
FAKE_HELPER = Path(__file__).resolve().parents[1] / "fixtures" / "fake_helper.py"


def real_cap_base() -> Path:
    base = Path(tempfile.mkdtemp(prefix="mn", dir="/tmp")).resolve()
    shutil.copytree(REPO_CAPS, base / "capabilities")
    return base


def fake_helper_binary(base: Path) -> Path:
    wrapper = base / "fake-helper"
    # both paths can contain spaces ("Mary Noble") — shell-quote them or exec splits the command
    wrapper.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(FAKE_HELPER))} "$@"\n')
    wrapper.chmod(0o755)
    return wrapper


CREATE_ARGS = {
    "calendar": "Personal",
    "title": "Dentist",
    "start": "2026-12-10T15:00:00+01:00",
    "end": "2026-12-10T15:30:00+01:00",
}


def boot_extra(base: Path) -> dict:
    return {"helper_binary": fake_helper_binary(base)}


@needs_sandbox
def test_create_event_roundtrip_through_service_bridge():
    """create → receipt → undo deletes; all worker EventKit access mediated by the kernel (CAP-T02 kernel half)."""

    async def body():
        base = real_cap_base()
        async with booted(base=base, **boot_extra(base)) as b:
            first = await b.execute("calendar.create_event", CREATE_ARGS, wait="none")
            assert first["status"] == "pending_approval", "T1 create must ask without a standing order"
            decision = await b.approve(first["approval_id"])
            result = decision["result"]
            assert result["status"] == "ok", result.get("error")
            out = result["output"]
            assert out["created"] is True and out["id"].startswith("EK-FAKE-")
            assert result["receipt"]["undo"]["available"] is True

            listed = await b.execute(
                "calendar.list_events",
                {"start": "2026-12-10T00:00:00+01:00", "end": "2026-12-11T00:00:00+01:00"},
                wait="result",
            )
            assert listed["status"] == "ok"
            assert [e["title"] for e in listed["output"]["events"]] == ["Dentist"]

            undone = await b.core.call("capability.undo", {"action_id": result["action_id"]})
            if undone["status"] == "pending_approval":
                undone = (await b.approve(undone["approval_id"]))["result"]
            assert undone["status"] == "ok"

            after = await b.execute(
                "calendar.list_events",
                {"start": "2026-12-10T00:00:00+01:00", "end": "2026-12-11T00:00:00+01:00"},
                wait="result",
            )
            assert after["output"]["events"] == []

    asyncio.run(body())


@needs_sandbox
def test_undeclared_service_request_is_refused_and_audited():
    """A worker asking for a service its manifest does not declare gets policy.denied (CAP-011a)."""

    async def body():
        base = real_cap_base()
        # shell.echo declares no services; abuse it by monkeying args is impossible — instead use a fixture
        # that genuinely calls host_service without declaring it.
        fixture_src = Path(__file__).resolve().parents[1] / "fixtures" / "capabilities"
        shutil.copytree(fixture_src, base / "capabilities", dirs_exist_ok=True)
        async with booted(base=base, **boot_extra(base)) as b:
            res = await b.execute("notes.fixture_service_abuse", {}, wait="result")
            assert res["status"] == "error"
            rows = [r for r in b.kernel.audit.rows("service_call") if r.record.get("granted") is False]
            assert rows, "undeclared service request must be audited"

    asyncio.run(body())


@needs_sandbox
def test_idempotency_replays_without_reexecuting():
    """CAP-T03: same idempotency key twice ⇒ exactly one event exists; the second call is a replay."""

    async def body():
        base = real_cap_base()
        async with booted(base=base, **boot_extra(base)) as b:
            key = "test-idem-001"
            first = await b.execute("calendar.create_event", CREATE_ARGS, idempotency_key=key, wait="none")
            assert first["status"] == "pending_approval"
            result = (await b.approve(first["approval_id"]))["result"]
            assert result["status"] == "ok"

            second = await b.execute("calendar.create_event", CREATE_ARGS, idempotency_key=key, wait="result")
            assert second["status"] == "ok"
            assert second.get("idempotent_replay") is True
            assert second["action_id"] == result["action_id"], "replay returns the original action"

            listed = await b.execute(
                "calendar.list_events",
                {"start": "2026-12-10T00:00:00+01:00", "end": "2026-12-11T00:00:00+01:00"},
                wait="result",
            )
            assert len(listed["output"]["events"]) == 1, "one event only — the retry never re-executed"

    asyncio.run(body())


@needs_sandbox
def test_create_event_dry_run_writes_nothing():
    async def body():
        base = real_cap_base()
        async with booted(base=base, **boot_extra(base)) as b:
            res = await b.execute("calendar.create_event", CREATE_ARGS, dry_run=True, wait="result")
            assert res["status"] == "dry_run"
            assert "would create" in res["dry_run_summary"]
            listed = await b.execute(
                "calendar.list_events",
                {"start": "2026-12-10T00:00:00+01:00", "end": "2026-12-11T00:00:00+01:00"},
                wait="result",
            )
            assert listed["output"]["events"] == []

    asyncio.run(body())


@needs_sandbox
def test_move_event_undo_restores_original_times():
    async def body():
        base = real_cap_base()
        async with booted(base=base, **boot_extra(base)) as b:
            first = await b.execute("calendar.create_event", CREATE_ARGS, wait="none")
            created = (await b.approve(first["approval_id"]))["result"]
            eid = created["output"]["id"]

            move_args = {"id": eid, "start": "2026-12-11T10:00:00+01:00", "end": "2026-12-11T10:30:00+01:00"}
            mv = await b.execute("calendar.move_event", move_args, wait="none")
            assert mv["status"] == "pending_approval"
            moved = (await b.approve(mv["approval_id"]))["result"]
            assert moved["status"] == "ok"

            undone = await b.core.call("capability.undo", {"action_id": moved["action_id"]})
            if undone["status"] == "pending_approval":
                undone = (await b.approve(undone["approval_id"]))["result"]
            assert undone["status"] == "ok"

            listed = await b.execute(
                "calendar.list_events",
                {"start": "2026-12-09T00:00:00+01:00", "end": "2026-12-12T00:00:00+01:00"},
                wait="result",
            )
            (ev,) = listed["output"]["events"]
            assert ev["start"] == CREATE_ARGS["start"], "undo moved the event back to the original start"

    asyncio.run(body())


@needs_sandbox
def test_cancel_event_roundtrip_with_snapshot_undo():
    """cancel → event gone → undo recreates it with identical fields (CAP-T02 cancel half)."""

    async def body():
        base = real_cap_base()
        async with booted(base=base, **boot_extra(base)) as b:
            first = await b.execute("calendar.create_event", CREATE_ARGS, wait="none")
            result = (await b.approve(first["approval_id"]))["result"]
            event_id = result["output"]["id"]

            cancel = await b.execute("calendar.cancel_event", {"id": event_id}, wait="none")
            assert cancel["status"] == "pending_approval"
            cres = (await b.approve(cancel["approval_id"]))["result"]
            assert cres["status"] == "ok", cres.get("error")
            assert cres["output"]["cancelled"] is True
            assert cres["receipt"]["undo"]["available"] is True

            gone = await b.execute(
                "calendar.list_events",
                {"start": "2026-12-10T00:00:00+01:00", "end": "2026-12-11T00:00:00+01:00"},
                wait="result",
            )
            assert gone["output"]["events"] == [], "cancelled event must be gone"

            undone = await b.core.call("capability.undo", {"action_id": cres["action_id"]})
            if undone["status"] == "pending_approval":
                undone = (await b.approve(undone["approval_id"]))["result"]
            assert undone["status"] == "ok", undone.get("error")

            back = await b.execute(
                "calendar.list_events",
                {"start": "2026-12-10T00:00:00+01:00", "end": "2026-12-11T00:00:00+01:00"},
                wait="result",
            )
            events = back["output"]["events"]
            assert len(events) == 1, "undo must recreate the event"
            assert events[0]["title"] == "Dentist" and events[0]["start"] == CREATE_ARGS["start"]

    asyncio.run(body())


@needs_sandbox
def test_cap_t08_cancel_with_invitees_escalates_to_t2():
    """CAP-T08: the kernel's escalation probe sees has_invitees ⇒ T2 ask, even under a T1 standing order."""

    async def body():
        base = real_cap_base()
        async with booted(base=base, **boot_extra(base)) as b:
            # A T1 standing order that would auto-run every calendar.cancel_event.
            await grant_order(
                b,
                standing_order_draft(
                    ["calendar.cancel_event"],
                    constraints=[{"pointer": "/id", "op": "prefix", "value": "EK-FAKE"}],
                ),
            )
            assert b.kernel.helper is not None
            seed = {
                "op": "create_event",
                "calendar": "Personal",
                "start": "2026-12-10T09:00:00+01:00",
                "end": "2026-12-10T09:30:00+01:00",
            }
            plain = await b.kernel.helper.call("eventkit.write", {**seed, "title": "Plain sync"})
            invited = await b.kernel.helper.call(
                "eventkit.write", {**seed, "title": "Invitee sync", "has_invitees": True}
            )

            # No invitees ⇒ the standing order still auto-runs (probe does not over-fire).
            ok = await b.execute("calendar.cancel_event", {"id": plain["id"]}, wait="result")
            assert ok["status"] == "ok", ok.get("error")
            assert ok["output"]["cancelled"] is True

            # Invitees ⇒ effective tier T2: pending approval, not auto.
            pend = await b.execute("calendar.cancel_event", {"id": invited["id"]}, wait="none")
            assert pend["status"] == "pending_approval"
            apr = await b.pending(pend["approval_id"])
            assert apr["tier"] == "T2", f"expected T2 ask, got {apr['tier']}"
            decided = await b.approve(pend["approval_id"])
            assert decided["result"]["status"] == "ok"
            assert decided["result"]["output"]["had_invitees"] is True

            probes = [
                r.record
                for r in b.kernel.audit.rows("service_call")
                if r.record.get("probe") is True and r.record.get("capability") == "calendar.cancel_event"
            ]
            assert len(probes) == 2, "both cancels must have been probed before the gate"
            assert any(p.get("result_value") is True for p in probes)

    asyncio.run(body())
