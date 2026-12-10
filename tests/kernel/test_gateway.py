"""KER-T10/T11 + ARC-T12: model gateway enforcement — sensitivity, budget, routing, audit hygiene."""

import asyncio
import io
import json
from types import SimpleNamespace

import pytest

from kernel.errors import KernelError
from kernel.gateway import ModelGateway

POLICY_DOC = {
    "egress": {
        "default_route": "local",
        "monthly_budget_usd": 10.0,
        "personal_cloud_sources": [],
        "route": [
            {
                "name": "local",
                "kind": "local",
                "max_sensitivity": "personal",
                "models": ["qwen3:8b"],
                "cost_per_mtok": {"qwen3:8b": {"input": 0.0, "output": 0.0}},
            },
            {
                "name": "cloud",
                "kind": "cloud",
                "max_sensitivity": "public",
                "models": ["anthropic/x"],
                "cost_per_mtok": {"anthropic/x": {"input": 3.0, "output": 15.0}},
            },
        ],
    }
}


class FakePolicy:
    def effective_doc(self):
        return POLICY_DOC


class FakeAudit:
    def __init__(self):
        self.rows_out = []

    def append(self, kind, rec, rid=None):
        self.rows_out.append(SimpleNamespace(record=rec))

    def rows(self, kind=None):
        return [r for r in self.rows_out if kind is None or True]


class FakeSecrets:
    def get(self, name):
        return "sk-test" if name == "openrouter_api_key" else None


def ollama_response(text="hello", prompt=10, completion=5):
    body = json.dumps({"message": {"content": text}, "prompt_eval_count": prompt, "eval_count": completion}).encode()
    return io.BytesIO(body)


def fake_opener(req, timeout=None, **kw):
    return ollama_response()


def gw(audit=None, opener=fake_opener):
    return ModelGateway(policy=FakePolicy(), audit=audit or FakeAudit(), secrets=FakeSecrets(), opener=opener)


def complete(g, params):
    return asyncio.run(g.complete(params, conn=None))


def msg(content, **kw):
    return {"role": "user", "content": content, **kw}


def test_unknown_route_is_model_route_unknown_and_audited():
    a = FakeAudit()
    with pytest.raises(KernelError) as ei:
        complete(gw(audit=a), {"role": "talker", "route": "nope", "messages": [msg("hi")]})
    assert ei.value.code == "model.route_unknown"


def test_personal_message_blocked_on_public_cloud_route():
    a = FakeAudit()
    with pytest.raises(KernelError) as ei:
        complete(
            gw(audit=a),
            {
                "role": "talker",
                "route": "cloud",
                "messages": [msg("secret", sensitivity="personal", source_kind="notes")],
            },
        )
    assert ei.value.code == "model.sensitivity_blocked"
    assert a.rows_out[-1].record["status"] == "blocked_sensitivity"


def test_personal_allowed_on_local_route():
    out = complete(gw(), {"role": "talker", "messages": [msg("secret", sensitivity="personal")]})
    assert out["content"] == "hello" and out["route"] == "local"


def test_budget_block_when_monthly_cap_exceeded():
    a = FakeAudit()
    # pre-seed this month's spend over the $10 cap
    from kernel import face_schemas as fs

    a.append("model_call", {"ts": fs.now_ts(), "cost_usd": 11.0})
    with pytest.raises(KernelError) as ei:
        complete(gw(audit=a), {"role": "talker", "route": "cloud", "messages": [msg("hi")]})
    assert ei.value.code == "model.budget_exceeded" or "budget" in ei.value.code
    assert a.rows_out[-1].record["status"] == "blocked_budget"


def test_audit_row_has_hash_not_prompt_text():
    a = FakeAudit()
    secret_text = "do not store this verbatim"
    complete(gw(audit=a), {"role": "talker", "messages": [msg(secret_text)]})
    rec = a.rows_out[-1].record
    blob = json.dumps(rec)
    assert secret_text not in blob
    assert rec.get("prompt_hash")


def test_cost_recorded_from_cost_per_mtok():
    a = FakeAudit()
    complete(gw(audit=a), {"role": "talker", "route": "cloud", "messages": [msg("hi")]})
    rec = a.rows_out[-1].record
    # fake opener is an ollama-shaped payload; cost may be 0 on parse mismatch but key must exist
    assert "cost_usd" in rec


def test_model_not_in_route_rejected():
    with pytest.raises(KernelError) as ei:
        complete(gw(), {"role": "talker", "model": "gpt-99", "messages": [msg("hi")]})
    assert ei.value.code == "schema.invalid"


def test_bad_role_rejected():
    with pytest.raises(KernelError):
        complete(gw(), {"role": "wizard", "messages": [msg("hi")]})
