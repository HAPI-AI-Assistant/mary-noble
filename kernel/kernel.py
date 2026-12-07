"""Kernel process core: wires policy, gate, approvals, audit, workers, sandbox and RPC (spec/02 §3).

Not wired yet (later work packages): supervision of children, model gateway, secrets broker, workshop, CLI.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import secrets
import socket
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from kernel import face_schemas as fs
from kernel import sandbox
from kernel.approvals import PERSONAL_PLACEHOLDER, ApprovalManager, action_payload, render_action
from kernel.audit import AuditLog
from kernel.errors import KernelError
from kernel.gate import Decision, RateLimiter, decide, standing_order_errors
from kernel.jcs import canonical, sha256_hex
from kernel.policy import Policy, load_policy
from kernel.registry import Capability, Registry
from kernel.rpc import K_CORE, KUI, Method, RpcServer
from kernel.workers import WorkerOutcome, run_worker

KERNEL_VERSION = "0.1.0"


@dataclass(frozen=True)
class KernelPaths:
    root: Path  # FACE-Kernel/
    capabilities: Path
    repo: Path
    face_data: Path
    vault: Path
    work_root: Path  # worker temp dirs; must be outside `root`

    @property
    def policy_dir(self) -> Path:
        return self.root / "policy"

    @property
    def audit_db(self) -> Path:
        return self.root / "data" / "audit.db"

    @property
    def run_dir(self) -> Path:
        return self.root / "run"

    @property
    def ui_sock(self) -> Path:
        return self.run_dir / "kernel-ui.sock"

    @property
    def ui_token(self) -> Path:
        return self.run_dir / "ui.token"

    @property
    def receipts(self) -> Path:
        return self.root / "data" / "receipts"


@dataclass
class PendingCall:
    action_id: str
    req: dict[str, Any]
    cap: Capability
    decision: Decision
    payload: dict[str, Any]
    payload_hash: str
    done: asyncio.Future[dict[str, Any]] = field(default_factory=lambda: asyncio.get_running_loop().create_future())


class Kernel:
    def __init__(
        self,
        paths: KernelPaths,
        *,
        clock: Callable[[], str] = fs.now_ts,
        monotonic: Callable[[], float] = time.monotonic,
        python_exe: str | None = None,
        run_probes: bool = True,
    ) -> None:
        self.paths = paths
        self.clock = clock
        self.python_exe = python_exe or sys.executable
        self.run_probes = run_probes
        self.limiter = RateLimiter(monotonic)
        self.safe_mode = False
        self.safe_mode_reasons: list[str] = []
        self.probe_reports: list[sandbox.ProbeReport] = []
        self._pending: dict[str, PendingCall] = {}
        self._pending_orders: dict[str, dict[str, Any]] = {}
        self._servers: list[asyncio.AbstractServer] = []
        self._core_tasks: set[asyncio.Task[None]] = set()
        self._ui_token: str | None = None
        self.rpc = RpcServer(self._methods(), ui_token=lambda: self._ui_token)

    # --- startup self-test (spec/02 §3.2; installed-tree/uchg checks arrive with P0.3/P1) ----------------------

    def _enter_safe_mode(self, reason: str) -> None:
        self.safe_mode = True
        self.safe_mode_reasons.append(reason)

    async def start(self) -> None:
        for d in (self.paths.run_dir, self.paths.policy_dir, self.paths.audit_db.parent, self.paths.receipts):
            d.mkdir(parents=True, exist_ok=True)
        os.chmod(self.paths.run_dir, 0o700)
        self.audit = AuditLog(self.paths.audit_db, clock=self.clock)
        verify = self.audit.verify()
        if not verify.ok:
            self._enter_safe_mode(f"audit chain broken at seq {verify.broken_at_seq}: {verify.reason}")
        loaded = load_policy(self.paths.policy_dir)
        self.policy: Policy = loaded.policy
        if loaded.safe_mode:
            self._enter_safe_mode("no valid policy; deny-all built-in policy active")
        self.registry = Registry.load(self.paths.capabilities)
        self.approvals = ApprovalManager(self.audit, self.clock)
        self._write_profiles()
        self._ui_token = secrets.token_hex(32)
        fd = os.open(self.paths.ui_token, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(self._ui_token)
        self.paths.ui_sock.unlink(missing_ok=True)
        server = await asyncio.start_unix_server(lambda r, w: self.rpc.serve(r, w, KUI), path=str(self.paths.ui_sock))
        os.chmod(self.paths.ui_sock, 0o600)
        self._servers.append(server)
        if self.run_probes:
            await asyncio.to_thread(self._probe)
        if self.safe_mode:
            self.audit.append(
                "system", {"event": "kernel.safe_mode", "ts": self.clock(), "reasons": self.safe_mode_reasons}
            )

    def _write_profiles(self) -> None:
        try:
            core = sandbox.core_profile(
                repo=self.paths.repo,
                face_data=self.paths.face_data,
                vault=self.paths.vault,
                face_kernel=self.paths.root,
            )
            sandbox.write_profile(self.paths.run_dir / "core.sb", core)
            probe_dir = self.paths.work_root / "probe"
            probe_dir.mkdir(parents=True, exist_ok=True)
            worker = sandbox.worker_profile(
                cap_dir=probe_dir,
                worker_tmp=probe_dir,
                face_kernel=self.paths.root,
                network=False,
                python_exe=self.python_exe,
            )
            sandbox.write_profile(self.paths.run_dir / "worker-probe.sb", worker)
        except sandbox.SandboxError as e:
            self._enter_safe_mode(f"sandbox profile generation failed: {e}")

    def _probe(self) -> None:
        """KER-013: every generated profile must deny all probes, or the kernel enters safe mode."""
        for name, path, cwd in (
            ("core.sb", self.paths.run_dir / "core.sb", None),
            ("worker.sb", self.paths.run_dir / "worker-probe.sb", self.paths.work_root / "probe"),
        ):
            if not path.exists():
                continue
            rep = sandbox.run_probe(
                name, path, kernel_dir=self.paths.root, ui_sock=self.paths.ui_sock, python_exe=self.python_exe, cwd=cwd
            )
            self.probe_reports.append(rep)
            if not rep.ok:
                self._enter_safe_mode(f"sandbox probe failed for {name}: {'; '.join(rep.failures)}")

    async def stop(self) -> None:
        for s in self._servers:
            s.close()
            with contextlib.suppress(Exception):
                await s.wait_closed()
        for t in self._core_tasks:
            t.cancel()
        for p in self._pending.values():
            if not p.done.done():
                p.done.cancel()
        self.paths.ui_sock.unlink(missing_ok=True)
        self.audit.close()

    def attach_core(self) -> socket.socket:
        """Spawn-and-pass (ARC-010): create a socketpair, serve K-CORE on one end, return the child end."""
        ours, theirs = socket.socketpair()

        async def _serve() -> None:
            reader, writer = await asyncio.open_connection(sock=ours)
            await self.rpc.serve(reader, writer, K_CORE)

        t = asyncio.create_task(_serve())
        self._core_tasks.add(t)
        t.add_done_callback(self._core_tasks.discard)
        return theirs

    # --- RPC surface ------------------------------------------------------------------------------------------

    def _methods(self) -> dict[str, Method]:
        both = frozenset({K_CORE, KUI})
        return {
            "session.hello": Method(self._hello, both),
            "health.report": Method(self._health, frozenset({K_CORE})),
            "capability.list": Method(self._cap_list, frozenset({K_CORE})),
            "capability.describe": Method(self._cap_describe, frozenset({K_CORE})),
            "capability.execute": Method(self._execute, frozenset({K_CORE}), params_schema="call_request"),
            "policy.get_effective": Method(self._policy_get, both),
            "policy.draft": Method(self._policy_draft, frozenset({K_CORE})),
            "approval.list_pending": Method(self._approval_list, frozenset({KUI})),
            "approval.respond": Method(self._approval_respond, frozenset({KUI})),  # never K-CORE (ARC-031)
            "audit.get": Method(self._audit_get, both),
            "audit.verify": Method(self._audit_verify, frozenset({KUI})),
        }

    async def _hello(self, params: Any, conn: Any) -> dict[str, Any]:
        return {
            "kernel_version": KERNEL_VERSION,
            "schema_versions": {name: 1 for name in fs.SCHEMA_NAMES},
            "channel": conn.channel,
            "safe_mode": self.safe_mode,
        }

    async def _health(self, params: Any, conn: Any) -> dict[str, Any]:
        return {"ok": True}

    async def _cap_list(self, params: Any, conn: Any) -> dict[str, Any]:
        return {
            "capabilities": [
                {
                    "id": c.id,
                    "version": c.version,
                    "risk": c.risk,
                    "summary": c.manifest["summary"],
                    "probation": c.in_probation,
                }
                for c in self.registry.all()
            ]
        }

    async def _cap_describe(self, params: Any, conn: Any) -> dict[str, Any]:
        cap = self.registry.get(params.get("id", "")) if isinstance(params, dict) else None
        if cap is None:
            raise KernelError("cap.not_found", "no such capability")
        return cap.describe()

    async def _policy_get(self, params: Any, conn: Any) -> dict[str, Any]:
        return {"policy": self.policy.effective_doc(), "deny_all": self.policy.deny_all, "safe_mode": self.safe_mode}

    async def _approval_list(self, params: Any, conn: Any) -> dict[str, Any]:
        return {"pending": self.approvals.pending()}

    async def _audit_get(self, params: Any, conn: Any) -> dict[str, Any]:
        rid = params.get("id") if isinstance(params, dict) else None
        if not isinstance(rid, str):
            raise KernelError("schema.invalid", "id required")
        return {"records": [{"seq": r.seq, "kind": r.kind, "record": r.record} for r in self.audit.get(rid)]}

    async def _audit_verify(self, params: Any, conn: Any) -> dict[str, Any]:
        return self.audit.verify().to_dict()

    # --- capability.execute -------------------------------------------------------------------------------------

    async def _execute(self, req: dict[str, Any], conn: Any) -> dict[str, Any]:
        action_id = fs.new_id("act")
        cap = self.registry.get(req["capability"])
        if self.safe_mode:
            return self._deny(
                action_id,
                req,
                cap,
                Decision(
                    "deny", "none_denied", error_code="kernel.safe_mode", reasons=tuple(self.safe_mode_reasons)[:5]
                ),
            )
        decision = decide(
            req,
            cap,
            self.policy,
            self.audit.active_standing_orders(self.clock()),
            self.limiter,
            now=self.clock(),
            so_uses=self.audit.standing_order_uses,
        )
        if decision.outcome == "deny" or cap is None:
            return self._deny(action_id, req, cap, decision)
        if decision.effective_risk != "T0" and not self.audit.integrity_ok:
            return self._deny(
                action_id,
                req,
                cap,
                Decision(
                    "deny",
                    "none_denied",
                    risk=decision.risk,
                    effective_risk=decision.effective_risk,
                    error_code="audit.integrity",
                    reasons=("audit chain broken",),
                ),
            )
        if decision.outcome == "dry_run":
            return await self._run(action_id, req, cap, decision, {"mode": "auto_t0"})
        if decision.outcome == "auto":
            approval = {"mode": decision.mode}
            if decision.standing_order:
                approval["ref"] = decision.standing_order
            return await self._run(action_id, req, cap, decision, approval)
        return await self._ask(action_id, req, cap, decision)

    def _record(
        self,
        action_id: str,
        req: dict[str, Any],
        cap: Capability | None,
        decision: Decision,
        approval: dict[str, Any],
        result: dict[str, Any],
        *,
        completion: bool,
    ) -> dict[str, Any]:
        rec: dict[str, Any] = {
            "schema_version": 1,
            "id": action_id,
            "ts": self.clock(),
            "actor": req["actor"],
            "capability": cap.ref if cap else f"{req['capability']}@0.0.0",
            "args": cap.redact(req["args"]) if cap else {},
            "why": req["why"],
            "context_refs": [c["id"] for c in req.get("context", [])],
            "taint": decision.taint,
            "risk": decision.risk or (cap.risk if cap else "T0"),
            "dry_run": bool(req.get("dry_run", False)),
            "approval": approval,
            "policy": {"version": self.policy.version, "reasons": [r[:120] for r in decision.reasons]},
            "result": result,
        }
        if decision.effective_risk:
            rec["effective_risk"] = decision.effective_risk
        if completion:
            rec["supersedes"] = action_id
        self.audit.append("action", rec)
        return rec

    def _deny(
        self,
        action_id: str,
        req: dict[str, Any],
        cap: Capability | None,
        decision: Decision,
        approval: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        code = decision.error_code or "policy.denied"
        self._record(
            action_id,
            req,
            cap,
            decision,
            approval or {"mode": "none_denied"},
            {"status": "denied", "error_code": code},
            completion=False,
        )
        err = KernelError(code, "; ".join(decision.reasons) or code, cause=action_id)
        return self._result({"status": "denied", "action_id": action_id, "error": err.to_object()})

    def _result(self, res: dict[str, Any]) -> dict[str, Any]:
        res = {"schema_version": 1, **res}
        fs.validate("call_result", res)
        return res

    async def _run(
        self, action_id: str, req: dict[str, Any], cap: Capability, decision: Decision, approval: dict[str, Any]
    ) -> dict[str, Any]:
        dry = decision.outcome == "dry_run"
        self._record(action_id, req, cap, decision, approval, {"status": "started"}, completion=False)
        out: WorkerOutcome = await run_worker(
            cap,
            args=req["args"],
            face_kernel=self.paths.root,
            run_dir=self.paths.run_dir,
            work_root=self.paths.work_root,
            dry_run=dry,
            idempotency_key=req.get("idempotency_key"),
            python_exe=self.python_exe,
        )
        if out.status == "ok" and out.output is not None:
            errs = cap.output_errors(out.output)
            if errs:
                out.status, out.error_code, out.error_message = "error", "cap.failed", "output schema: " + errs[0]
        if not dry:
            cap.record_execution(self.clock())
        result: dict[str, Any] = {"status": "ok" if out.status == "ok" else "error", "duration_ms": out.duration_ms}
        if dry and out.status == "ok":
            result["status"] = "dry_run"
        if out.error_code:
            result["error_code"] = out.error_code
        receipt = None
        if out.status == "ok" and not dry and isinstance(out.receipt_data, dict):
            receipt = self._store_receipt(cap, out)
            result["receipt"] = receipt["id"]
        reasons = decision.reasons + (("output truncated at 1 MiB",) if out.truncated else ())
        decision = Decision(**{**decision.__dict__, "reasons": reasons})
        self._record(action_id, req, cap, decision, approval, result, completion=True)
        res: dict[str, Any] = {
            "status": result["status"],
            "action_id": action_id,
            "output_labels": {"trust": cap.output_trust, "sensitivity": cap.output_sensitivity},  # DAT-030
        }
        if out.status == "ok":
            res["output"] = out.output
            if out.dry_run_summary:
                res["dry_run_summary"] = out.dry_run_summary[:1000]
            if receipt:
                res["receipt"] = receipt
        else:
            res["error"] = KernelError(
                out.error_code or "cap.failed",
                out.error_message or "worker failed",
                user_message=out.user_message,
                cause=action_id,
            ).to_object()
        return self._result(res)

    def _store_receipt(self, cap: Capability, out: WorkerOutcome) -> dict[str, Any]:
        receipt: dict[str, Any] = {
            "id": fs.new_id("rcpt"),
            "capability": cap.id,
            "version": cap.version,
            "data": out.receipt_data,
        }
        if isinstance(out.undo, dict):
            receipt["undo"] = out.undo
        if not fs.is_valid("receipt", receipt):
            receipt.pop("undo", None)
        (self.paths.receipts / f"{receipt['id']}.json").write_bytes(canonical(receipt))
        return receipt

    async def _ask(self, action_id: str, req: dict[str, Any], cap: Capability, decision: Decision) -> dict[str, Any]:
        eff = decision.effective_risk or cap.risk
        payload = action_payload(cap, req, eff)
        plain, public, facts = render_action(cap, eff)
        apr = self.approvals.create(
            kind="action",
            tier=eff,
            subject=action_id,
            payload=payload,
            policy=self.policy,
            summary_plain=plain,
            summary_public=public,
            facts=facts,
            high_attention=decision.high_attention or eff == "T2",
        )
        pending = PendingCall(action_id, req, cap, decision, payload, apr["payload_hash"])
        self._pending[apr["id"]] = pending
        res = {"status": "pending_approval", "action_id": action_id, "approval_id": apr["id"]}
        if decision.error_code == "policy.tainted_context":
            res["error"] = KernelError("policy.tainted_context", "external context: needs a human").to_object()
        if req.get("wait", "result") == "none":
            return self._result(res)
        timeout = max(0.0, self.policy.approval_expiry_s(eff))
        try:
            return await asyncio.wait_for(asyncio.shield(pending.done), timeout)
        except TimeoutError:
            return self._result(res)

    # --- approvals ---------------------------------------------------------------------------------------------

    async def _approval_respond(self, params: Any, conn: Any) -> dict[str, Any]:
        request, decision = self.approvals.respond(params)
        if request["kind"] == "action":
            return await self._decide_action(request, decision)
        if request["kind"] == "standing_order":
            return self._decide_standing_order(request, decision)
        return {"approval_id": request["id"], "decision": decision["decision"]}

    async def _decide_action(self, request: dict[str, Any], decision: dict[str, Any]) -> dict[str, Any]:
        pending = self._pending.pop(request["id"], None)
        if pending is None:
            # Decision consumed, but the call is gone (e.g. kernel restarted; re-present lands in P0.3).
            return {"approval_id": request["id"], "decision": decision["decision"], "executed": False}
        approval = {
            "mode": "human",
            "ref": request["id"],
            "by": decision.get("decided_by", decision["channel"]),
            "channel": decision["channel"],
        }
        # ARC-032 property 3: execute only the payload whose hash the human approved.
        if sha256_hex(pending.payload) != request["payload_hash"]:
            res = self._deny(
                pending.action_id,
                pending.req,
                pending.cap,
                Decision("deny", "human", error_code="approval.hash_mismatch", reasons=("stored payload changed",)),
                approval,
            )
        elif decision["decision"] != "approve":
            d = pending.decision
            res = self._deny(
                pending.action_id,
                pending.req,
                pending.cap,
                Decision(
                    "deny",
                    "human",
                    risk=d.risk,
                    effective_risk=d.effective_risk,
                    taint=d.taint,
                    error_code="approval.rejected",
                    reasons=(f"human: {decision['decision']}",),
                ),
                approval,
            )
        elif not self.audit.integrity_ok or self.safe_mode:
            code = "audit.integrity" if not self.audit.integrity_ok else "kernel.safe_mode"
            res = self._deny(
                pending.action_id,
                pending.req,
                pending.cap,
                Decision("deny", "human", error_code=code, reasons=(code,)),
                approval,
            )
        else:
            res = await self._run(pending.action_id, pending.req, pending.cap, pending.decision, approval)
        if not pending.done.done():
            pending.done.set_result(res)
        return {"approval_id": request["id"], "decision": decision["decision"], "result": res}

    # --- standing orders (created via policy.draft; always a T3 human approval, DAT-043) ------------------------

    async def _policy_draft(self, params: Any, conn: Any) -> dict[str, Any]:
        if not isinstance(params, dict) or not isinstance(params.get("standing_order"), dict):
            raise KernelError("schema.invalid", "policy.draft currently accepts {standing_order: {...}} only")
        draft = params["standing_order"]
        apr_id = fs.new_id("apr")
        order = {
            "schema_version": 1,
            "id": fs.new_id("so"),
            "created_at": self.clock(),
            "expires_at": draft.get("expires_at"),
            "rationale": draft.get("rationale", ""),
            "approval_ref": apr_id,
            "scope": draft.get("scope"),
        }
        errors = standing_order_errors(order, self.registry, now=self.clock())
        if errors:
            raise KernelError(
                "policy.denied", "; ".join(errors)[:500], user_message=errors[0][:200], details={"errors": errors}
            )
        scope = order["scope"]
        caps = ", ".join(scope["capabilities"])
        constraints = scope.get("constraints", [])
        facts = [
            {"label": "Lets me", "value": f"run {caps} without asking, up to {scope['tier_max']}", "kind": "what"},
            {"label": "Only when", "value": f"{len(constraints)} argument constraint(s) all hold", "kind": "other"},
            {"label": "Expires", "value": order["expires_at"], "kind": "expiry"},
        ]
        apr = self.approvals.create(
            kind="standing_order",
            tier="T3",
            subject=order["id"],
            payload=order,
            policy=self.policy,
            summary_plain=f"Standing order: {caps} up to {scope['tier_max']} until {order['expires_at']}",
            summary_public=f"Standing order for {caps} up to {scope['tier_max']}. Details: {PERSONAL_PLACEHOLDER}",
            facts=facts,
            approval_id=apr_id,
            high_attention=scope["tier_max"] == "T2",
        )
        self._pending_orders[apr["id"]] = order
        return {"approval_id": apr["id"], "subject": order["id"], "payload_hash": apr["payload_hash"]}

    def _decide_standing_order(self, request: dict[str, Any], decision: dict[str, Any]) -> dict[str, Any]:
        order = self._pending_orders.pop(request["id"], None)
        out = {"approval_id": request["id"], "decision": decision["decision"], "active": False}
        if order is None or decision["decision"] != "approve":
            return out
        if sha256_hex(order) != request["payload_hash"]:
            return out
        self.audit.append("standing_order", order)
        out["active"] = True
        return out
