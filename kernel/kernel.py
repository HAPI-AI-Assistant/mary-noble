"""Kernel process core: wires policy, gate, approvals, audit, workers, sandbox and RPC (spec/02 §3).

Not wired yet (later work packages): supervision of children, model gateway, workshop.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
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
from kernel.gateway import ModelGateway
from kernel.helper import HelperLink, HelperUnavailable
from kernel.jcs import canonical, sha256_hex
from kernel.policy import Policy, load_policy
from kernel.policy.matchers import glob_match
from kernel.registry import Capability, Registry
from kernel.rpc import K_CORE, KUI, Connection, Method, RpcServer
from kernel.secrets import SecretError, SecretStore, check_name, scrub
from kernel.supervision import CoreSupervisor
from kernel.workers import WorkerOutcome, run_worker

KERNEL_VERSION = "0.1.0"
_ACT_ID = re.compile(r"^act_[0-9A-HJKMNP-TV-Z]{26}$")
_QUERY_KINDS = ("action", "approval_request", "approval_decision", "approval_expired", "standing_order", "system")


def _core_view(apr: dict[str, Any]) -> dict[str, Any]:
    """What K-CORE may see of a request: display-only, no nonce/hash (it can never decide, ARC-031)."""
    return {k: v for k, v in apr.items() if k not in ("nonce", "payload_hash")}


def _write_private(path: Path, data: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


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

    @property
    def pending_dir(self) -> Path:
        """Calls awaiting a decision, so a restart can re-present and still execute them (ARC-017, KER-T07)."""
        return self.root / "data" / "pending"


@dataclass
class PendingCall:
    action_id: str
    req: dict[str, Any]
    cap: Capability
    decision: Decision
    payload: dict[str, Any]
    payload_hash: str
    undo_of: str | None = None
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
        sweep_interval_s: float = 30.0,
        verify_interval_s: float = 86400.0,
        secret_store: SecretStore | None = None,
        helper_binary: Path | None = None,
        spawn_core: bool = False,
        bus_port: int = 8000,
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
        self._bg: list[asyncio.Task[None]] = []
        self.sweep_interval_s = sweep_interval_s
        self.secret_store = secret_store  # U12: SecurityCliStore or HelperBrokerStore — Adam's choice
        self.verify_interval_s = verify_interval_s
        self.helper = HelperLink(helper_binary) if helper_binary else None
        self.helper_error: str | None = None
        self.senses_paused = False  # kernel-owned indicator truth (SEN-004)
        self.core_supervisor = (
            CoreSupervisor(self, python_exe=self.python_exe, bus_port=bus_port) if spawn_core else None
        )
        self.core_error: str | None = None
        self.rpc = RpcServer(self._methods(), ui_token=lambda: self._ui_token, on_session=self._re_present)

    # --- startup self-test (spec/02 §3.2; installed-tree/uchg checks arrive with P0.3/P1) ----------------------

    def _enter_safe_mode(self, reason: str) -> None:
        self.safe_mode = True
        self.safe_mode_reasons.append(reason)

    async def start(self) -> None:
        for d in (
            self.paths.run_dir,
            self.paths.policy_dir,
            self.paths.audit_db.parent,
            self.paths.receipts,
            self.paths.pending_dir,
        ):
            d.mkdir(parents=True, exist_ok=True)
        os.chmod(self.paths.run_dir, 0o700)
        os.chmod(self.paths.pending_dir, 0o700)
        self.audit = AuditLog(self.paths.audit_db, clock=self.clock)
        verify = self.audit.verify()
        if not verify.ok:
            self._enter_safe_mode(f"audit chain broken at seq {verify.broken_at_seq}: {verify.reason}")
        loaded = load_policy(self.paths.policy_dir)
        self.policy: Policy = loaded.policy
        if loaded.safe_mode:
            self._enter_safe_mode("no valid policy; deny-all built-in policy active")
        self.registry = Registry.load(self.paths.capabilities)
        if self.helper is not None:
            try:
                await self.helper.start(self.policy.doc.get("senses", {}))
            except (HelperUnavailable, OSError) as e:
                self.helper_error = str(e)[:300]  # senses and EventKit degrade; the kernel keeps running (05 §6)
        self.approvals = ApprovalManager(self.audit, self.clock)
        self.gateway = ModelGateway(policy=self.policy, audit=self.audit, secrets=self, clock=self.clock)
        await self.sweep()
        self._restore_pending()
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
        if self.core_supervisor is not None:
            try:
                await self.core_supervisor.start()
            except Exception as e:
                self.core_error = str(e)[:300]
                self.audit.append(
                    "system", {"event": "core.spawn_failed", "ts": self.clock(), "error": self.core_error}
                )
        self._bg.append(asyncio.create_task(self._maintenance()))

    async def _maintenance(self) -> None:
        """Expiry sweep every 30 s (spec/02 §5.4) and the periodic chain verify (KER-051)."""
        loop = asyncio.get_running_loop()
        last_verify = loop.time()
        while True:
            await asyncio.sleep(self.sweep_interval_s)
            try:
                await self.sweep()
                if loop.time() - last_verify >= self.verify_interval_s:
                    last_verify = loop.time()
                    self.audit.verify()
            except Exception as e:  # keep sweeping; the failure itself is recorded
                with contextlib.suppress(Exception):
                    self.audit.append(
                        "system", {"event": "kernel.maintenance_error", "ts": self.clock(), "error": repr(e)[:300]}
                    )

    def _write_profiles(self) -> None:
        try:
            core = sandbox.core_profile(
                repo=self.paths.repo,
                face_data=self.paths.face_data,
                vault=self.paths.vault,
                face_kernel=self.paths.root,
                python_exe=self.python_exe,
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
        for t in self._bg:
            t.cancel()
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
        if self.core_supervisor is not None:
            await self.core_supervisor.stop()
        if self.helper is not None:
            await self.helper.stop()
        self.audit.close()

    def attach_helper_read(self) -> socket.socket:
        """K-HELPER-READ child end for core (ARC-010). The kernel holds it but never reads from it."""
        if self.helper is None:
            raise KernelError("kernel.unavailable", "no helper configured")
        return self.helper.take_read_end()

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
            # KUI may propose; the T3 decision gates
            "policy.draft": Method(self._policy_draft, frozenset({K_CORE, KUI})),
            "approval.list_pending": Method(self._approval_list, frozenset({KUI})),
            "approval.respond": Method(self._approval_respond, frozenset({KUI})),  # never K-CORE (ARC-031)
            "capability.undo": Method(self._undo, both),
            "audit.query": Method(self._audit_query, both),
            "audit.get": Method(self._audit_get, both),
            "audit.explain": Method(self._audit_explain, both),
            "audit.verify": Method(self._audit_verify, frozenset({KUI})),
            "kernel.status": Method(self._status, frozenset({KUI})),
            "senses.pause": Method(self._senses_pause, frozenset({K_CORE, KUI})),  # narrowing: anyone
            "senses.resume": Method(self._senses_resume, frozenset({KUI})),  # SEN-004: resume only via KUI
            "secret.set": Method(self._secret_set, frozenset({KUI})),
            "secret.list": Method(self._secret_list, frozenset({KUI})),
            "secret.delete": Method(self._secret_delete, frozenset({KUI})),
            "model.complete": Method(self._model_complete, frozenset({K_CORE})),
            "model.stream": Method(self._model_stream, frozenset({K_CORE})),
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

    async def _audit_query(self, params: Any, conn: Any) -> dict[str, Any]:
        p = params if isinstance(params, dict) else {}
        kind = p.get("kind", "action")
        limit = p.get("limit", 50)
        if kind not in _QUERY_KINDS or not isinstance(limit, int) or not 1 <= limit <= 500:
            raise KernelError("schema.invalid", f"kind must be one of {_QUERY_KINDS}; 1 <= limit <= 500")
        since, cap = p.get("since"), p.get("capability")
        latest: dict[str, tuple[int, str, dict[str, Any]]] = {}
        for r in self.audit.rows(kind):
            first_ts = latest[r.id][1] if r.id in latest else r.ts
            latest[r.id] = (r.seq, first_ts, r.record)  # action rows collapse to their newest state
        out = []
        for _seq, first_ts, rec in sorted(latest.values(), key=lambda t: t[0], reverse=True):
            if isinstance(since, str) and first_ts < since:
                continue
            if isinstance(cap, str) and kind == "action":
                cid = rec["capability"].split("@", 1)[0]
                if not (glob_match(cap, cid) or cid == cap):
                    continue
            out.append(rec)
            if len(out) >= limit:
                break
        return {"records": out}

    async def _audit_explain(self, params: Any, conn: Any) -> dict[str, Any]:
        """`face explain`: the action, its approval chain, standing order, receipt and undo (spec/12 §3.6)."""
        aid = params.get("id") if isinstance(params, dict) else None
        if not isinstance(aid, str) or not _ACT_ID.match(aid):
            raise KernelError("schema.invalid", "id must be an act_ id")
        actions = [r.record for r in self.audit.rows("action", aid)]
        approvals = []
        for r in self.audit.rows("approval_request"):
            if r.record["subject"] == aid:
                _req, terminal = self.audit.approval_state(r.id)
                approvals.append(
                    {
                        "request": _core_view(r.record) if conn.channel == K_CORE else r.record,
                        "outcome": {"kind": terminal.kind, "record": terminal.record} if terminal else None,
                    }
                )
        found = bool(actions or approvals)
        out: dict[str, Any] = {"id": aid, "found": found, "actions": actions, "approvals": approvals}
        last = actions[-1] if actions else None
        if last is not None:
            out["context_refs"] = last.get("context_refs", [])
            if last["approval"]["mode"] == "standing_order":
                so = next((r.record for r in self.audit.rows("standing_order", last["approval"].get("ref"))), None)
                out["standing_order"] = so
            rid = last["result"].get("receipt")
            out["receipt"] = self._load_receipt(rid) if rid else None
            out["undone_by"] = self._undone_by(aid)
        # model_call rows are written by the gateway (P0.6); linking them to actions needs conv/turn
        # plumbing from core, which does not exist yet — surface empty rather than lie.
        out["model_calls"] = []
        return out

    async def _status(self, params: Any, conn: Any) -> dict[str, Any]:
        return {
            "kernel_version": KERNEL_VERSION,
            "safe_mode": self.safe_mode,
            "safe_mode_reasons": self.safe_mode_reasons,
            "audit_integrity_ok": self.audit.integrity_ok,
            "policy_version": self.policy.version,
            "policy_deny_all": self.policy.deny_all,
            "pending_approvals": len(self.approvals.pending()),
            "capabilities": len(self.registry.all()),
            "registry_errors": self.registry.errors,
            "probes": [{"profile": r.profile, "ok": r.ok, "failures": list(r.failures)} for r in self.probe_reports],
            "senses": "paused" if self.senses_paused else "on",
            "helper": await self._helper_status(),
            "core": self.core_supervisor.status() if self.core_supervisor is not None else {"state": "not_configured"},
            "core_error": self.core_error,
        }

    async def _helper_status(self) -> dict[str, Any]:
        if self.helper is None:
            return {"state": "not_configured"}
        try:
            return {"state": "up", **(await self.helper.call("helper.status"))}
        except HelperUnavailable as e:
            return {"state": "down", "error": self.helper_error or str(e)[:300]}

    async def _senses_set(self, paused: bool, conn: Any) -> dict[str, Any]:
        helper_ok = False
        if self.helper is not None:
            try:
                await self.helper.call("senses.pause" if paused else "senses.resume")
                helper_ok = True
            except HelperUnavailable:
                pass  # paused stays the recorded truth; a restarted helper is paused again before use
        self.senses_paused = paused
        event = "senses.pause" if paused else "senses.resume"
        self.audit.append("system", {"event": event, "ts": self.clock(), "channel": conn.channel})
        state = "paused" if paused else "on"
        await self.rpc.broadcast(KUI, "sense.indicator", {"senses": state})
        await self.rpc.broadcast(K_CORE, "sense.indicator", {"senses": state})
        return {"senses": state, "helper_acknowledged": helper_ok}

    async def _senses_pause(self, params: Any, conn: Any) -> dict[str, Any]:
        return await self._senses_set(True, conn)

    async def _senses_resume(self, params: Any, conn: Any) -> dict[str, Any]:
        return await self._senses_set(False, conn)

    # --- capability.execute -------------------------------------------------------------------------------------

    async def _execute(self, req: dict[str, Any], conn: Any) -> dict[str, Any]:
        action_id = fs.new_id("act")
        cap = self.registry.get(req["capability"])
        idem_key = req.get("idempotency_key")
        if cap is not None and isinstance(idem_key, str) and idem_key:
            stored = self._idempotency_lookup(cap.id, idem_key)
            if stored is not None:
                # CAP-003: replay the original result; no new side effect, so no new gate decision is needed.
                replay: dict[str, Any] = {
                    "status": "ok",
                    "action_id": stored["action_id"],
                    "idempotent_replay": True,
                    "output_labels": {"trust": cap.output_trust, "sensitivity": cap.output_sensitivity},
                }
                if stored.get("output") is not None:
                    replay["output"] = stored["output"]
                if stored.get("receipt") is not None:
                    replay["receipt"] = stored["receipt"]
                return self._result(replay)
        if self.safe_mode:
            return self._deny(
                action_id,
                req,
                cap,
                Decision(
                    "deny", "none_denied", error_code="kernel.safe_mode", reasons=tuple(self.safe_mode_reasons)[:5]
                ),
            )
        probe = None
        if cap is not None and cap.function == "run" and not req.get("dry_run"):
            probe = await self._escalation_probe(cap, req)
        decision = decide(
            req,
            cap,
            self.policy,
            self.audit.active_standing_orders(self.clock()),
            self.limiter,
            now=self.clock(),
            so_uses=self.audit.standing_order_uses,
            probe=probe,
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
        supersedes: str | None = None,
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
        if supersedes:
            rec["supersedes"] = supersedes  # an undo points at the action it undoes (spec/01 §6)
        elif completion:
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
        *,
        supersedes: str | None = None,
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
            supersedes=supersedes,
        )
        err = KernelError(code, "; ".join(decision.reasons) or code, cause=action_id)
        return self._result({"status": "denied", "action_id": action_id, "error": err.to_object()})

    def _result(self, res: dict[str, Any]) -> dict[str, Any]:
        res = {"schema_version": 1, **res}
        fs.validate("call_result", res)
        return res

    async def _run(
        self,
        action_id: str,
        req: dict[str, Any],
        cap: Capability,
        decision: Decision,
        approval: dict[str, Any],
        *,
        supersedes: str | None = None,
    ) -> dict[str, Any]:
        dry = decision.outcome == "dry_run"
        self._record(
            action_id, req, cap, decision, approval, {"status": "started"}, completion=False, supersedes=supersedes
        )
        names = list(cap.manifest.get("secrets", []))
        try:
            call_secrets = await self._fetch_secrets(names)
        except SecretError as e:
            out = WorkerOutcome(
                "error",
                token="",
                error_code="cap.failed",
                error_message=f"secret unavailable: {e}"[:300],
                user_message="I can't do that: a key it needs isn't set up (face secret set).",
            )
        else:
            out = await run_worker(
                cap,
                args=req["args"],
                face_kernel=self.paths.root,
                run_dir=self.paths.run_dir,
                work_root=self.paths.work_root,
                dry_run=dry,
                call_secrets=call_secrets,
                idempotency_key=req.get("idempotency_key"),
                python_exe=self.python_exe,
                service_handler=self._service_handler(cap),
            )
            # KER-062: a capability that echoes its key must not put it in the audit log or the reply.
            values = list(call_secrets.values())
            out.output = scrub(out.output, values)  # type: ignore[assignment]
            out.receipt_data = scrub(out.receipt_data, values)  # type: ignore[assignment]
            out.dry_run_summary = scrub(out.dry_run_summary, values)  # type: ignore[assignment]
            out.error_message = scrub(out.error_message, values)  # type: ignore[assignment]
            out.user_message = scrub(out.user_message, values)  # type: ignore[assignment]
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
        reasons = decision.reasons + tuple(f"secret {n} used" for n in names)  # the fact, never the value
        reasons += ("output truncated at 1 MiB",) if out.truncated else ()
        decision = Decision(**{**decision.__dict__, "reasons": reasons})
        self._record(action_id, req, cap, decision, approval, result, completion=True, supersedes=supersedes)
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
        key = req.get("idempotency_key")
        if isinstance(key, str) and key and not dry:
            self._idempotency_store(cap.id, key, action_id, res)
        return self._result(res)

    async def _escalation_probe(self, cap: Capability, req: dict[str, Any]) -> dict[str, Any] | None:
        """DAT-111 / CAP-T08: run the manifest-declared pre-flight read and hand the result to the gate.

        The probe is kernel-side (never worker-side) so args cannot talk their way out of an upgrade.
        Every attempt is audited as a service_call; a failed probe returns a sentinel the gate treats
        as "escalate" (fail closed).
        """
        spec = cap.manifest.get("escalation_probe") or {}
        if not spec:
            return None
        args = req.get("args") or {}
        eid = args.get(spec.get("id_arg", "id"))
        if not isinstance(eid, str) or not eid:
            return None
        if self.helper is None or not self.helper.alive or self.helper_error:
            self.audit.append(
                "service_call",
                {
                    "ts": self.clock(),
                    "capability": cap.id,
                    "service": spec.get("service"),
                    "granted": False,
                    "reason": "escalation probe: helper unavailable",
                },
            )
            return {"_probe_error": "helper unavailable"}
        payload = {"kind": spec.get("kind"), "id": eid}
        try:
            res = await self.helper.call(str(spec.get("service")), payload)
        except Exception as e:
            self.audit.append(
                "service_call",
                {
                    "ts": self.clock(),
                    "capability": cap.id,
                    "service": spec.get("service"),
                    "granted": False,
                    "reason": f"escalation probe failed: {type(e).__name__}"[:200],
                },
            )
            return {"_probe_error": type(e).__name__}
        event = res.get("event") if isinstance(res, dict) else None
        self.audit.append(
            "service_call",
            {
                "ts": self.clock(),
                "capability": cap.id,
                "service": spec.get("service"),
                "granted": True,
                "probe": True,
                "result_field": spec.get("result_field"),
                "result_value": (event or {}).get(spec.get("result_field")),
            },
        )
        return event if isinstance(event, dict) else {"_probe_error": "malformed probe response"}

    def _service_handler(self, cap: Capability) -> Any:
        """CAP-011a: mediate worker host-service requests. Only manifest-declared services are served;
        eventkit.* is routed to the helper act channel. Every mediation is audited."""

        async def handle(service: str, payload: dict[str, Any]) -> Any:
            if service not in cap.services:
                self.audit.append(
                    "service_call",
                    {
                        "ts": self.clock(),
                        "capability": cap.id,
                        "service": service,
                        "granted": False,
                        "reason": "not declared in manifest services",
                    },
                )
                raise KernelError(
                    "policy.denied",
                    f"service {service} not declared by {cap.id}",
                    user_message="That capability asked for something it did not declare, so I refused.",
                )
            if service in ("eventkit.write", "eventkit.read"):
                if self.helper is None or not self.helper.alive or self.helper_error:
                    raise KernelError(
                        "helper.unavailable",
                        "face-helper is not running",
                        user_message="The calendar helper is not running, so I can't reach EventKit.",
                    )
                self.audit.append(
                    "service_call",
                    {"ts": self.clock(), "capability": cap.id, "service": service, "granted": True},
                )
                return await self.helper.call(service, payload)
            raise KernelError(
                "cap.not_found",
                f"service {service} has no kernel route yet",
                user_message="That service isn't wired up yet.",
            )

        return handle

    def _idempotency_index(self, capability: str, key: str) -> Path:
        digest = sha256_hex({"capability": capability, "key": key})
        return self.paths.receipts / "idempotency" / f"{digest}.json"

    def _idempotency_lookup(self, capability: str, key: str) -> dict[str, Any] | None:
        """CAP-003: a repeated call with the same key replays the original stored result, never re-executes."""
        try:
            stored = json.loads(self._idempotency_index(capability, key).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if stored.get("capability") != capability or stored.get("key") != key:
            return None
        return stored

    def _idempotency_store(self, capability: str, key: str, action_id: str, res: dict[str, Any]) -> None:
        if res.get("status") != "ok":
            return  # only successful executions dedupe; failures may be retried honestly
        path = self._idempotency_index(capability, key)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "capability": capability,
            "key": key,
            "action_id": action_id,
            "output": res.get("output"),
            "receipt": res.get("receipt"),
            "stored_at": self.clock(),
        }
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(payload))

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
        _write_private(self.paths.receipts / f"{receipt['id']}.json", canonical(receipt))
        return receipt

    async def _fetch_secrets(self, names: list[str]) -> dict[str, str]:
        """Only the secrets this capability declares; a missing one fails the call (no plaintext fallback, §11)."""
        if not names:
            return {}
        if self.secret_store is None:
            raise SecretError("no Keychain broker configured")
        out = {}
        for n in names:
            v = await asyncio.to_thread(self.secret_store.get, n)
            if v is None:
                raise SecretError(f"{n} is not set")
            out[n] = v
        return out

    def _secrets(self) -> SecretStore:
        if self.secret_store is None:
            raise KernelError("kernel.unavailable", "no Keychain broker configured")
        return self.secret_store

    def _secret_event(self, event: str, name: str) -> None:
        self.audit.append("system", {"event": event, "ts": self.clock(), "name": name})

    async def _model_complete(self, params: Any, conn: Any) -> dict[str, Any]:
        return await self.gateway.complete(params, conn)

    async def _model_stream(self, params: Any, conn: Any) -> dict[str, Any]:
        return await self.gateway.stream(params, conn)

    # SecretStore protocol implementation for the gateway (KER-060 custody stays here)
    def get(self, name: str) -> str | None:
        return self._secrets().get(name)

    async def _secret_set(self, params: Any, conn: Any) -> dict[str, Any]:
        p = params if isinstance(params, dict) else {}
        try:
            name = check_name(p.get("name"))
            value = p.get("value")
            if not isinstance(value, str) or not value:
                raise SecretError("value must be a non-empty string")
            await asyncio.to_thread(self._secrets().set, name, value)
        except SecretError as e:
            raise KernelError("schema.invalid", str(e)[:300]) from e
        self._secret_event("secret.set", name)
        return {"name": name, "stored": True}

    async def _secret_list(self, params: Any, conn: Any) -> dict[str, Any]:
        try:
            return {"names": await asyncio.to_thread(self._secrets().list)}
        except SecretError as e:
            raise KernelError("kernel.unavailable", str(e)[:300]) from e

    async def _secret_delete(self, params: Any, conn: Any) -> dict[str, Any]:
        p = params if isinstance(params, dict) else {}
        try:
            name = check_name(p.get("name"))
            deleted = await asyncio.to_thread(self._secrets().delete, name)
        except SecretError as e:
            raise KernelError("schema.invalid", str(e)[:300]) from e
        if deleted:
            self._secret_event("secret.delete", name)
        return {"name": name, "deleted": deleted}

    def _load_receipt(self, receipt_id: str) -> dict[str, Any] | None:
        try:
            receipt = json.loads((self.paths.receipts / f"{receipt_id}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return receipt if fs.is_valid("receipt", receipt) else None

    # --- pending-call persistence and re-present (ARC-017, spec/02 §5.4) ----------------------------------------

    def _save_pending(self, approval_id: str, saved: dict[str, Any]) -> None:
        _write_private(self.paths.pending_dir / f"{approval_id}.json", canonical(saved))

    def _drop_pending(self, approval_id: str) -> None:
        (self.paths.pending_dir / f"{approval_id}.json").unlink(missing_ok=True)

    def _unrestorable(self, approval_id: str, reason: str) -> None:
        self.audit.append(
            "system",
            {"event": "approval.unrestorable", "ts": self.clock(), "approval_id": approval_id, "reason": reason},
        )

    def _restore_pending(self) -> None:
        """Rebuild still-valid pending calls after a restart. The saved call must hash to the approved payload."""
        live = {a["id"]: a for a in self.approvals.pending()}
        for f in sorted(self.paths.pending_dir.glob("apr_*.json")):
            if f.stem not in live:
                f.unlink(missing_ok=True)  # decided or expired while we were down
        for aid, apr in live.items():
            try:
                saved = json.loads((self.paths.pending_dir / f"{aid}.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._unrestorable(aid, "no saved call; it can be decided but nothing will run")
                continue
            if saved.get("kind") == "standing_order":
                if sha256_hex(saved["order"]) == apr["payload_hash"]:
                    self._pending_orders[aid] = saved["order"]
                else:
                    self._unrestorable(aid, "saved standing order does not match the approved hash")
                continue
            req, undo_of = saved["req"], saved.get("undo_of")
            if undo_of:
                base = self.registry.get(req["capability"].removesuffix(".undo"))
                cap = base.undo_view() if base else None
            else:
                cap = self.registry.get(req["capability"])
            d = saved["decision"]
            decision = Decision(**{**d, "reasons": tuple(d["reasons"])})
            if cap is None:
                self._unrestorable(aid, f"capability {req['capability']} is no longer loaded")
                continue
            payload = action_payload(cap, req, decision.effective_risk or cap.risk)
            if sha256_hex(payload) != apr["payload_hash"]:
                self._unrestorable(aid, "saved call does not match the approved payload hash")
                continue
            self._pending[aid] = PendingCall(
                saved["action_id"], req, cap, decision, payload, apr["payload_hash"], undo_of=undo_of
            )

    async def _re_present(self, conn: Connection) -> None:
        """Every new session (core attach, KUI hello) is re-notified of all still-valid requests."""
        for apr in self.approvals.pending():
            if conn.channel == KUI:
                await conn.notify("approval.requested", apr)
            else:
                await conn.notify("approval.notify", _core_view(apr))

    async def _announce(self, method_kui: str, method_core: str, params: dict[str, Any]) -> None:
        await self.rpc.broadcast(KUI, method_kui, params)
        await self.rpc.broadcast(K_CORE, method_core, _core_view(params))

    async def sweep(self) -> list[str]:
        """Expire overdue requests: `approval_expired` record, waiting call resolved as denied, notify."""
        expired = self.approvals.expire_sweep()
        for aid in expired:
            await self._finish_expired(aid)
        return expired

    async def _finish_expired(self, approval_id: str) -> None:
        self._drop_pending(approval_id)
        self._pending_orders.pop(approval_id, None)
        p = self._pending.pop(approval_id, None)
        if p is not None:
            d = p.decision
            res = self._deny(
                p.action_id,
                p.req,
                p.cap,
                Decision(
                    "deny",
                    "none_denied",
                    risk=d.risk,
                    effective_risk=d.effective_risk,
                    taint=d.taint,
                    error_code="approval.expired",
                    reasons=("approval expired without a decision",),
                ),
                supersedes=p.undo_of,
            )
            if not p.done.done():
                p.done.set_result(res)
        await self._announce("approval.expired", "approval.expired", {"approval_id": approval_id})

    # --- capability.undo (CAP-020: same tier as the original, by receipt only) ----------------------------------

    def _undone_by(self, action_id: str) -> str | None:
        for r in self.audit.rows("action"):
            rec = r.record
            if (
                rec.get("supersedes") == action_id
                and rec["capability"].split("@", 1)[0].endswith(".undo")
                and rec["result"]["status"] == "ok"
            ):
                return rec["id"]
        return None

    async def _undo(self, params: Any, conn: Any) -> dict[str, Any]:
        p = params if isinstance(params, dict) else {}
        aid = p.get("action_id")
        if not isinstance(aid, str) or not _ACT_ID.match(aid):
            raise KernelError("schema.invalid", "action_id must be an act_ id")

        def unavailable(why: str) -> KernelError:
            return KernelError("cap.undo_unavailable", why, user_message=f"I can't undo that: {why}.")

        records = [r.record for r in self.audit.rows("action", aid)]
        if not records:
            raise KernelError("cap.not_found", f"no action {aid}")
        done = records[-1]
        receipt_id = done["result"].get("receipt")
        if done["result"]["status"] != "ok" or not receipt_id:
            raise unavailable("it has no receipt (nothing changed, or it was never undoable)")
        if self._undone_by(aid):
            raise unavailable("it was already undone")
        if any(pc.undo_of == aid for pc in self._pending.values()):
            raise unavailable("an undo for it is already waiting for approval")
        receipt = self._load_receipt(receipt_id)
        if receipt is None:
            raise unavailable("its receipt is missing or unreadable")
        undo = receipt.get("undo") or {}
        if not undo.get("available"):
            raise unavailable("the capability said this one cannot be undone")
        if undo.get("expires_at") and undo["expires_at"] <= self.clock():
            raise unavailable("the undo window has passed")
        cap_id, _, version = done["capability"].partition("@")
        base = self.registry.get(cap_id)
        if base is None or base.version != version:
            raise unavailable(f"{done['capability']} is not loaded (the undo archive, CAP-021, is not built yet)")
        ucap = base.undo_view()
        if ucap is None:
            raise unavailable(f"{cap_id} has no undo.py")
        tier = done.get("effective_risk") or done["risk"]
        wait = p.get("wait", "none")
        req = {
            "schema_version": 1,
            "capability": ucap.id,
            "args": receipt["data"],
            "why": f"Undo {aid} ({cap_id})",
            # spec gap: Role has no value for a human-initiated (KUI) call; the approval record names the human.
            "actor": {"role": "doer"},
            "wait": wait if wait in ("none", "decision", "result") else "none",
        }
        new_id = fs.new_id("act")
        if tier != "T0" and not self.audit.integrity_ok:
            return self._deny(
                new_id,
                req,
                ucap,
                Decision(
                    "deny", "none_denied", risk=tier, error_code="audit.integrity", reasons=("audit chain broken",)
                ),
                supersedes=aid,
            )
        reasons = (f"undo by receipt {receipt_id}",)
        if tier == "T0":
            decision = Decision("auto", "auto_t0", risk=tier, effective_risk=tier, reasons=reasons)
            return await self._run(new_id, req, ucap, decision, {"mode": "auto_t0"}, supersedes=aid)
        # Standing orders never cover undo: an undo of a T1/T2 action always asks a human.
        decision = Decision("ask", "human", risk=tier, effective_risk=tier, reasons=reasons)
        return await self._ask(new_id, req, ucap, decision, undo_of=aid)

    async def _ask(
        self,
        action_id: str,
        req: dict[str, Any],
        cap: Capability,
        decision: Decision,
        *,
        undo_of: str | None = None,
    ) -> dict[str, Any]:
        eff = decision.effective_risk or cap.risk
        payload = action_payload(cap, req, eff)
        plain, public, facts = render_action(cap, eff)
        if undo_of:
            plain, public = (f"Undo: {plain}")[:600], (f"Undo: {public}")[:300]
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
        pending = PendingCall(action_id, req, cap, decision, payload, apr["payload_hash"], undo_of=undo_of)
        self._pending[apr["id"]] = pending
        self._save_pending(
            apr["id"],
            {"kind": "action", "action_id": action_id, "req": req, "decision": decision.__dict__, "undo_of": undo_of},
        )
        await self._announce("approval.requested", "approval.notify", apr)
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
        try:
            request, decision = self.approvals.respond(params)
        except KernelError as e:
            if e.code == "approval.expired":
                await self._finish_expired(params["approval_id"])
            raise
        self._drop_pending(request["id"])
        await self._announce(
            "approval.decided", "approval.decided", {"approval_id": request["id"], "decision": decision["decision"]}
        )
        if request["kind"] == "action":
            return await self._decide_action(request, decision)
        if request["kind"] == "standing_order":
            return self._decide_standing_order(request, decision)
        return {"approval_id": request["id"], "decision": decision["decision"]}

    async def _decide_action(self, request: dict[str, Any], decision: dict[str, Any]) -> dict[str, Any]:
        pending = self._pending.pop(request["id"], None)
        if pending is None:
            # Decision consumed, but the saved call could not be restored (an `approval.unrestorable` record says why).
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
                supersedes=pending.undo_of,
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
                supersedes=pending.undo_of,
            )
        elif not self.audit.integrity_ok or (self.safe_mode and pending.undo_of is None):
            code = "audit.integrity" if not self.audit.integrity_ok else "kernel.safe_mode"
            res = self._deny(
                pending.action_id,
                pending.req,
                pending.cap,
                Decision("deny", "human", error_code=code, reasons=(code,)),
                approval,
                supersedes=pending.undo_of,
            )
        else:
            res = await self._run(
                pending.action_id, pending.req, pending.cap, pending.decision, approval, supersedes=pending.undo_of
            )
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
        self._save_pending(apr["id"], {"kind": "standing_order", "order": order})
        await self._announce("approval.requested", "approval.notify", apr)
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
