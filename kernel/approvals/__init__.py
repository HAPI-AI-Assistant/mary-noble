"""Approval manager (spec/02 §5): create, kernel-side render, persist, verify + consume decisions, expire.

Status is derived from the audit log, never mutated in place (DAT-063). Decisions are bound to the payload hash and
nonce, single-use, and expire (ARC-032/033, KER-041).
"""

from __future__ import annotations

import secrets
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from kernel import face_schemas as fs
from kernel.audit import AuditLog
from kernel.errors import KernelError
from kernel.jcs import sha256_hex
from kernel.policy import Policy
from kernel.registry import Capability

PERSONAL_PLACEHOLDER = "<personal: see it on the Mac>"
_T12_CHANNELS = ("hud", "approver", "telegram", "cli")
_T3_CHANNELS = ("approver", "telegram", "cli")  # Q18 option A: T3 never on the HUD


def ts_plus(ts: str, seconds: int) -> str:
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00")) + timedelta(seconds=seconds)
    return fs.now_ts(dt)


def channels_for(tier: str, policy: Policy) -> list[str]:
    chans = list(_T3_CHANNELS if tier == "T3" else _T12_CHANNELS)
    tg = policy.doc["telegram"]
    if not tg["enabled"] or tier not in tg["allow_tiers"]:
        chans.remove("telegram")
    return chans


def action_payload(cap: Capability, req: dict[str, Any], effective_risk: str) -> dict[str, Any]:
    """KER-040 canonical payload for kind `action`."""
    return {
        "capability": cap.id,
        "version": cap.version,
        "args": cap.redact(req.get("args", {})),
        "why": req["why"],
        "effective_risk": effective_risk,
        "dry_run": bool(req.get("dry_run", False)),
    }


def render_action(cap: Capability, effective_risk: str) -> tuple[str, str, list[dict[str, str]]]:
    """(summary_plain, summary_public, facts) from the manifest only — no model text, no argument values.

    Argument values are personal by default (KER-043); the full payload is shown on the Mac surfaces, which display
    the stored request plus the call args held by the kernel. Richer per-capability fact templates arrive with P0.3.
    """
    m = cap.manifest
    plain = f"{m['summary']} — capability {cap.id} v{cap.version}"
    public = f"{m['summary']} — capability {cap.id} v{cap.version}. Details: {PERSONAL_PLACEHOLDER}"
    if not m["reversible"]:
        undo = "not undoable — this is why it asks"
    elif cap.undo_view() is None:
        undo = "reversible in principle, but automatic undo is not implemented"
    else:
        undo = "can be undone"
    facts = [
        {"label": "What", "value": m["summary"], "kind": "what"},
        {"label": "Touches", "value": cap.id.split(".", 1)[0], "kind": "touches"},
        {"label": "Permissions", "value": ", ".join(m["permissions"]) or "none new", "kind": "permission"},
        {"label": "Network", "value": ", ".join(m["network"]) or "none", "kind": "network"},
        {"label": "Undo", "value": undo, "kind": "undo"},
        {"label": "Tier", "value": effective_risk, "kind": "other"},
    ]
    return plain[:600], public[:300], facts


class ApprovalManager:
    def __init__(self, audit: AuditLog, clock: Callable[[], str] = fs.now_ts) -> None:
        self.audit = audit
        self.clock = clock

    def create(
        self,
        *,
        kind: str,
        tier: str,
        subject: str,
        payload: Any,
        policy: Policy,
        summary_plain: str,
        summary_public: str,
        facts: list[dict[str, str]],
        approval_id: str | None = None,
        high_attention: bool = False,
        undo_hint: str | None = None,
    ) -> dict[str, Any]:
        now = self.clock()
        req: dict[str, Any] = {
            "schema_version": 1,
            "id": approval_id or fs.new_id("apr"),
            "created_at": now,
            "expires_at": ts_plus(now, policy.approval_expiry_s(tier)),
            "nonce": secrets.token_hex(16),
            "kind": kind,
            "tier": tier,
            "subject": subject,
            "payload_hash": sha256_hex(payload),
            "summary_plain": summary_plain,
            "summary_public": summary_public,
            "facts": facts,
            "channels_allowed": channels_for(tier, policy),
        }
        if high_attention:
            req["high_attention"] = True
        if undo_hint:
            req["undo_hint"] = undo_hint[:300]
        fs.validate("approval_request", req)
        self.audit.append("approval_request", req)
        return req

    def _reject(self, decision: Any, code: str, message: str, **details: Any) -> KernelError:
        """Every refused decision is audited (KER-T06), then raised."""
        approval_id = decision.get("approval_id") if isinstance(decision, dict) else None
        self.audit.append(
            "system",
            {
                "event": "approval.decision_refused",
                "ts": self.clock(),
                "approval_id": approval_id if isinstance(approval_id, str) else None,
                "channel": decision.get("channel") if isinstance(decision, dict) else None,
                "code": code,
                "reason": message,
            },
        )
        return KernelError(code, message, details={k: v for k, v in details.items() if v is not None})

    def respond(self, decision: Any) -> tuple[dict[str, Any], dict[str, Any]]:
        """Verify and consume a decision. Returns (request, decision) once the decision record is written."""
        if not fs.is_valid("approval_decision", decision):
            raise self._reject(decision, "schema.invalid", "decision does not match ApprovalDecision")
        aid = decision["approval_id"]
        request, terminal = self.audit.approval_state(aid)
        if request is None:
            raise self._reject(decision, "policy.denied", "no such approval request", approval_id=aid)
        if terminal is not None:
            raise self._reject(decision, "approval.already_decided", "approval already decided or expired")
        now = self.clock()
        if request["expires_at"] <= now:
            self._expire(request, now)
            raise self._reject(decision, "approval.expired", "approval expired before the decision arrived")
        if not secrets.compare_digest(decision["nonce"], request["nonce"]):
            raise self._reject(decision, "approval.hash_mismatch", "nonce does not match", field="nonce")
        if not secrets.compare_digest(decision["payload_hash"], request["payload_hash"]):
            raise self._reject(decision, "approval.hash_mismatch", "payload hash does not match", field="payload_hash")
        if decision["channel"] not in request["channels_allowed"]:
            raise self._reject(decision, "policy.denied", f"channel {decision['channel']} may not decide this")
        self.audit.append("approval_decision", decision)
        return request, decision

    def _expire(self, request: dict[str, Any], now: str) -> None:
        self.audit.append("approval_expired", {"approval_id": request["id"], "ts": now, "subject": request["subject"]})

    def expire_sweep(self) -> list[str]:
        now = self.clock()
        expired = []
        for r in self.audit.rows("approval_request"):
            req, terminal = self.audit.approval_state(r.id)
            if req is not None and terminal is None and req["expires_at"] <= now:
                self._expire(req, now)
                expired.append(r.id)
        return expired

    def pending(self) -> list[dict[str, Any]]:
        return self.audit.pending_approvals(self.clock())
