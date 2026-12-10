"""Decision gate: the normative decision procedure of spec/01 §7.1, rate limiting (§4.3) and probation (§4.4).

The gate decides from structure only (tier, labels, constraints, hashes) — never from the meaning of a payload.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal

from kernel import face_schemas as fs
from kernel.policy import Policy, tier_rank
from kernel.policy.matchers import all_constraints_match, glob_match, is_valid_glob
from kernel.registry import Capability, Registry

Outcome = Literal["deny", "auto", "ask", "dry_run"]
MAX_ORDER_LIFETIME = timedelta(days=90)  # DAT-041 [ASSUMPTION in spec]


@dataclass(frozen=True)
class Decision:
    outcome: Outcome
    mode: str  # ActionRecord.approval.mode: auto_t0 | standing_order | human | none_denied
    risk: str | None = None
    effective_risk: str | None = None
    taint: bool = False
    probation: bool = False
    error_code: str | None = None
    standing_order: str | None = None
    high_attention: bool = False
    reasons: tuple[str, ...] = field(default=())


class RateLimiter:
    """In-memory token buckets keyed `capability:<id>` / `so:<id>`; not persisted (spec/02 §4.3)."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self._buckets: dict[str, tuple[float, float]] = {}

    def _level(self, key: str, max_: int, per_s: int, now: float) -> float:
        tokens, last = self._buckets.get(key, (float(max_), now))
        return min(float(max_), tokens + (now - last) * max_ / per_s)

    def try_consume(self, limits: dict[str, dict[str, int]]) -> list[str]:
        """All-or-nothing: consume one token from every bucket, or none. Returns the keys that were exhausted."""
        now = self.clock()
        levels = {k: self._level(k, lim["max"], lim["per_s"], now) for k, lim in limits.items()}
        exhausted = [k for k, lvl in levels.items() if lvl < 1.0]
        if not exhausted:
            for k, lvl in levels.items():
                self._buckets[k] = (lvl - 1.0, now)
        return exhausted


def _deny(code: str, reason: str, **kw: Any) -> Decision:
    return Decision("deny", "none_denied", error_code=code, reasons=(reason,), **kw)


def is_tainted(req: dict[str, Any]) -> bool:
    """DAT-030: the core labels context; any `external` item taints the call."""
    return any(item.get("trust") == "external" for item in req.get("context", []))


_HUD_QUIT_TOKENS = {"quit", "quit_app", "exit", "exit_app"}


def is_shell_hud_quit(cap: Capability, args: dict[str, Any]) -> bool:
    """spec/07 §4.1: shell.hud quit is never auto-approved, even by a standing order."""
    if cap.id != "shell.hud":
        return False
    action = args.get("action")
    if not isinstance(action, str):
        return False
    token = action.strip().lower().replace("-", "_").replace(" ", "_")
    return token in _HUD_QUIT_TOKENS


def order_matches(order: dict[str, Any], cap: Capability, args: dict[str, Any], tier: str, now: str, uses: int) -> bool:
    scope = order.get("scope", {})
    if order.get("revoked_at") or order.get("expires_at", "") <= now:
        return False
    if tier_rank(tier) > tier_rank(scope.get("tier_max", "T0")):
        return False
    if tier == "T2" and (scope.get("tier_max") != "T2" or not scope.get("constraints")):
        return False  # DAT-040, re-checked at use, not only at creation
    if not scope.get("constraints") and cap.risk != "T0":
        return False  # DAT-042, re-checked at use
    if "uses_limit" in scope and uses >= scope["uses_limit"]:
        return False
    if not any(glob_match(g, cap.id) for g in scope.get("capabilities", [])):
        return False
    return all_constraints_match(scope.get("constraints", []), args)


def decide(
    req: dict[str, Any],
    cap: Capability | None,
    policy: Policy,
    orders: list[dict[str, Any]],
    limiter: RateLimiter,
    *,
    now: str,
    so_uses: Callable[[str], int] = lambda _so: 0,
    probe: dict[str, Any] | None = None,
) -> Decision:
    # Step 1: capability exists and is active; domain enabled; risk <= domain.max_tier.
    if cap is None:
        return _deny("policy.denied", f"capability {req.get('capability')!r} is not installed")
    domain = policy.domain_for(cap.id)
    if domain is None:
        return _deny("policy.denied", f"no policy domain covers {cap.id}", risk=cap.risk)
    if not domain["enabled"]:
        return _deny("policy.denied", f"domain {domain['name']} is disabled", risk=cap.risk)
    if tier_rank(cap.risk) > tier_rank(domain["max_tier"]):
        reason = f"{cap.risk} exceeds domain {domain['name']} max {domain['max_tier']}"
        return _deny("policy.denied", reason, risk=cap.risk)

    # Step 2: args validate against schema/input.json.
    args = req.get("args", {})
    errs = cap.input_errors(args)
    if errs:
        return _deny("schema.invalid", "; ".join(errs)[:120], risk=cap.risk)

    # Step 4 (computed early because steps 3 and 8/10 depend on it): probation raises the tier by one, capped at T2.
    probation = cap.in_probation
    eff = cap.risk
    if probation:
        eff = ("T0", "T1", "T2")[min(tier_rank(cap.risk) + 1, 2)]
    # DAT-111 / CAP-T08: a manifest-declared escalation probe can raise the effective tier
    # (e.g. cancel of an event that has invitees ⇒ T2). A failed probe escalates too (fail closed).
    probe_reason = ""
    pspec = cap.manifest.get("escalation_probe") or {}
    if probe is not None and pspec:
        field = pspec.get("result_field")
        want = pspec.get("equals", True)
        matched = "_probe_error" in probe or (field is not None and probe.get(field) == want)
        target = pspec.get("to_tier", "T3")
        if matched and tier_rank(target) > tier_rank(eff):
            probe_reason = f"escalation probe: {field or 'probe failed'} ⇒ {target}"
            eff = target
    taint = is_tainted(req)
    base = {"risk": cap.risk, "effective_risk": eff, "taint": taint, "probation": probation}

    # Candidate standing order (steps 8/10). Probation capabilities never use orders; neither do capabilities that
    # cannot dry-run (DAT-026), nor tainted calls (step 7).
    order = None
    mode = policy.tier_mode(eff)
    orders_apply = (eff == "T1" and mode in ("standing_order", "auto")) or (eff == "T2" and mode == "ask")
    quit_never_auto = is_shell_hud_quit(cap, args)
    if orders_apply and not probation and not taint and cap.supports_dry_run and not quit_never_auto:
        for o in sorted(orders, key=lambda o: o["id"]):
            if order_matches(o, cap, args, eff, now, so_uses(o["id"])):
                order = o
                break

    # Step 3: rate limits (capability + matching standing order).
    limits: dict[str, dict[str, int]] = {}
    for lim in (cap.manifest.get("rate_limit"), policy.rate_limit_for(cap.id)):
        if lim:
            key = "capability:" + cap.id
            prev = limits.get(key)
            limits[key] = lim if prev is None or lim["max"] / lim["per_s"] < prev["max"] / prev["per_s"] else prev
    if order and order["scope"].get("rate_limit"):
        limits["so:" + order["id"]] = order["scope"]["rate_limit"]
    exhausted = limiter.try_consume(limits)
    if exhausted:
        return _deny("policy.rate_limited", f"rate limit reached: {', '.join(exhausted)}", **base)

    # Step 5: dry run, when supported, needs no approval. An unsupported dry run is refused, never run for real.
    if req.get("dry_run"):
        if cap.supports_dry_run:
            return Decision("dry_run", "auto_t0", reasons=("dry run",), **base)
        return _deny("policy.denied", f"{cap.id} does not support dry run", **base)

    # Policy tier modes can only narrow the table: "deny" denies, "ask" removes standing orders.
    if mode == "deny":
        return _deny("policy.denied", f"policy denies tier {eff}", **base)

    # Step 6: T0 is automatic.
    if eff == "T0":
        if mode == "auto":
            return Decision("auto", "auto_t0", reasons=("T0",), **base)
        return Decision("ask", "human", reasons=("policy asks for T0",), **base)

    # Step 7: tainted context asks a human; standing orders are ignored.
    if taint:
        return Decision("ask", "human", error_code="policy.tainted_context", reasons=("external context",), **base)

    if probation:
        return Decision("ask", "human", reasons=("capability in probation: always asks",), **base)

    # Steps 8-9: T1.
    extra = (probe_reason,) if probe_reason else ()
    if eff == "T1":
        # `T1 = "auto"` has no ActionRecord approval mode to record it under (01 §6), so it is treated as
        # "standing_order": auto only with a matching order, else ask. Logged as a spec conflict.
        if order is not None:
            return Decision(
                "auto", "standing_order", standing_order=order["id"], reasons=(*extra, "standing order"), **base
            )
        return Decision("ask", "human", reasons=(*extra, "no matching standing order"), **base)

    # Steps 10-11: T2.
    if order is not None and order["scope"]["tier_max"] == "T2":
        return Decision(
            "auto",
            "standing_order",
            standing_order=order["id"],
            high_attention=True,
            reasons=(*extra, "T2 order"),
            **base,
        )
    return Decision("ask", "human", reasons=(*extra, "T2 always asks without a narrow T2 standing order"), **base)


def standing_order_errors(order: dict[str, Any], registry: Registry, *, now: str) -> list[str]:
    """Creation-time checks for a proposed standing order (DAT-040..042, DAT-026)."""
    try:
        fs.validate("standing_order", order)
    except fs.SchemaValidationError as e:
        return [str(e)]
    errors: list[str] = []
    scope = order["scope"]
    created = _parse_ts(order["created_at"])
    expires = _parse_ts(order["expires_at"])
    if expires <= _parse_ts(now):
        errors.append("expires_at is in the past")
    if expires - created > MAX_ORDER_LIFETIME:
        errors.append("lifetime exceeds 90 days; renewal is a new order")
    bad = [g for g in scope["capabilities"] if not is_valid_glob(g)]
    if bad:
        errors.append(f"invalid capability globs {bad}")
    constraints = scope.get("constraints", [])
    if scope["tier_max"] == "T2" and not constraints:
        errors.append("a T2 standing order must have at least one constraint (DAT-040)")
    matched = [c for c in registry.all() if any(glob_match(g, c.id) for g in scope["capabilities"])]
    if not constraints and any(c.risk != "T0" for c in matched):
        names = ", ".join(c.id for c in matched if c.risk != "T0")
        errors.append(f"no constraints: this would let me run {names} with any arguments (DAT-042)")
    no_dry = [c.id for c in matched if c.risk != "T0" and not c.supports_dry_run]
    if no_dry:
        errors.append(f"{', '.join(no_dry)} cannot dry-run, so it can never get a standing order (DAT-026)")
    return errors


def _parse_ts(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))
