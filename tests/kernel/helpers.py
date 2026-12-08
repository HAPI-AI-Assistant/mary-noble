"""Kernel test harness: a booted kernel on throwaway dirs plus K-CORE and authenticated KUI clients."""

from __future__ import annotations

import contextlib
import shutil
import sys
import tempfile
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from spec_blocks import blocks_of

from kernel import face_schemas as fs
from kernel.kernel import Kernel, KernelPaths
from kernel.rpc import RpcClient

FIXTURE_CAPS = Path(__file__).resolve().parents[1] / "fixtures" / "capabilities"
SPEC_POLICY = blocks_of("toml")["policy"].body

needs_sandbox = pytest.mark.skipif(
    sys.platform != "darwin" or not Path("/usr/bin/sandbox-exec").exists(), reason="needs macOS sandbox-exec"
)


def short_tmp() -> Path:
    # UDS paths are limited to 104 bytes on macOS; pytest's tmp_path is too long for kernel-ui.sock.
    return Path(tempfile.mkdtemp(prefix="mn", dir="/tmp")).resolve()


def make_paths(base: Path, policy_text: str | None = SPEC_POLICY) -> KernelPaths:
    for d in ("FACE-Kernel/policy", "repo", "data", "vault", "work"):
        (base / d).mkdir(parents=True, exist_ok=True)
    if policy_text is not None:
        (base / "FACE-Kernel/policy/policy.toml").write_text(policy_text)
    caps = base / "capabilities"
    if not caps.exists():
        shutil.copytree(FIXTURE_CAPS, caps)  # copied: probation state files are written next to manifests
    return KernelPaths(
        root=base / "FACE-Kernel",
        capabilities=caps,
        repo=base / "repo",
        face_data=base / "data",
        vault=base / "vault",
        work_root=base / "work",
    )


@dataclass
class Booted:
    kernel: Kernel
    core: RpcClient
    ui: RpcClient
    paths: KernelPaths

    async def execute(self, capability: str, args: dict[str, Any], **extra: Any) -> dict[str, Any]:
        req = {
            "schema_version": 1,
            "capability": capability,
            "args": args,
            "why": "synthetic test call",
            "actor": {"role": "doer"},
            "wait": "none",
            **extra,
        }
        return await self.core.call("capability.execute", req)

    async def pending(self, approval_id: str) -> dict[str, Any]:
        for p in (await self.ui.call("approval.list_pending"))["pending"]:
            if p["id"] == approval_id:
                return p
        raise AssertionError(f"{approval_id} not pending")

    def decision(self, apr: dict[str, Any], decision: str = "approve", **over: Any) -> dict[str, Any]:
        d = {
            "schema_version": 1,
            "approval_id": apr["id"],
            "nonce": apr["nonce"],
            "payload_hash": apr["payload_hash"],
            "decision": decision,
            "channel": "cli",
            "decided_by": "adam",
            "decided_at": fs.now_ts(),
        }
        d.update(over)
        return d

    async def approve(self, approval_id: str) -> dict[str, Any]:
        return await self.ui.call("approval.respond", self.decision(await self.pending(approval_id)))

    def audit_kinds(self, rid: str) -> list[tuple[str, str | None]]:
        return [(r.kind, r.record.get("result", {}).get("status")) for r in self.kernel.audit.get(rid)]


@contextlib.asynccontextmanager
async def booted(
    policy_text: str | None = SPEC_POLICY, *, run_probes: bool = False, base: Path | None = None, **kw: Any
) -> AsyncIterator[Booted]:
    """Boot a kernel. With `base`, reuse that tree (restart tests) and leave cleanup to the caller."""
    import asyncio

    owned = base is None
    base = base or short_tmp()
    paths = make_paths(base, policy_text)
    k = Kernel(paths, run_probes=run_probes, **kw)
    await k.start()
    r, w = await asyncio.open_connection(sock=k.attach_core())
    core = RpcClient(r, w)
    ur, uw = await asyncio.open_unix_connection(str(paths.ui_sock))
    ui = RpcClient(ur, uw)
    await ui.call("session.hello", {"token": paths.ui_token.read_text()})
    try:
        yield Booted(k, core, ui, paths)
    finally:
        await core.close()
        await ui.close()
        await k.stop()
        if owned:
            shutil.rmtree(base, ignore_errors=True)


def standing_order_draft(
    capabilities: list[str], tier_max: str = "T1", constraints: list[dict] | None = None, **scope: Any
) -> dict[str, Any]:
    from datetime import UTC, datetime, timedelta

    s: dict[str, Any] = {"capabilities": capabilities, "tier_max": tier_max, **scope}
    if constraints is not None:
        s["constraints"] = constraints
    return {
        "standing_order": {
            "expires_at": fs.now_ts(datetime.now(UTC) + timedelta(days=7)),
            "rationale": "synthetic test order",
            "scope": s,
        }
    }


async def grant_order(b: Booted, draft: dict[str, Any]) -> str:
    created = await b.core.call("policy.draft", draft)
    res = await b.approve(created["approval_id"])
    assert res["active"] is True
    return created["subject"]
