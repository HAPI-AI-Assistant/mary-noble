"""QUA-T06: `face` CLI round-trips (explain / undo / what-do-you-know) against a booted kernel and fixtures."""

from __future__ import annotations

import asyncio
import io
from pathlib import Path

from kernel.cli import amain
from tests.kernel.helpers import booted, needs_sandbox

VAULT = Path(__file__).resolve().parents[1] / "fixtures" / "vault"
APPEND = {"folder": "Inbox", "text": "synthetic note"}


async def face(b, *argv: str, answers: tuple[str, ...] = ()) -> tuple[int, str]:
    out, it = io.StringIO(), iter(answers)

    def confirm(q: str) -> bool:
        out.write(q + "\n")
        return next(it, "n") == "y"

    code = await amain(["--kernel-dir", str(b.paths.root), *argv], out, confirm)
    return code, out.getvalue()


@needs_sandbox
def test_qua_t06_approve_explain_undo_round_trip():
    async def body():
        async with booted() as b:
            first = await b.execute("notes.fixture_append", APPEND)
            code, out = await face(b, "approvals")
            assert code == 0 and first["approval_id"] in out and "Synthetic test capability" in out
            code, out = await face(b, "approve", first["approval_id"], answers=("n",))
            assert code == 1 and "left undecided" in out
            code, out = await face(b, "approve", first["approval_id"], "--as", "adam", answers=("y",))
            assert code == 0 and f"{first['action_id']}: ok" in out

            code, out = await face(b, "explain", first["action_id"])
            assert code == 0
            assert "approved by adam via cli" in out and "why (as given by doer): synthetic test call" in out
            assert "undo available" in out

            code, out = await face(b, "undo", first["action_id"], answers=("y",))
            assert code == 0 and "Undo:" in out
            code, out = await face(b, "explain", first["action_id"])
            assert "undone by act_" in out
            code, out = await face(b, "undo", first["action_id"])
            assert code == 1 and "cap.undo_unavailable" in out and "already undone" in out

            code, out = await face(b, "audit", "--cap", "notes.*")
            assert code == 0 and "notes.fixture_append.undo@1.0.0" in out and "notes.fixture_append@1.0.0" in out
            code, out = await face(b, "audit", "verify")
            assert code == 0 and "audit chain ok" in out
            code, out = await face(b, "status")
            assert code == 0 and "safe mode: off" in out

    asyncio.run(body())


@needs_sandbox
def test_reject_with_reason_shows_in_explain():
    async def body():
        async with booted() as b:
            first = await b.execute("notes.fixture_append", APPEND)
            code, out = await face(b, "reject", first["approval_id"], "--yes", "--reason", "wrong folder")
            assert code == 0 and "approval.rejected" in out
            code, out = await face(b, "explain", first["action_id"])
            assert "rejected by" in out and "wrong folder" in out and "approved by" not in out

    asyncio.run(body())


def test_qua_t06_what_do_you_know_reads_vault_with_provenance():
    out = io.StringIO()
    assert asyncio.run(amain(["what-do-you-know", "--vault", str(VAULT)], out)) == 0
    text = out.getvalue()
    assert "I know 2 thing(s) (1 superseded/rejected not shown)." in text
    assert "Prefers calendar events on the Personal calendar by default" in text
    assert "from user_said conv_01JEXAMPXE000000000000000B confidence 0.9 (stated directly)" in text
    assert "you confirmed" in text  # Sam Example
    assert "Used to prefer the Work calendar" not in text
    assert "! could not read memory/prefs/broken.md" in text  # honest about what it couldn't parse


def test_unbuilt_commands_say_so(tmp_path):
    out = io.StringIO()
    assert asyncio.run(amain(["--kernel-dir", str(tmp_path), "wipe"], out)) == 2
    assert "not available yet" in out.getvalue()


def test_kernel_down_is_reported(tmp_path):
    out = io.StringIO()
    assert asyncio.run(amain(["--kernel-dir", str(tmp_path), "status"], out)) == 3
    assert "not reachable" in out.getvalue()
