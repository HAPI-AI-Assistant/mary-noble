"""P0.3 approval lifecycle: restart re-present (KER-T07), integrity refusal (KER-T08), public summaries (KER-T09),
notifications, undo by receipt (CAP-020) and `audit.explain`."""

from __future__ import annotations

import asyncio
import random
import shutil
import sqlite3
import string

import pytest

from kernel.rpc import RpcClient, RpcClientError
from tests.kernel.helpers import booted, grant_order, needs_sandbox, short_tmp, standing_order_draft

pytestmark = needs_sandbox
APPEND = {"folder": "Inbox", "text": "synthetic note"}


def run(coro):
    return asyncio.run(coro)


async def _next(q: asyncio.Queue, method: str, timeout: float = 5.0) -> dict:
    while True:
        msg = await asyncio.wait_for(q.get(), timeout)
        if msg["method"] == method:
            return msg["params"]


# --- KER-T07 ----------------------------------------------------------------------------------------------------


def test_ker_t07_pending_approval_survives_restart_and_still_executes():
    base = short_tmp()

    async def body():
        async with booted(base=base) as b:
            first = await b.execute("notes.fixture_append", APPEND)
            order = await b.core.call(
                "policy.draft",
                standing_order_draft(
                    ["notes.fixture_append"], constraints=[{"pointer": "/folder", "op": "eq", "value": "Inbox"}]
                ),
            )
        async with booted(base=base) as b:
            # re-presented to a fresh KUI session as notifications...
            r, w = await asyncio.open_unix_connection(str(b.paths.ui_sock))
            ui2 = RpcClient(r, w)
            await ui2.call("session.hello", {"token": b.paths.ui_token.read_text()})
            seen = {(await _next(ui2.notifications, "approval.requested"))["id"] for _ in range(2)}
            await ui2.close()
            assert seen == {first["approval_id"], order["approval_id"]}
            # ...and still executable, exactly as approved
            res = await b.approve(first["approval_id"])
            assert res["result"]["status"] == "ok"
            assert (await b.approve(order["approval_id"]))["active"] is True
            assert not list(b.paths.pending_dir.iterdir())

    try:
        run(body())
    finally:
        shutil.rmtree(base, ignore_errors=True)


def test_ker_t07_tampered_saved_call_is_not_executed_after_restart():
    base = short_tmp()

    async def body():
        async with booted(base=base) as b:
            first = await b.execute("notes.fixture_append", APPEND)
            saved = b.paths.pending_dir / f"{first['approval_id']}.json"
            saved.write_text(saved.read_text().replace("Inbox", "Elsewhere"))
        async with booted(base=base) as b:
            res = await b.approve(first["approval_id"])
            assert res.get("executed") is False and "result" not in res
            events = [r.record for r in b.kernel.audit.rows("system") if r.record["event"] == "approval.unrestorable"]
            assert events and "hash" in events[0]["reason"]
            assert b.audit_kinds(first["action_id"]) == []

    try:
        run(body())
    finally:
        shutil.rmtree(base, ignore_errors=True)


def test_ker_t07_expire_sweep_closes_waiting_call_and_notifies():
    clock = {"now": "2026-12-07T12:00:00.000Z"}

    async def body():
        async with booted(clock=lambda: clock["now"]) as b:
            call = asyncio.create_task(b.execute("notes.fixture_append", APPEND, wait="result"))
            req = await _next(b.ui.notifications, "approval.requested")
            core_view = await _next(b.core.notifications, "approval.notify")
            assert "nonce" not in core_view and "payload_hash" not in core_view  # core can never decide
            clock["now"] = "2026-12-07T12:10:00.000Z"
            assert await b.kernel.sweep() == [req["id"]]
            assert (await _next(b.ui.notifications, "approval.expired"))["approval_id"] == req["id"]
            res = await asyncio.wait_for(call, 5)
            assert res["status"] == "denied" and res["error"]["code"] == "approval.expired"
            assert await b.kernel.sweep() == []  # idempotent
            assert (await b.ui.call("approval.list_pending"))["pending"] == []

    run(body())


def test_sweep_runs_in_the_background():
    clock = {"now": "2026-12-07T12:00:00.000Z"}

    async def body():
        async with booted(clock=lambda: clock["now"], sweep_interval_s=0.05) as b:
            first = await b.execute("notes.fixture_append", APPEND)
            clock["now"] = "2026-12-07T13:00:00.000Z"
            expired = await _next(b.ui.notifications, "approval.expired")
            assert expired["approval_id"] == first["approval_id"]

    run(body())


# --- KER-T08 ----------------------------------------------------------------------------------------------------


def _tamper(db) -> int:
    """An attacker with file access rewrites the first action row; returns its seq."""
    con = sqlite3.connect(db, isolation_level=None)
    con.execute("DROP TRIGGER audit_log_no_update")
    (seq,) = con.execute("SELECT min(seq) FROM audit_log WHERE record_json LIKE '%synthetic test call%'").fetchone()
    con.execute(
        "UPDATE audit_log SET record_json = replace(record_json, 'synthetic', 'tampered') WHERE seq = ?", (seq,)
    )
    con.close()
    return seq


def test_ker_t08_tampered_row_breaks_verify_refuses_t1_reads_still_work():
    async def body():
        async with booted() as b:
            first = await b.execute("notes.fixture_append", APPEND)
            await b.approve(first["approval_id"])
            seq = _tamper(b.paths.audit_db)
            v = await b.ui.call("audit.verify")
            assert v["ok"] is False and v["broken_at_seq"] == seq
            t1 = await b.execute("notes.fixture_append", APPEND)
            assert t1["status"] == "denied" and t1["error"]["code"] == "audit.integrity"
            t0 = await b.execute("notes.fixture_net_none", {"host": "127.0.0.1", "port": 9})
            assert t0["status"] == "ok"  # T0 is read-only: still allowed
            assert (await b.ui.call("audit.explain", {"id": first["action_id"]}))["found"] is True
            assert (await b.ui.call("audit.query", {}))["records"]
            assert (await b.ui.call("kernel.status"))["audit_integrity_ok"] is False

    run(body())


def test_ker_t08_tampered_log_at_startup_means_safe_mode_but_reads_and_approver_work():
    base = short_tmp()

    async def body():
        async with booted(base=base) as b:
            first = await b.execute("notes.fixture_append", APPEND)
            await b.approve(first["approval_id"])
        _tamper(base / "FACE-Kernel" / "data" / "audit.db")
        async with booted(base=base) as b:
            st = await b.ui.call("kernel.status")
            assert st["safe_mode"] and not st["audit_integrity_ok"]
            assert (await b.execute("notes.fixture_append", APPEND))["error"]["code"] == "kernel.safe_mode"
            assert (await b.ui.call("audit.explain", {"id": first["action_id"]}))["found"] is True
            assert (await b.ui.call("approval.list_pending"))["pending"] == []  # KUI still serves (ARC-037)

    try:
        run(body())
    finally:
        shutil.rmtree(base, ignore_errors=True)


# --- KER-T09 ----------------------------------------------------------------------------------------------------


def _personal(rng: random.Random) -> str:
    return "Syn" + "".join(rng.choice(string.ascii_letters) for _ in range(10))


def test_ker_t09_summary_public_never_contains_arg_strings():
    rng = random.Random(20261207)

    async def body():
        async with booted() as b:
            checked = 0
            for _ in range(25):
                args = {"folder": _personal(rng), "text": _personal(rng) + " dentist " + _personal(rng)}
                invite = {"calendar": _personal(rng), "title": _personal(rng), "invitees": [_personal(rng)]}
                for cap, a in (
                    ("notes.fixture_append", args),
                    ("calendar.fixture_invite", invite),
                    ("notes.gen_append", args),
                ):
                    res = await b.execute(cap, a)
                    apr = await b.pending(res["approval_id"])
                    strings = [v for v in a.values() if isinstance(v, str)] + a.get("invitees", [])
                    for s in strings:
                        assert s not in apr["summary_public"], (cap, s)
                    assert "<personal: see it on the Mac>" in apr["summary_public"]
                    checked += 1
                value = _personal(rng)
                so = await b.core.call(
                    "policy.draft",
                    standing_order_draft(
                        ["notes.fixture_append"], constraints=[{"pointer": "/folder", "op": "eq", "value": value}]
                    ),
                )
                assert value not in (await b.pending(so["approval_id"]))["summary_public"]
                checked += 1
            assert checked == 100

    run(body())


# --- undo by receipt (CAP-020) -----------------------------------------------------------------------------------


def test_undo_of_t1_action_asks_then_runs_and_cannot_repeat():
    async def body():
        async with booted() as b:
            first = await b.execute("notes.fixture_append", APPEND)
            done = (await b.approve(first["approval_id"]))["result"]
            undo = await b.ui.call("capability.undo", {"action_id": first["action_id"]})
            assert undo["status"] == "pending_approval"  # same tier as the original
            apr = await b.pending(undo["approval_id"])
            assert apr["summary_plain"].startswith("Undo:")
            with pytest.raises(RpcClientError) as e:  # one undo in flight at a time
                await b.ui.call("capability.undo", {"action_id": first["action_id"]})
            assert e.value.code == "cap.undo_unavailable"
            out = (await b.approve(undo["approval_id"]))["result"]
            assert out["status"] == "ok" and out["output"] == {"deleted": done["receipt"]["data"]["note_id"]}
            rec = b.kernel.audit.get(undo["action_id"])[-1].record
            assert rec["capability"] == "notes.fixture_append.undo@1.0.0"
            assert rec["supersedes"] == first["action_id"]
            assert rec["args"] == done["receipt"]["data"]  # receipt only, never re-derived from args (DAT-034)
            with pytest.raises(RpcClientError) as e:
                await b.ui.call("capability.undo", {"action_id": first["action_id"]})
            assert e.value.code == "cap.undo_unavailable" and "already undone" in e.value.error["message"]
            ex = await b.ui.call("audit.explain", {"id": first["action_id"]})
            assert ex["undone_by"] == undo["action_id"]

    run(body())


def test_undo_refuses_actions_without_receipts():
    async def body():
        async with booted() as b:
            t0 = await b.execute("notes.fixture_net_none", {"host": "127.0.0.1", "port": 9})
            with pytest.raises(RpcClientError) as e:
                await b.ui.call("capability.undo", {"action_id": t0["action_id"]})
            assert e.value.code == "cap.undo_unavailable"
            with pytest.raises(RpcClientError) as e:
                await b.ui.call("capability.undo", {"action_id": "act_01JZZZZZZZZZZZZZZZZZZZZZZZ"})
            assert e.value.code == "cap.not_found"

    run(body())


def test_undo_still_works_in_safe_mode():
    async def body():
        async with booted() as b:
            first = await b.execute("notes.fixture_append", APPEND)
            await b.approve(first["approval_id"])
            b.kernel._enter_safe_mode("test: simulated failed self-test")
            assert (await b.execute("notes.fixture_append", APPEND))["error"]["code"] == "kernel.safe_mode"
            undo = await b.ui.call("capability.undo", {"action_id": first["action_id"]})
            assert (await b.approve(undo["approval_id"]))["result"]["status"] == "ok"

    run(body())


# --- explain ---------------------------------------------------------------------------------------------------


def test_explain_returns_record_approval_chain_and_standing_order():
    async def body():
        async with booted() as b:
            so_id = await grant_order(
                b,
                standing_order_draft(
                    ["notes.fixture_append"], constraints=[{"pointer": "/folder", "op": "eq", "value": "Inbox"}]
                ),
            )
            auto = await b.execute(
                "notes.fixture_append", APPEND, context=[{"id": "turn:7", "trust": "user", "sensitivity": "personal"}]
            )
            ex = await b.core.call("audit.explain", {"id": auto["action_id"]})
            assert [a["result"]["status"] for a in ex["actions"]] == ["started", "ok"]
            assert ex["standing_order"]["id"] == so_id and ex["context_refs"] == ["turn:7"]
            asked = await b.execute("notes.fixture_append", {**APPEND, "folder": "Work"})
            ex = await b.core.call("audit.explain", {"id": asked["action_id"]})
            assert ex["found"] and ex["actions"] == [] and ex["approvals"][0]["outcome"] is None
            assert "nonce" not in ex["approvals"][0]["request"]  # K-CORE view
            await b.ui.call(
                "approval.respond",
                b.decision(await b.pending(asked["approval_id"]), "reject", reason="not that folder"),
            )
            ex = await b.ui.call("audit.explain", {"id": asked["action_id"]})
            assert ex["approvals"][0]["outcome"]["record"]["reason"] == "not that folder"

    run(body())
