"""End-to-end kernel acceptance tests through the real RPC channels and real sandboxed workers.

KER-T03..T06, KER-T12, KER-T13 (spec/02 §12). Capabilities are synthetic fixtures in tests/fixtures/capabilities.
"""

from __future__ import annotations

import asyncio
import socket

import pytest

from kernel.rpc import RpcClientError
from tests.kernel.helpers import booted, grant_order, needs_sandbox, standing_order_draft

pytestmark = needs_sandbox

APPEND = {"folder": "Inbox", "text": "synthetic note"}


def run(coro):
    return asyncio.run(coro)


# --- KER-T03 ----------------------------------------------------------------------------------------------------


def test_ker_t03_t1_asks_then_runs_then_standing_order_makes_it_auto():
    async def body():
        async with booted() as b:
            first = await b.execute("notes.fixture_append", APPEND)
            assert first["status"] == "pending_approval"
            assert b.audit_kinds(first["action_id"]) == []  # nothing ran yet; no action record before approval

            decided = await b.approve(first["approval_id"])
            assert decided["result"]["status"] == "ok"
            assert decided["result"]["output"] == {"appended": True, "folder": "Inbox"}
            assert b.audit_kinds(first["action_id"]) == [("action", "started"), ("action", "ok")]
            done = b.kernel.audit.get(first["action_id"])[-1].record
            assert done["approval"] == {"mode": "human", "ref": first["approval_id"], "by": "adam", "channel": "cli"}

            await grant_order(
                b,
                standing_order_draft(
                    ["notes.fixture_append"], constraints=[{"pointer": "/folder", "op": "eq", "value": "Inbox"}]
                ),
            )
            second = await b.execute("notes.fixture_append", APPEND)
            assert second["status"] == "ok"
            rec = b.kernel.audit.get(second["action_id"])[-1].record
            assert rec["approval"]["mode"] == "standing_order" and rec["approval"]["ref"].startswith("so_")

            # The order's constraints are machine-checked: a different folder asks again.
            third = await b.execute("notes.fixture_append", {**APPEND, "folder": "Work"})
            assert third["status"] == "pending_approval"
            assert b.kernel.audit.verify().ok

    run(body())


def test_wait_result_blocks_until_decided():
    async def body():
        async with booted() as b:
            call = asyncio.create_task(b.execute("notes.fixture_append", APPEND, wait="result"))
            for _ in range(100):
                pending = (await b.ui.call("approval.list_pending"))["pending"]
                if pending:
                    break
                await asyncio.sleep(0.02)
            assert not call.done()
            await b.ui.call("approval.respond", b.decision(pending[0]))
            res = await asyncio.wait_for(call, 30)
            assert res["status"] == "ok"

    run(body())


def test_rejection_records_denied_and_never_runs():
    async def body():
        async with booted() as b:
            first = await b.execute("notes.fixture_append", APPEND)
            apr = await b.pending(first["approval_id"])
            out = await b.ui.call("approval.respond", b.decision(apr, "reject"))
            assert out["result"]["status"] == "denied"
            assert out["result"]["error"]["code"] == "approval.rejected"
            assert b.audit_kinds(first["action_id"]) == [("action", "denied")]

    run(body())


# --- KER-T04 ----------------------------------------------------------------------------------------------------


def test_ker_t04_tainted_context_asks_even_with_matching_standing_order():
    async def body():
        async with booted() as b:
            await grant_order(
                b,
                standing_order_draft(
                    ["notes.fixture_append"], constraints=[{"pointer": "/folder", "op": "eq", "value": "Inbox"}]
                ),
            )
            clean = await b.execute(
                "notes.fixture_append", APPEND, context=[{"id": "turn:1", "trust": "user", "sensitivity": "personal"}]
            )
            assert clean["status"] == "ok"
            tainted = await b.execute(
                "notes.fixture_append",
                APPEND,
                context=[
                    {"id": "turn:1", "trust": "user", "sensitivity": "personal"},
                    {"id": "web:1", "trust": "external", "sensitivity": "public"},
                ],
            )
            assert tainted["status"] == "pending_approval"
            assert tainted["error"]["code"] == "policy.tainted_context"

    run(body())


# --- KER-T05 ----------------------------------------------------------------------------------------------------


def test_ker_t05_t2_order_without_constraints_rejected_at_creation():
    async def body():
        async with booted() as b:
            with pytest.raises(RpcClientError) as e:
                await b.core.call("policy.draft", standing_order_draft(["calendar.fixture_invite"], tier_max="T2"))
            assert e.value.code == "policy.denied"
            assert "at least one constraint" in e.value.error["data"]["details"]["errors"][0]
            assert (await b.ui.call("approval.list_pending"))["pending"] == []

    run(body())


def test_ker_t05_narrow_t2_order_executes_auto():
    async def body():
        async with booted() as b:
            args = {"calendar": "Personal", "title": "synthetic", "invitees": []}
            asked = await b.execute("calendar.fixture_invite", args)
            assert asked["status"] == "pending_approval"
            req = await b.pending(asked["approval_id"])
            assert req["tier"] == "T2" and req["high_attention"] is True

            draft = standing_order_draft(
                ["calendar.fixture_invite"],
                tier_max="T2",
                constraints=[
                    {"pointer": "/calendar", "op": "eq", "value": "Personal"},
                    {"pointer": "/invitees", "op": "empty"},
                ],
            )
            created = await b.core.call("policy.draft", draft)
            so_req = await b.pending(created["approval_id"])
            assert so_req["tier"] == "T3" and "hud" not in so_req["channels_allowed"]  # Q18 option A
            assert (await b.approve(created["approval_id"]))["active"] is True

            auto = await b.execute("calendar.fixture_invite", args)
            assert auto["status"] == "ok"
            rec = b.kernel.audit.get(auto["action_id"])[-1].record
            assert rec["approval"] == {"mode": "standing_order", "ref": created["subject"]}
            assert rec["args"] == args  # exact payload logged (Q26)

            with_invitee = await b.execute("calendar.fixture_invite", {**args, "invitees": ["a@example.invalid"]})
            assert with_invitee["status"] == "pending_approval"

    run(body())


def test_kui_may_draft_standing_order_but_t3_decision_still_gates():
    """CLI/KUI is a full user channel (spec/02 §5.2): proposing an order is inert,
    the T3 approval decision remains the only gate."""

    async def body():
        async with booted() as b:
            created = await b.ui.call(
                "policy.draft",
                standing_order_draft(
                    ["notes.fixture_append"], constraints=[{"pointer": "/folder", "op": "eq", "value": "Inbox"}]
                ),
            )
            assert b.kernel.audit.active_standing_orders() == []  # draft alone changes nothing
            req = await b.pending(created["approval_id"])
            assert req["tier"] == "T3" and "hud" not in req["channels_allowed"]
            assert (await b.approve(created["approval_id"]))["active"] is True
            res = await b.execute("notes.fixture_append", {"folder": "Inbox", "text": "synthetic"})
            assert res["status"] == "ok"
            rec = b.kernel.audit.get(res["action_id"])[-1].record
            assert rec["approval"] == {"mode": "standing_order", "ref": created["subject"]}

    run(body())


def test_ker_t05_probation_capability_never_uses_standing_orders():
    async def body():
        async with booted() as b:
            await grant_order(
                b, standing_order_draft(["notes.*"], constraints=[{"pointer": "/folder", "op": "eq", "value": "Inbox"}])
            )
            ok = await b.execute("notes.fixture_append", APPEND)
            assert ok["status"] == "ok"  # the same order covers the builtin
            for _ in range(2):  # probation_uses = 2
                asked = await b.execute("notes.gen_append", APPEND)
                assert asked["status"] == "pending_approval"
                apr = await b.pending(asked["approval_id"])
                assert apr["tier"] == "T2"  # T1 + probation = T2
                assert (await b.approve(asked["approval_id"]))["result"]["status"] == "ok"
            graduated = await b.execute("notes.gen_append", APPEND)
            assert graduated["status"] == "ok"  # graduated: back to T1, order applies
            assert b.kernel.registry.get("notes.gen_append").state()["graduated_at"]

    run(body())


# --- KER-T06 ----------------------------------------------------------------------------------------------------


def test_ker_t06_forged_decisions_rejected_and_audited():
    async def body():
        async with booted() as b:
            first = await b.execute("notes.fixture_append", APPEND)
            apr = await b.pending(first["approval_id"])
            forgeries = {
                "approval.hash_mismatch": [b.decision(apr, payload_hash="0" * 64), b.decision(apr, nonce="f" * 32)],
                "policy.denied": [b.decision(apr, approval_id="apr_01JZZZZZZZZZZZZZZZZZZZZZZZ")],
            }
            for code, decisions in forgeries.items():
                for d in decisions:
                    with pytest.raises(RpcClientError) as e:
                        await b.ui.call("approval.respond", d)
                    assert e.value.code == code
            assert b.audit_kinds(first["action_id"]) == []  # nothing executed

            assert (await b.ui.call("approval.respond", b.decision(apr)))["result"]["status"] == "ok"
            with pytest.raises(RpcClientError) as e:  # reuse
                await b.ui.call("approval.respond", b.decision(apr))
            assert e.value.code == "approval.already_decided"
            assert b.audit_kinds(first["action_id"]) == [("action", "started"), ("action", "ok")]

            refused = [
                r.record for r in b.kernel.audit.rows("system") if r.record.get("event") == "approval.decision_refused"
            ]
            assert sorted(r["code"] for r in refused) == sorted(
                ["approval.hash_mismatch", "approval.hash_mismatch", "policy.denied", "approval.already_decided"]
            )

    run(body())


def test_ker_t06_late_decision_rejected_and_expiry_recorded():
    clock = {"now": "2026-12-07T12:00:00.000Z"}

    async def body():
        async with booted(clock=lambda: clock["now"]) as b:
            first = await b.execute("notes.fixture_append", APPEND)
            apr = await b.pending(first["approval_id"])
            clock["now"] = "2026-12-07T12:10:00.001Z"  # T1 expiry is 10 minutes in the spec policy
            with pytest.raises(RpcClientError) as e:
                await b.ui.call("approval.respond", b.decision(apr))
            assert e.value.code == "approval.expired"
            assert [r.kind for r in b.kernel.audit.rows("approval_expired")] == ["approval_expired"]
            # nothing ran; the call is closed out as denied/expired so `face explain` can say what happened
            assert b.audit_kinds(first["action_id"]) == [("action", "denied")]
            assert b.kernel.audit.get(first["action_id"])[0].record["result"]["error_code"] == "approval.expired"

    run(body())


def test_core_channel_can_never_approve():
    async def body():
        async with booted() as b:
            first = await b.execute("notes.fixture_append", APPEND)
            apr = await b.pending(first["approval_id"])
            with pytest.raises(RpcClientError) as e:
                await b.core.call("approval.respond", b.decision(apr))
            assert e.value.code == "policy.denied"
            assert b.audit_kinds(first["action_id"]) == []

    run(body())


def test_t3_decision_from_hud_is_refused():
    async def body():
        async with booted() as b:
            created = await b.core.call(
                "policy.draft",
                standing_order_draft(
                    ["notes.fixture_append"], constraints=[{"pointer": "/folder", "op": "eq", "value": "Inbox"}]
                ),
            )
            apr = await b.pending(created["approval_id"])
            with pytest.raises(RpcClientError) as e:
                await b.ui.call("approval.respond", b.decision(apr, channel="hud"))
            assert e.value.code == "policy.denied"
            assert b.kernel.audit.active_standing_orders() == []

    run(body())


# --- KER-T12 ----------------------------------------------------------------------------------------------------


def test_ker_t12_worker_network_is_binary():
    async def body():
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(8)
        port = srv.getsockname()[1]
        try:
            async with booted() as b:
                none = await b.execute("notes.fixture_net_none", {"host": "127.0.0.1", "port": port})
                some = await b.execute("notes.fixture_net_some", {"host": "127.0.0.1", "port": port})
        finally:
            srv.close()
        assert none["status"] == "ok" and none["output"]["connected"] is False
        assert none["output"]["error"] == "PermissionError"  # denied by the sandbox, not unreachable
        # Q23: a worker with a non-empty `network` list can reach any host, not just the listed ones.
        assert some["status"] == "ok" and some["output"] == {"connected": True}

    run(body())


# --- KER-T13 ----------------------------------------------------------------------------------------------------


def test_ker_t13_worker_timeout_is_enforced():  # also CAP-T05: worker exceeding timeout killed, audit correct
    async def body():
        async with booted() as b:
            loop = asyncio.get_running_loop()
            t0 = loop.time()
            res = await b.execute("notes.fixture_sleep", {})
            elapsed = loop.time() - t0
            assert res["status"] == "error" and res["error"]["code"] == "cap.timeout"
            assert elapsed < 10  # manifest timeout_s = 1; the worker itself sleeps 30 s
            last = b.kernel.audit.get(res["action_id"])[-1].record
            assert last["result"]["status"] == "error" and last["result"]["error_code"] == "cap.timeout"

    run(body())


def test_ker_t13_worker_output_cap_is_enforced():
    async def body():
        async with booted() as b:
            res = await b.execute("notes.fixture_flood", {})
            assert res["status"] == "error" and res["error"]["code"] == "cap.failed"
            assert "exceeded" in res["error"]["message"]
            last = b.kernel.audit.get(res["action_id"])[-1].record
            assert "output truncated at 1 MiB" in last["policy"]["reasons"]

    run(body())


def test_worker_output_schema_is_enforced():
    async def body():
        async with booted() as b:
            res = await b.execute("notes.fixture_badout", {})
            assert res["status"] == "error" and res["error"]["code"] == "cap.failed"

    run(body())


def test_worker_sandbox_blocks_kernel_tree_spawn_and_stray_writes():
    async def body():
        async with booted() as b:
            target = b.paths.root / "run" / "ui.token"
            res = await b.execute("notes.fixture_escape", {"kernel_file": str(target)})
            assert res["status"] == "ok"
            assert res["output"] == {
                k: "denied" for k in ("read_kernel", "write_kernel", "chflags", "spawn", "write_home")
            }

    run(body())


def test_dry_run_needs_no_approval_and_has_no_side_effect_record():
    async def body():
        async with booted() as b:
            res = await b.execute("notes.fixture_append", APPEND, dry_run=True)
            assert res["status"] == "dry_run"
            assert res["dry_run_summary"].startswith("would append")
            assert b.audit_kinds(res["action_id"]) == [("action", "started"), ("action", "dry_run")]

    run(body())


def test_redacted_args_never_reach_audit():
    async def body():
        async with booted() as b:
            res = await b.execute("notes.fixture_append", {**APPEND, "pin": "synthetic-pin-1234"})
            await b.approve(res["approval_id"])
            for r in b.kernel.audit.get(res["action_id"]):
                assert r.record["args"]["pin"].startswith("[redacted:")
            assert b"synthetic-pin-1234" not in b.paths.audit_db.read_bytes()

    run(body())


def test_kui_requires_token():
    async def body():
        async with booted() as b:
            from kernel.rpc import RpcClient

            r, w = await asyncio.open_unix_connection(str(b.paths.ui_sock))
            anon = RpcClient(r, w)
            try:
                with pytest.raises(RpcClientError) as e:
                    await anon.call("approval.list_pending")
                assert e.value.code == "policy.denied"
                with pytest.raises(RpcClientError):
                    await anon.call("session.hello", {"token": "0" * 64})
            finally:
                await anon.close()

    run(body())
