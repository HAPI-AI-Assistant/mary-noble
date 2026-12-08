"""P0.5: face-helper over real inherited socketpairs — SEN-T01/02/05/07, TCC self-test, EventKit round trip."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import pytest

from kernel.helper import HelperLink
from kernel.rpc import RpcClient, RpcClientError
from tests.kernel.helpers import SPEC_POLICY, booted

PKG = Path(__file__).resolve().parents[2] / "helpers" / "macos" / "helper"
TOKEN = "sk-test-4f9aB2cD8eF1gH3iJ5kL7m"
pytestmark = pytest.mark.skipif(shutil.which("swift") is None, reason="needs the Swift toolchain")


@pytest.fixture(scope="module")
def binary() -> Path:
    subprocess.run(["swift", "build", "--package-path", str(PKG)], check=True, capture_output=True, timeout=600)
    out = subprocess.run(
        ["swift", "build", "--package-path", str(PKG), "--show-bin-path"], check=True, capture_output=True, text=True
    )
    return Path(out.stdout.strip()) / "face-helper"


async def read_client(sock) -> RpcClient:
    r, w = await asyncio.open_connection(sock=sock)
    return RpcClient(r, w)


async def drain(q: asyncio.Queue, seconds: float) -> list[dict]:
    out, end = [], time.monotonic() + seconds
    while (left := end - time.monotonic()) > 0:
        try:
            out.append(await asyncio.wait_for(q.get(), left))
        except TimeoutError:
            break
    return out


def frontmost(binary: Path) -> dict | None:
    async def body():
        h = HelperLink(binary)
        await h.start({})
        core = await read_client(h.take_read_end())
        try:
            return (await core.call("context.now"))["event"]
        finally:
            await core.close()
            await h.stop()

    return asyncio.run(body())


def test_tcc_self_test_reports_every_permission(binary):
    out = json.loads(subprocess.run([binary, "--self-test"], check=True, capture_output=True, text=True).stdout)
    assert set(out) == {"calendars", "reminders", "accessibility", "screen_recording"}
    allowed = {"granted", "write_only", "denied", "restricted", "not_determined", "not_granted", "unknown"}
    assert set(out.values()) <= allowed


def test_sen_t07_forged_core_cannot_use_act_methods(binary):
    async def body():
        h = HelperLink(binary)
        await h.start({})
        core = await read_client(h.take_read_end())
        try:
            for method, params in [
                ("eventkit.write", {"op": "delete_event", "id": "SYNTHETIC"}),
                ("senses.resume", {}),
                ("helper.configure", {"denylist_apps": []}),
                ("tcc.self_test", {}),
            ]:
                with pytest.raises(RpcClientError) as e:
                    await core.call(method, params)
                assert e.value.code == "policy.denied", method
            assert "denylist_active" not in await core.call("helper.status")
            assert (await h.call("helper.status"))["denylist_active"] in (True, False)  # act side sees it
        finally:
            await core.close()
            await h.stop()

    asyncio.run(body())


def test_sen_t05_pause_stops_senses_within_1s_and_resume_is_kui_only(binary):
    async def body():
        async with booted(helper_binary=binary) as b:
            assert (await b.ui.call("kernel.status"))["helper"]["state"] == "up"
            core_read = await read_client(b.kernel.attach_helper_read())
            t0 = time.monotonic()
            assert (await b.core.call("senses.pause"))["helper_acknowledged"] is True  # what the hotkey triggers
            assert time.monotonic() - t0 < 1.0
            assert (await core_read.call("context.now"))["event"] is None
            await drain(core_read.notifications, 0.3)  # a push already in flight before the pause
            assert await drain(core_read.notifications, 1.5) == []
            with pytest.raises(RpcClientError) as e:
                await b.core.call("senses.resume")
            assert e.value.code == "policy.denied"
            with pytest.raises(RpcClientError):
                await core_read.call("senses.resume")  # nor directly on the helper read channel
            assert (await b.ui.call("kernel.status"))["senses"] == "paused"
            await b.ui.call("senses.resume")
            assert (await b.ui.call("kernel.status"))["helper"]["senses"] == "on"
            events = [r.record["event"] for r in b.kernel.audit.rows("system")]
            assert events[-2:] == ["senses.pause", "senses.resume"]
            await core_read.close()

    asyncio.run(body())


def test_sen_t01_denylisted_frontmost_app_emits_nothing(binary):
    ev = frontmost(binary)
    if ev is None:
        pytest.skip("no frontmost application in this session")
    bundle = ev["bundle_id"]
    policy = SPEC_POLICY.replace(
        'denylist_apps  = ["com.1password.1password"', f'denylist_apps  = ["{bundle}", "com.1password.1password"'
    )
    assert bundle in policy

    async def body():
        async with booted(policy, helper_binary=binary) as b:
            core_read = await read_client(b.kernel.attach_helper_read())
            assert (await core_read.call("context.now")) == {"event": None}
            pushed = await drain(core_read.notifications, 1.5)
            assert not any(bundle in json.dumps(m) for m in pushed)
            assert (await b.ui.call("kernel.status"))["helper"]["denylist_active"] is True
            await core_read.close()

    asyncio.run(body())


def test_sen_t02_planted_token_in_window_title_is_redacted(binary):
    status = json.loads(subprocess.run([binary, "--self-test"], capture_output=True, text=True).stdout)
    if status["accessibility"] != "granted":
        pytest.xfail("needs-real-mac: window titles need the Accessibility grant (spec/15 P0.5)")
    d = Path(tempfile.mkdtemp(prefix="sen-t02-"))
    doc = d / f"deploy {TOKEN}.txt"
    doc.write_text("synthetic\n")
    subprocess.run(["open", "-a", "TextEdit", str(doc)], check=True)
    try:
        ev, deadline = None, time.monotonic() + 10
        while time.monotonic() < deadline:
            subprocess.run(
                ["osascript", "-e", 'tell application "System Events" to set frontmost of process "TextEdit" to true'],
                capture_output=True,
            )
            ev = frontmost(binary)
            if ev and ev["bundle_id"] == "com.apple.TextEdit" and "deploy" in ev.get("title", ""):
                break
            time.sleep(0.5)
        else:
            pytest.skip("TextEdit did not come to the front with the planted title")
        assert TOKEN not in json.dumps(ev)
        assert "[redacted]" in ev["title"] and ev["redactions"] >= 1
    finally:
        subprocess.run(["osascript", "-e", 'tell application "TextEdit" to quit saving no'], capture_output=True)
        shutil.rmtree(d, ignore_errors=True)


def test_eventkit_create_read_move_delete_round_trip(binary):
    """SEN-T08 groundwork: EventKit ids come back and can be used to undo. Synthetic event far in the future."""

    async def body():
        h = HelperLink(binary)
        await h.start({})
        try:
            tcc = await h.call("tcc.self_test")
            if tcc["calendars"] != "granted":
                pytest.xfail("needs-real-mac: Calendars access not granted")
            core = await read_client(h.take_read_end())
            cals = [c for c in (await core.call("eventkit.read", {"kind": "calendars"}))["calendars"] if c["writable"]]
            if not cals:
                pytest.skip("no writable calendar on this machine")
            title = f"FACE synthetic test {time.time_ns()}"
            created = await h.call(
                "eventkit.write",
                {
                    "op": "create_event",
                    "calendar": cals[0]["title"],
                    "title": title,
                    "start": "2031-01-07T09:00:00Z",
                    "end": "2031-01-07T10:00:00Z",
                },
            )
            try:
                rng = {"kind": "events", "start": "2031-01-07T00:00:00Z", "end": "2031-01-08T00:00:00Z"}
                found = [e for e in (await core.call("eventkit.read", rng))["events"] if e["title"] == title]
                assert [e["id"] for e in found] == [created["id"]]
                moved = await h.call(
                    "eventkit.write",
                    {
                        "op": "move_event",
                        "id": created["id"],
                        "start": "2031-01-07T11:00:00Z",
                        "end": "2031-01-07T12:00:00Z",
                    },
                )
                assert moved["before"]["start"].startswith("2031-01-07T09:00:00")
                with pytest.raises(RpcClientError) as e:
                    await core.call("eventkit.write", {"op": "delete_event", "id": created["id"]})
                assert e.value.code == "policy.denied"
            finally:
                deleted = await h.call("eventkit.write", {"op": "delete_event", "id": created["id"]})
            assert deleted["snapshot"]["title"] == title  # enough to recreate it: the undo receipt for a cancel
            found = [e for e in (await core.call("eventkit.read", rng))["events"] if e["title"] == title]
            assert found == []
            await core.close()
        finally:
            await h.stop()

    asyncio.run(body())


def test_helper_down_degrades_without_safe_mode(tmp_path):
    missing = tmp_path / "no-such-helper"

    async def body():
        async with booted(helper_binary=missing) as b:
            st = await b.ui.call("kernel.status")
            assert st["helper"]["state"] == "down" and st["safe_mode"] is False
            assert (await b.core.call("senses.pause"))["helper_acknowledged"] is False
            assert (await b.ui.call("kernel.status"))["senses"] == "paused"

    asyncio.run(body())
