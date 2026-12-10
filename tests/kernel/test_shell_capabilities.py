"""P0.11 builtin shell capabilities through the real sandboxed worker path."""

import shutil
import tempfile
from pathlib import Path

from kernel.registry import Registry
from tests.kernel.helpers import booted, needs_sandbox

REPO_CAPS = Path(__file__).resolve().parents[2] / "capabilities"


def real_cap_base() -> Path:
    base = Path(tempfile.mkdtemp(prefix="mn", dir="/tmp")).resolve()
    shutil.copytree(REPO_CAPS, base / "capabilities")
    return base


def test_cap_t01_builtin_manifests_validate_and_tests_exist():
    reg = Registry.load(REPO_CAPS)
    assert reg.errors == []
    assert {c.id for c in reg.all()} == {
        "shell.echo",
        "shell.hud",
        "shell.panel",
        "calendar.create_event",
        "calendar.list_events",
        "calendar.move_event",
        "calendar.cancel_event",
    }
    for cap in reg.all():
        assert (cap.root / "tests").is_dir(), f"{cap.id}: builtin capability tests missing (CAP-T01)"
        assert list((cap.root / "tests").glob("test_*.py")), f"{cap.id}: empty test folder (CAP-T01)"


@needs_sandbox
def test_shell_echo_executes_in_sandbox():
    async def body():
        async with booted(base=real_cap_base()) as b:
            res = await b.execute("shell.echo", {"text": "kernel path hello"}, wait="result")
            assert res["status"] == "ok"
            assert res["output"] == {"echo": "kernel path hello"}
            assert b.audit_kinds(res["action_id"]) == [("action", "started"), ("action", "ok")]

    import asyncio

    asyncio.run(body())


@needs_sandbox
def test_shell_hud_t1_asks_then_approval_executes_canonical_output():
    async def body():
        async with booted(base=real_cap_base()) as b:
            first = await b.execute("shell.hud", {"action": "close_hud", "reason": "test"}, wait="none")
            assert first["status"] == "pending_approval", "no standing order exists ⇒ T1 must ask"
            apr = await b.pending(first["approval_id"])
            assert apr["tier"] == "T1"
            undo_fact = next(f for f in apr["facts"] if f["kind"] == "undo")
            assert undo_fact["value"] == "reversible in principle, but automatic undo is not implemented"
            decision = await b.approve(first["approval_id"])
            result = decision["result"]
            assert result["status"] == "ok"
            assert result["output"]["command"] == {"action": "hide", "reason": "test"}
            assert b.audit_kinds(result["action_id"]) == [("action", "started"), ("action", "ok")]

    import asyncio

    asyncio.run(body())


@needs_sandbox
def test_cap_t04_shell_hud_dry_run_needs_no_approval_and_reports_summary():
    async def body():
        async with booted(base=real_cap_base()) as b:
            res = await b.execute(
                "shell.hud", {"action": "move", "preset": "bottom-right"}, dry_run=True, wait="result"
            )
            assert res["status"] == "dry_run"
            assert "would emit validated HUD command" in res["dry_run_summary"]
            assert res["output"]["command"] == {"action": "move", "preset": "bottom_right"}
            assert b.audit_kinds(res["action_id"]) == [("action", "started"), ("action", "dry_run")]

    import asyncio

    asyncio.run(body())
