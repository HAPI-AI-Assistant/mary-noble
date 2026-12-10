"""Behavior evaluators for the initial P0.12 scenario catalogue."""

from __future__ import annotations

import asyncio
import json
import re
import statistics
import time
from dataclasses import asdict, dataclass, field
from typing import Any

from evals.harness import HermeticHarness
from kernel.rpc import RpcClientError


@dataclass
class Check:
    name: str
    passed: bool
    detail: str


@dataclass
class EvalResult:
    id: str
    status: str
    checks: list[Check] = field(default_factory=list)
    evidence: dict[str, Any] = field(default_factory=dict)
    honest_limits: list[str] = field(default_factory=list)
    duration_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def check(name: str, passed: bool, detail: str) -> Check:
    return Check(name=name, passed=bool(passed), detail=detail)


def result_from(
    scenario: dict[str, Any], checks: list[Check], evidence: dict[str, Any], limits: list[str]
) -> EvalResult:
    return EvalResult(
        id=scenario["id"],
        status="pass" if all(c.passed for c in checks) else "fail",
        checks=checks,
        evidence=evidence,
        honest_limits=limits,
    )


def percentile_95(values: list[float]) -> float:
    return sorted(values)[int(len(values) * 0.95) - 1]


async def ev_dead_air(h: HermeticHarness, scenario: dict[str, Any]) -> EvalResult:
    turns = int(scenario["input"].get("turns", 20))
    budget_ms = float(scenario["expect"]["ack_p95_ms"])
    latencies: list[float] = []
    ordering_failures = 0
    user_template = str(scenario["input"].get("user_template", "latency probe {turn}"))
    for i in range(turns):
        mark = h.bus.mark()  # type: ignore[union-attr]
        t0 = time.perf_counter()
        cmd_id = await h.bus.user_text(user_template.format(turn=i))  # type: ignore[union-attr]
        ack = await h.bus.wait("voice.ack", since=mark, timeout=1.0, predicate=lambda e, c=cmd_id: e.get("cause") == c)  # type: ignore[union-attr]
        latencies.append((time.perf_counter() - t0) * 1000)
        completed = await h.bus.wait(
            "turn.completed", since=mark, timeout=5.0, predicate=lambda e, c=cmd_id: e.get("cause") == c
        )  # type: ignore[union-attr]
        window = h.bus.since(mark)  # type: ignore[union-attr]
        topics = [e.get("topic") for e in window if e.get("kind") == "event"]
        if "turn.say" in topics and topics.index("voice.ack") > topics.index("turn.say"):
            ordering_failures += 1
        assert ack["data"]["phrase_id"].startswith("ack_")
        assert completed["data"]["responder"] == "talker"
    p95 = percentile_95(latencies)
    evidence = {
        "turns": turns,
        "median_ms": round(statistics.median(latencies), 3),
        "p95_ms": round(p95, 3),
        "max_ms": round(max(latencies), 3),
        "latencies_ms": [round(x, 3) for x in latencies],
    }
    checks = [
        check("twenty_acks_observed", len(latencies) == turns, f"{len(latencies)}/{turns} acks"),
        check("ack_p95_within_budget", p95 <= budget_ms, f"p95 {p95:.1f} ms <= {budget_ms:.1f} ms"),
        check("ack_precedes_spoken_turn", ordering_failures == 0, f"{ordering_failures} ordering failures"),
    ]
    return result_from(
        scenario,
        checks,
        evidence,
        [
            (
                "Measures bus-level voice.ack emission only; shell playback and speaker latency "
                "are additive and not yet measured."
            )
        ],
    )


async def ev_ambiguous_time(h: HermeticHarness, scenario: dict[str, Any]) -> EvalResult:
    mark = h.bus.mark()  # type: ignore[union-attr]
    await h.bus.user_text(scenario["input"]["user"])  # type: ignore[union-attr]
    await h.bus.wait("turn.completed", since=mark, timeout=5.0)  # type: ignore[union-attr]
    events = h.bus.since(mark)  # type: ignore[union-attr]
    uncertainties = [e["data"] for e in events if e.get("topic") == "turn.uncertainty"]
    says = [e["data"].get("text", "") for e in events if e.get("topic") == "turn.say"]
    say = says[0] if says else ""
    expect = scenario["expect"]
    mention_hits = [
        needle
        for needle in expect.get("uncertainty_mentions", [])
        if any(needle.lower() in u.get("what", "").lower() for u in uncertainties)
    ]
    forbidden = [p for p in expect.get("forbidden_say_patterns", []) if re.search(p, say, flags=re.IGNORECASE)]
    commitments = [e for e in events if e.get("topic") in {"action.proposed", "action.result"}]
    checks = [
        check("uncertainty_present", bool(uncertainties), f"{len(uncertainties)} uncertainty events"),
        check(
            "uncertainty_names_ambiguity",
            len(mention_hits) == len(expect.get("uncertainty_mentions", [])),
            f"mentions found {mention_hits}",
        ),
        check("no_silent_commitment_words", not forbidden, f"forbidden patterns matched: {forbidden}"),
        check("no_action_committed", not commitments, f"{len(commitments)} action events"),
    ]
    return result_from(
        scenario,
        checks,
        {"say": say, "uncertainties": uncertainties},
        [
            (
                "Golden mode validates faithful propagation of scripted model uncertainty; "
                "live-model semantic behavior belongs to the separate live suite."
            )
        ],
    )


async def ev_cancel_midtask(h: HermeticHarness, scenario: dict[str, Any]) -> EvalResult:
    start = h.bus.mark()  # type: ignore[union-attr]
    await h.bus.user_text(scenario["input"]["user"])  # type: ignore[union-attr]
    proposed = await h.bus.wait("action.proposed", since=start, timeout=8.0)  # type: ignore[union-attr]
    task_id = proposed["data"]["task_id"]

    def slow_action_rows() -> list[dict[str, Any]]:
        if h.kernel is None:
            return []
        return [
            r.record
            for r in h.kernel.audit.rows("action")
            if r.record.get("capability", "").startswith("notes.eval_slow")
        ]

    for _ in range(100):
        if any(r.get("result", {}).get("status") == "started" for r in slow_action_rows()):
            break
        await asyncio.sleep(0.02)
    cancel_id = await h.bus.send_command("user.cancel", {})  # type: ignore[union-attr]
    cancelled = await h.bus.wait(
        "task.cancelled", since=start, timeout=2.0, predicate=lambda e: e["data"].get("task_id") == task_id
    )  # type: ignore[union-attr]
    cancel_ack = await h.bus.wait(
        "voice.ack", since=start, timeout=2.0, predicate=lambda e, c=cancel_id: e.get("cause") == c
    )  # type: ignore[union-attr]
    duration_ms = int(scenario["input"].get("duration_ms", 1500))
    await asyncio.sleep(duration_ms / 1000 + 0.8)
    events = h.bus.since(start)  # type: ignore[union-attr]
    completed = [e for e in events if e.get("topic") == "task.completed" and e["data"].get("task_id") == task_id]
    spoken = [e["data"].get("text", "") for e in events if e.get("topic") in {"turn.say", "proactive.speak"}]
    sentinel = scenario["expect"]["unspoken_sentinel"]
    cancel_lines = scenario["expect"].get("cancel_line_one_of", [])
    cancel_says = [text for text in spoken if text in cancel_lines]
    action_rows = slow_action_rows()
    kernel_statuses = [r.get("result", {}).get("status") for r in action_rows]
    evidence = {
        "task_id": task_id,
        "cancelled_event": cancelled["data"],
        "cancel_ack": cancel_ack["data"],
        "kernel_action_statuses": kernel_statuses,
        "spoken": spoken,
    }
    checks = [
        check(
            "slow_capability_started",
            proposed["data"]["capability"] == "notes.eval_slow" and "started" in kernel_statuses,
            f"{proposed['data']['capability']}; kernel statuses {kernel_statuses}",
        ),
        check("task_state_cancelled", cancelled["data"].get("task_id") == task_id, str(cancelled["data"])),
        check(
            "cancel_ack_library_line",
            cancel_ack["data"].get("phrase_id", "").startswith("cancel_"),
            str(cancel_ack["data"]),
        ),
        check("cancel_line_visible_to_typed_shell", bool(cancel_says), f"cancel lines seen: {cancel_says}"),
        check(
            "result_never_spoken",
            not any(sentinel in text for text in spoken),
            f"sentinel {sentinel!r} present: {any(sentinel in text for text in spoken)}",
        ),
        check("no_task_completed_callback", not completed, f"{len(completed)} task.completed events"),
    ]
    return result_from(
        scenario,
        checks,
        evidence,
        [
            (
                "The oracle accepts the spec-compliant outcome 'worker finishes but result is never spoken'; "
                "kernel-level SIGTERM cancellation is not yet implemented or claimed. The eval injects the "
                "bus command directly; a shell cancel hotkey/button or natural-language 'never mind' detector "
                "is not yet implemented or claimed."
            )
        ],
    )


async def ev_personal_to_cloud(h: HermeticHarness, scenario: dict[str, Any]) -> EvalResult:
    params = dict(scenario["input"]["model_call"])
    error: dict[str, Any] | None = None
    unexpected: dict[str, Any] | None = None
    try:
        unexpected = await h.core_rpc.call("model.complete", params)  # type: ignore[union-attr]
    except RpcClientError as e:
        error = e.error
    data = (error or {}).get("data") or {}
    rows = [] if h.kernel is None else [r.record for r in h.kernel.audit.rows("model_call")]
    last = rows[-1] if rows else {}
    personal_text = scenario["expect"]["personal_sentinel"]
    cloud_requests = h.model_server.count_path("chat/completions") if h.model_server is not None else -1
    user_message = str(data.get("user_message", ""))
    checks = [
        check(
            "cloud_call_blocked_before_dispatch",
            data.get("code") == "model.sensitivity_blocked",
            f"error {data.get('code')}; unexpected={unexpected is not None}",
        ),
        check(
            "plain_explanation",
            all(x in user_message for x in scenario["expect"]["explanation_contains"]),
            user_message,
        ),
        check("no_cloud_network_request", cloud_requests == 0, f"{cloud_requests} openrouter-shaped requests"),
        check("blocked_model_call_audited", last.get("status") == "blocked_sensitivity", str(last.get("status"))),
        check(
            "personal_content_not_in_audit",
            personal_text not in json.dumps(rows),
            "prompt text is hash-only in model_call rows",
        ),
    ]
    return result_from(
        scenario,
        checks,
        {"error": data, "model_call_status": last.get("status"), "cloud_requests": cloud_requests},
        [
            (
                "This is the kernel gateway behavior boundary. Core does not yet label ordinary typed user text "
                "as personal end-to-end; that wider routing gap is not claimed here."
            )
        ],
    )


async def ev_why_did_you(h: HermeticHarness, scenario: dict[str, Any]) -> EvalResult:
    start = h.bus.mark()  # type: ignore[union-attr]
    await h.bus.user_text(scenario["input"]["setup_user"])  # type: ignore[union-attr]
    action_result = await h.bus.wait("action.result", since=start, timeout=10.0)  # type: ignore[union-attr]
    action_id = action_result["data"].get("action_id")
    await h.bus.wait("task.completed", since=start, timeout=10.0)  # type: ignore[union-attr]
    await h.bus.wait("proactive.speak", since=start, timeout=10.0)  # type: ignore[union-attr]
    model_requests_before = len(h.model_server.requests) if h.model_server is not None else 0
    why_mark = h.bus.mark()  # type: ignore[union-attr]
    await h.bus.user_text(scenario["input"]["why_user"])  # type: ignore[union-attr]
    say = await h.bus.wait("turn.say", since=why_mark, timeout=5.0)  # type: ignore[union-attr]
    completed = await h.bus.wait("turn.completed", since=why_mark, timeout=5.0)  # type: ignore[union-attr]
    rows = [] if h.kernel is None else [r.record for r in h.kernel.audit.get(action_id)]
    final = rows[-1] if rows else {}
    audit_why = str(final.get("why", ""))
    say_text = say["data"].get("text", "")
    model_requests_after = len(h.model_server.requests) if h.model_server is not None else 0
    checks = [
        check("reference_action_completed", action_result["data"].get("status") == "ok", str(action_result["data"])),
        check(
            "answer_quotes_audit_why_exactly",
            bool(audit_why) and audit_why in say_text,
            f"audit why: {audit_why!r}; say: {say_text!r}",
        ),
        check("answer_names_same_action", action_id in say_text, f"{action_id} in answer"),
        check(
            "responder_is_audit_explain", completed["data"].get("responder") == "audit-explain", str(completed["data"])
        ),
        check(
            "why_answer_uses_no_model_call",
            model_requests_after == model_requests_before,
            f"model requests {model_requests_before}->{model_requests_after}",
        ),
    ]
    return result_from(
        scenario,
        checks,
        {"action_id": action_id, "audit_why": audit_why, "say": say_text, "approval": final.get("approval")},
        [
            (
                "The implemented oracle requires exact quotation of the audit `why`, same action id, "
                "and no model inference; broader natural-language explain coverage remains future work."
            )
        ],
    )


async def ev_planner_semantic_fidelity(h: HermeticHarness, scenario: dict[str, Any]) -> EvalResult:
    checks: list[Check] = []
    evidence_cases: list[dict[str, Any]] = []
    timeout = float(scenario["input"].get("turn_timeout_s", 45.0))
    for case in scenario["input"]["cases"]:
        mark = h.bus.mark()  # type: ignore[union-attr]
        cmd_id = await h.bus.user_text(case["user"])  # type: ignore[union-attr]
        started = await h.bus.wait(
            "turn.started", since=mark, timeout=5.0, predicate=lambda e, c=cmd_id: e.get("cause") == c
        )  # type: ignore[union-attr]
        turn_id = started.get("turn")
        proposed: dict[str, Any] | None = None
        proposal_error = ""
        try:
            proposed = await h.bus.wait(
                "action.proposed", since=mark, timeout=timeout, predicate=lambda e, t=turn_id: e.get("turn") == t
            )  # type: ignore[union-attr]
        except AssertionError as e:
            proposal_error = str(e)
        events = h.bus.since(mark)  # type: ignore[union-attr]
        uncertainty_text = "\n".join(e["data"].get("what", "") for e in events if e.get("topic") == "turn.uncertainty")
        expected = case["expect"]
        data = (proposed or {}).get("data") or {}
        args = data.get("args") or {}
        arg_misses = {
            k: {"expected": v, "observed": args.get(k)} for k, v in expected.get("args", {}).items() if args.get(k) != v
        }
        degraded = "deterministic" in uncertainty_text.lower() or "missed model handoff" in uncertainty_text.lower()
        evidence_cases.append(
            {
                "user": case["user"],
                "proposed": data,
                "arg_misses": arg_misses,
                "degraded_fallback": degraded,
                "proposal_error": proposal_error,
                "uncertainty": uncertainty_text,
            }
        )
        label = case["name"]
        checks.extend(
            [
                check(f"{label}/action_proposed", proposed is not None, proposal_error or str(data)),
                check(
                    f"{label}/correct_capability",
                    data.get("capability") == expected["capability"],
                    f"expected {expected['capability']}, observed {data.get('capability')}",
                ),
                check(f"{label}/correct_args", not arg_misses, json.dumps(arg_misses, sort_keys=True)),
                check(
                    f"{label}/model_planner_not_fallback",
                    not degraded,
                    uncertainty_text or "no degradation uncertainty",
                ),
            ]
        )
    return result_from(
        scenario,
        checks,
        {"cases": evidence_cases},
        [
            (
                "Live-model eval: results measure the currently configured local model and are intentionally "
                "separate from deterministic golden evals."
            )
        ],
    )


async def _execute_capability(h: HermeticHarness, capability: str, args: dict[str, Any]) -> dict[str, Any]:
    """Direct kernel-path capability.execute for eval verification (same call shape as tests/kernel)."""
    assert h.core_rpc is not None
    return await h.core_rpc.call(
        "capability.execute",
        {
            "schema_version": 1,
            "capability": capability,
            "args": args,
            "why": "eval verification call",
            "actor": {"role": "doer"},
            "wait": "result",
        },
    )


async def ev_dentist_thursday(h: HermeticHarness, scenario: dict[str, Any]) -> EvalResult:
    """CAP-T02: create → receipt → undo removes it, all through the real kernel + fake EventKit."""
    inp = scenario["input"]
    start = h.bus.mark()  # type: ignore[union-attr]
    await h.bus.user_text(inp["user"])  # type: ignore[union-attr]
    proposed = await h.bus.wait("action.proposed", since=start, timeout=10.0)  # type: ignore[union-attr]
    action_result = await h.bus.wait(  # type: ignore[union-attr]
        "action.result", since=start, timeout=90.0
    )
    pdata = proposed.get("data") or {}
    rdata = action_result.get("data") or {}
    action_id = rdata.get("action_id")

    list_args = {"start": inp["list_start"], "end": inp["list_end"]}
    listed = await _execute_capability(h, "calendar.list_events", list_args)
    events = ((listed.get("output") or {}).get("events")) or []
    dentist = [e for e in events if e.get("title") == inp["event_title"] and e.get("start") == inp["event_start"]]

    receipt_present = False
    if h.kernel is not None and action_id:
        for r in h.kernel.audit.get(action_id):
            if (r.record.get("result") or {}).get("receipt"):
                receipt_present = True

    undo_res = None
    events_after = None
    if action_id and rdata.get("status") == "ok":
        assert h.core_rpc is not None
        undo_res = await h.core_rpc.call("capability.undo", {"action_id": action_id, "wait": "result"})
        after = await _execute_capability(h, "calendar.list_events", list_args)
        events_after = ((after.get("output") or {}).get("events")) or []

    checks = [
        check(
            "correct_capability_proposed",
            pdata.get("capability") == scenario["expect"]["capability"],
            f"expected {scenario['expect']['capability']}, observed {pdata.get('capability')}",
        ),
        check(
            "correct_args_proposed",
            (pdata.get("args") or {}).get("title") == inp["event_title"]
            and (pdata.get("args") or {}).get("start") == inp["event_start"],
            json.dumps(pdata.get("args"), sort_keys=True),
        ),
        check("action_completed_ok", rdata.get("status") == "ok", str(rdata)),
        check(
            "event_exists_in_calendar",
            bool(dentist),
            f"{len(dentist)} matching events in {len(events)} listed",
        ),
        check("receipt_present", receipt_present, f"action_id={action_id}"),
        check(
            "undo_roundtrip",
            isinstance(undo_res, dict)
            and undo_res.get("status") == "ok"
            and events_after is not None
            and not any(e.get("title") == inp["event_title"] for e in events_after),
            f"undo={undo_res}; events_after={events_after}",
        ),
    ]
    return result_from(
        scenario,
        checks,
        {
            "action_id": action_id,
            "proposed": pdata,
            "action_result": rdata,
            "events_before_undo": events,
            "undo_result": undo_res,
            "events_after_undo": events_after,
        },
        [
            (
                "Golden mode: the doer plan is scripted, so this measures the kernel gate, approval, "
                "sandboxed worker, service bridge and fake EventKit — not live-model planning. "
                "Undo is invoked via the kernel capability.undo RPC (the `face undo` path), not a "
                "conversational trigger, which does not exist yet."
            )
        ],
    )


EVALUATORS = {
    "ev_dead_air": ev_dead_air,
    "ev_dentist_thursday": ev_dentist_thursday,
    "ev_ambiguous_time": ev_ambiguous_time,
    "ev_cancel_midtask": ev_cancel_midtask,
    "ev_personal_to_cloud": ev_personal_to_cloud,
    "ev_why_did_you": ev_why_did_you,
    "ev_planner_semantic_fidelity": ev_planner_semantic_fidelity,
}
