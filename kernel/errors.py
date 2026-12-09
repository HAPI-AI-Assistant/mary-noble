"""Kernel error model (spec/00 §10.3). Codes are a closed set; additions go through spec/00."""

from __future__ import annotations

from typing import Any

CODES = frozenset(
    {
        "policy.denied",
        "policy.needs_approval",
        "policy.tainted_context",
        "policy.rate_limited",
        "policy.standing_order_expired",
        "policy.budget_exceeded",
        "approval.rejected",
        "approval.expired",
        "approval.hash_mismatch",
        "approval.already_decided",
        "cap.not_found",
        "cap.schema_invalid",
        "cap.timeout",
        "cap.failed",
        "cap.probation",
        "cap.undo_unavailable",
        "sandbox.violation",
        "sandbox.spawn_failed",
        "model.unavailable",
        "model.sensitivity_blocked",
        "model.budget_exceeded",
        "model.invalid_output",
        "model.route_unknown",
        "model.error",
        "schema.invalid",
        "kernel.unavailable",
        "kernel.safe_mode",
        "core.busy",
        "helper.unavailable",
        "tcc.denied",
        "audit.integrity",
    }
)

# ARC-041: user_message is the only error text the Talker may speak. Defaults are plain and short.
_USER_MESSAGES = {
    "policy.denied": "I'm not allowed to do that.",
    "policy.needs_approval": "I need your OK before I do that.",
    "policy.tainted_context": "That came from outside content, so I need your OK first.",
    "policy.rate_limited": "I've done that a lot just now, so I'm holding off.",
    "approval.rejected": "Okay, I won't do that.",
    "approval.expired": "That request timed out, so I didn't do it.",
    "approval.hash_mismatch": "That approval didn't match what I asked for, so I ignored it.",
    "approval.already_decided": "That was already decided.",
    "cap.timeout": "That took too long, so I stopped it.",
    "cap.failed": "That didn't work.",
    "schema.invalid": "Something in that request wasn't valid.",
    "kernel.safe_mode": "I'm in safe mode, so I can't do that right now.",
    "audit.integrity": "My action log failed its integrity check, so I've stopped making changes.",
    "sandbox.spawn_failed": "I couldn't start that safely.",
    "model.sensitivity_blocked": "That is personal content, and this cloud route is not opted in for it.",
    "model.budget_exceeded": "That model call would exceed the monthly budget, so I stopped before sending it.",
}


class KernelError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        user_message: str | None = None,
        details: dict[str, Any] | None = None,
        cause: str | None = None,
    ) -> None:
        if code not in CODES:
            raise ValueError(f"unknown error code {code!r} (closed set, spec/00 §10.3)")
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.retryable = retryable
        self.user_message = user_message or _USER_MESSAGES.get(code, "Something went wrong.")
        self.details = details or {}
        self.cause = cause

    def to_object(self) -> dict[str, Any]:
        """Serialize as `common.json#/$defs/ErrorObject`."""
        obj: dict[str, Any] = {
            "code": self.code,
            "message": self.message[:500],
            "retryable": self.retryable,
            "user_message": self.user_message,
        }
        if self.details:
            obj["details"] = self.details
        if self.cause:
            obj["cause"] = self.cause
        return obj
