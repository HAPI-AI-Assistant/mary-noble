"""Decision procedure unit tests (spec/01 §7.1 steps 1-11, §7.2 properties)."""

from __future__ import annotations

import itertools
import shutil
from pathlib import Path

import pytest

from kernel.gate import RateLimiter, decide, standing_order_errors
from kernel.policy import parse_policy_toml
from kernel.registry import Registry
from tests.kernel.helpers import FIXTURE_CAPS, SPEC_POLICY

NOW = "2026-12-07T12:00:00.000Z"
LATER = "2026-12-31T00:00:00.000Z"


@pytest.fixture
def reg(tmp_path) -> Registry:
    shutil.copytree(FIXTURE_CAPS, tmp_path / "caps")
    return Registry.load(tmp_path / "caps")


@pytest.fixture
def policy():
    return parse_policy_toml(SPEC_POLICY)


def req(cap, args, **kw):
    return {"schema_version": 1, "capability": cap, "args": args, "why": "t", "actor": {"role": "doer"}, **kw}


def order(caps, tier_max="T1", constraints=None, **scope):
    s = {"capabilities": caps, "tier_max": tier_max, **scope}
    if constraints is not None:
        s["constraints"] = constraints
    return {
        "schema_version": 1,
        "id": "so_01JEXAMPXE000000000000000D",
        "created_at": NOW,
        "expires_at": LATER,
        "rationale": "t",
        "approval_ref": "apr_01JEXAMPXE000000000000000G",
        "scope": s,
    }


INBOX = [{"pointer": "/folder", "op": "eq", "value": "Inbox"}]
APPEND = {"folder": "Inbox", "text": "x"}


def d(reg, policy, cap, args, orders=(), limiter=None, **kw):
    return decide(req(cap, args, **kw), reg.get(cap), policy, list(orders), limiter or RateLimiter(), now=NOW)


def test_step1_unknown_disabled_and_over_max_tier(reg, policy):
    assert d(reg, policy, "nope.x", {}).error_code == "policy.denied"
    notes_on = 'name         = "notes"\ncapabilities = ["notes.*"]\nenabled      = true'
    off = parse_policy_toml(SPEC_POLICY.replace(notes_on, notes_on.replace("true", "false")))
    assert d(reg, off, "notes.fixture_append", APPEND).outcome == "deny"
    low = parse_policy_toml(SPEC_POLICY.replace('max_tier     = "T2"              # invitees', 'max_tier     = "T1" #'))
    res = d(reg, low, "calendar.fixture_invite", {"calendar": "P", "title": "t", "invitees": []})
    assert res.outcome == "deny" and "exceeds" in res.reasons[0]


def test_step2_schema(reg, policy):
    assert d(reg, policy, "notes.fixture_append", {"folder": 1}).error_code == "schema.invalid"


def test_step3_rate_limit_capability_and_order(reg, policy):
    t = itertools.count()
    lim = RateLimiter(lambda: float(next(t)) * 0.001)
    o = order(["notes.fixture_append"], constraints=INBOX, rate_limit={"max": 2, "per_s": 3600})
    outs = [d(reg, policy, "notes.fixture_append", APPEND, [o], lim).outcome for _ in range(3)]
    assert outs == ["auto", "auto", "deny"]
    assert d(reg, policy, "notes.fixture_append", APPEND, [o], lim).error_code == "policy.rate_limited"


def test_step4_probation_raises_tier(reg, policy):
    res = d(reg, policy, "notes.gen_append", APPEND)
    assert (res.risk, res.effective_risk, res.probation, res.outcome) == ("T1", "T2", True, "ask")


def test_step5_dry_run(reg, policy):
    assert d(reg, policy, "notes.fixture_append", APPEND, dry_run=True).outcome == "dry_run"
    assert d(reg, policy, "notes.fixture_sleep", {}, dry_run=True).outcome == "deny"  # unsupported: never real


def test_step6_t0_auto(reg, policy):
    res = d(reg, policy, "notes.fixture_sleep", {})
    assert (res.outcome, res.mode) == ("auto", "auto_t0")


def test_step7_taint_ignores_orders(reg, policy):
    ctx = [{"id": "w", "trust": "external", "sensitivity": "public"}]
    res = d(reg, policy, "notes.fixture_append", APPEND, [order(["notes.*"], constraints=INBOX)], context=ctx)
    assert (res.outcome, res.error_code, res.standing_order) == ("ask", "policy.tainted_context", None)


def test_steps8_9_t1(reg, policy):
    assert d(reg, policy, "notes.fixture_append", APPEND).outcome == "ask"
    res = d(reg, policy, "notes.fixture_append", APPEND, [order(["notes.*"], constraints=INBOX)])
    assert (res.outcome, res.mode, res.standing_order) == ("auto", "standing_order", "so_01JEXAMPXE000000000000000D")
    assert (
        d(
            reg, policy, "notes.fixture_append", {**APPEND, "folder": "x"}, [order(["notes.*"], constraints=INBOX)]
        ).outcome
        == "ask"
    )


@pytest.mark.parametrize(
    "o",
    [
        order(["notes.*"], constraints=INBOX) | {"expires_at": NOW},
        order(["notes.*"], constraints=INBOX) | {"revoked_at": NOW},
        order(["notes.*"]),  # no constraints on a side-effecting capability: never matches
        order(["notes.*"], constraints=INBOX, uses_limit=1),
        order(["calendar.*"], constraints=INBOX),
    ],
)
def test_orders_that_must_not_match(reg, policy, o):
    def uses(_):
        return 1

    res = decide(
        req("notes.fixture_append", APPEND),
        reg.get("notes.fixture_append"),
        policy,
        [o],
        RateLimiter(),
        now=NOW,
        so_uses=uses,
    )
    assert res.outcome == "ask"


def test_steps10_11_t2(reg, policy):
    args = {"calendar": "Personal", "title": "t", "invitees": []}
    t1_order = order(["calendar.*"], "T1", [{"pointer": "/calendar", "op": "eq", "value": "Personal"}])
    t2_order = order(["calendar.*"], "T2", [{"pointer": "/calendar", "op": "eq", "value": "Personal"}])
    assert d(reg, policy, "calendar.fixture_invite", args).outcome == "ask"
    assert d(reg, policy, "calendar.fixture_invite", args, [t1_order]).outcome == "ask"
    res = d(reg, policy, "calendar.fixture_invite", args, [t2_order])
    assert (res.outcome, res.high_attention) == ("auto", True)


def test_probation_never_uses_any_order(reg, policy):
    t2 = order(["notes.*"], "T2", INBOX)
    assert d(reg, policy, "notes.gen_append", APPEND, [t2]).outcome == "ask"


def test_tier_modes_can_only_narrow(reg, policy):
    deny = parse_policy_toml(SPEC_POLICY.replace('T2 = "ask"', 'T2 = "deny"'))
    assert d(reg, deny, "calendar.fixture_invite", {"calendar": "P", "title": "t", "invitees": []}).outcome == "deny"
    ask = parse_policy_toml(SPEC_POLICY.replace('T1 = "standing_order"', 'T1 = "ask"'))
    assert d(reg, ask, "notes.fixture_append", APPEND, [order(["notes.*"], constraints=INBOX)]).outcome == "ask"
    t1_auto = parse_policy_toml(SPEC_POLICY.replace('T1 = "standing_order"', 'T1 = "auto"'))
    assert d(reg, t1_auto, "notes.fixture_append", APPEND).outcome == "ask"  # spec-conflict: no mode to record it
    t0_ask = parse_policy_toml(SPEC_POLICY.replace('T0 = "auto"', 'T0 = "ask"'))
    assert d(reg, t0_ask, "notes.fixture_sleep", {}).outcome == "ask"


def test_property_t2_never_auto_without_t2_order(reg, policy):
    """§7.2 property 1, exhaustively over the fixture orders and context labels."""
    args = {"calendar": "Personal", "title": "t", "invitees": []}
    c = [{"pointer": "/calendar", "op": "eq", "value": "Personal"}]
    order_sets = [[], [order(["calendar.*"], "T1", c)], [order(["calendar.*"], "T2", c)], [order(["calendar.*"], "T2")]]
    for orders, trust in itertools.product(order_sets, ["user", "own_memory", "external"]):
        res = d(
            reg,
            policy,
            "calendar.fixture_invite",
            args,
            orders,
            context=[{"id": "x", "trust": trust, "sensitivity": "personal"}],
        )
        if res.outcome == "auto":
            assert res.mode == "standing_order"
            used = next(o for o in orders if o["id"] == res.standing_order)
            assert used["scope"]["tier_max"] == "T2" and used["scope"].get("constraints")
            assert trust != "external"


def test_standing_order_creation_checks(reg):
    assert standing_order_errors(order(["notes.fixture_append"], constraints=INBOX), reg, now=NOW) == []
    errs = standing_order_errors(order(["calendar.fixture_invite"], "T2"), reg, now=NOW)
    assert any("at least one constraint" in e for e in errs)
    assert any("any arguments" in e for e in standing_order_errors(order(["notes.*"]), reg, now=NOW))
    assert standing_order_errors(order(["notes.*"], "T3", INBOX), reg, now=NOW)  # schema: T3 impossible
    long = order(["notes.fixture_append"], constraints=INBOX) | {"expires_at": "2027-06-01T00:00:00.000Z"}
    assert any("90 days" in e for e in standing_order_errors(long, reg, now=NOW))
    past = order(["notes.fixture_append"], constraints=INBOX) | {"expires_at": "2026-12-01T00:00:00.000Z"}
    assert any("past" in e for e in standing_order_errors(past, reg, now=NOW))
    nodry = order(["notes.fixture_sleep", "notes.fixture_append"], constraints=INBOX)
    assert not standing_order_errors(nodry, reg, now=NOW)  # fixture_sleep is T0: no side effects to guard


def test_registry_loads_fixtures(reg):
    assert reg.errors == []
    assert reg.get("notes.gen_append").in_probation
    assert not reg.get("notes.fixture_append").in_probation


def test_registry_rejects_bad_manifests(tmp_path):
    bad = tmp_path / "caps" / "builtin" / "notes.bad"
    shutil.copytree(Path(FIXTURE_CAPS) / "builtin" / "notes.fixture_append", bad)
    (bad / "capability.toml").write_text(
        (bad / "capability.toml").read_text().replace("reversible = true", "reversible = false")
    )
    reg = Registry.load(tmp_path / "caps")
    assert reg.get("notes.fixture_append") is None and len(reg.errors) == 1  # irreversible ⇒ must be T2


def test_cap_t09_shell_hud_quit_never_uses_standing_order(policy):
    """spec/07 §4.1: quit is never auto-approved, even when a constrained order matches."""
    reg = Registry.load(Path(__file__).resolve().parents[2] / "capabilities")
    constraint = [{"pointer": "/reason", "op": "eq", "value": "test"}]
    o = order(["shell.hud"], constraints=constraint)
    args = {"action": "quit", "reason": "test"}
    assert d(reg, policy, "shell.hud", args, [o]).outcome == "ask"
    assert d(reg, policy, "shell.hud", {**args, "action": "exit_app"}, [o]).outcome == "ask"


def test_cap_t08_cancel_with_invitees_escalates_to_t2(policy):
    """CAP-T08 / DAT-111: the kernel-side probe result upgrades T1→T2; args and standing orders can't bypass it."""
    from kernel.gate import decide as _decide

    reg = Registry.load(Path(__file__).resolve().parents[2] / "capabilities")
    cap = reg.get("calendar.cancel_event")
    assert cap is not None and cap.manifest.get("escalation_probe", {}).get("to_tier") == "T2"
    args = {"id": "EK-FAKE-1-x"}
    o = order(["calendar.cancel_event"], constraints=[{"pointer": "/id", "op": "prefix", "value": "EK-FAKE"}])

    def run(probe=None):
        return _decide(req("calendar.cancel_event", args), cap, policy, [o], RateLimiter(), now=NOW, probe=probe)

    assert run().outcome == "auto", "T1 standing order auto-runs a plain cancel"
    invited = run(probe={"has_invitees": True})
    assert invited.outcome == "ask" and invited.effective_risk == "T2"
    assert any("escalation probe" in r for r in invited.reasons)
    assert run(probe={"has_invitees": False}).outcome == "auto"
    assert run(probe={"_probe_error": "HelperUnavailable"}).outcome == "ask", "failed probe fails closed"
