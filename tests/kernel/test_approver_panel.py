"""face-approver (Swift, Zone 0) speaks KUI: authenticated read-only listing against a real kernel."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.kernel.helpers import booted, needs_sandbox

PKG = Path(__file__).resolve().parents[2] / "helpers" / "macos" / "approver"
pytestmark = [
    needs_sandbox,
    pytest.mark.skipif(shutil.which("swift") is None, reason="needs the Swift toolchain"),
]


@pytest.fixture(scope="module")
def approver() -> Path:
    subprocess.run(["swift", "build", "--package-path", str(PKG)], check=True, capture_output=True, timeout=600)
    out = subprocess.run(
        ["swift", "build", "--package-path", str(PKG), "--show-bin-path"], check=True, capture_output=True, text=True
    )
    return Path(out.stdout.strip()) / "face-approver"


async def _run(*argv: str, stdin: bytes = b"") -> tuple[int, bytes, bytes]:
    p = await asyncio.create_subprocess_exec(
        *argv, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    out, err = await asyncio.wait_for(p.communicate(stdin), 30)
    return p.returncode, out, err


def test_approver_lists_kernel_rendered_cards(approver):
    async def body():
        async with booted() as b:
            res = await b.execute("notes.fixture_append", {"folder": "SynFolderXyz", "text": "synthetic"})
            sock, tok = str(b.paths.ui_sock), str(b.paths.ui_token)
            code, out, err = await _run(str(approver), "--socket", sock, "--token-file", tok, "--list")
            assert code == 0, err
            [item] = json.loads(out)
            apr = await b.pending(res["approval_id"])
            assert item["id"] == apr["id"] and item["tier"] == "T1" and item["approver_may_decide"] is True
            assert item["card"].startswith(apr["summary_plain"])
            # token over stdin (how the kernel will hand it over at spawn)
            code, out, _ = await _run(
                str(approver), "--socket", sock, "--token-stdin", "--list", stdin=b.paths.ui_token.read_bytes() + b"\n"
            )
            assert code == 0 and json.loads(out)[0]["id"] == apr["id"]
            # wrong token: refused by the kernel, nothing listed
            code, out, err = await _run(str(approver), "--socket", sock, "--token-stdin", "--list", stdin=b"0" * 64)
            assert code == 1 and b"policy.denied" in err and out == b""

    asyncio.run(body())
