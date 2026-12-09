"""Manual/real-Mac shell smoke: launch Electron, inspect its renderer over CDP, capture proof.

Not part of pytest because it opens a visible window on the user's desktop. It is the P0.10
SHL-T01-style cold-start check: the shell itself spawns the dev kernel fallback.
"""

from __future__ import annotations

import asyncio
import json
import os
import signal
import subprocess
import time
import urllib.request
from pathlib import Path

from websockets.asyncio.client import connect

REPO = Path(__file__).resolve().parents[1]
OUT_DIR = REPO / ".runtime"


async def cdp_call(ws, next_id: list[int], method: str, params: dict | None = None):
    next_id[0] += 1
    id_ = next_id[0]
    await ws.send(json.dumps({"id": id_, "method": method, "params": params or {}}))
    while True:
        msg = json.loads(await ws.recv())
        if msg.get("id") == id_:
            if "error" in msg:
                raise RuntimeError(msg["error"])
            return msg.get("result", {})


async def evaluate(ws, next_id, expression: str):
    res = await cdp_call(
        ws,
        next_id,
        "Runtime.evaluate",
        {"expression": expression, "returnByValue": True, "awaitPromise": True},
    )
    if "exceptionDetails" in res:
        raise RuntimeError(res["exceptionDetails"])
    return res.get("result", {}).get("value")


async def wait_page(debug_port: int, timeout: float = 30.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{debug_port}/json/list", timeout=1) as r:
                pages = json.loads(r.read())
            for page in pages:
                if page.get("type") == "page" and "/index.html" in page.get("url", ""):
                    return page
        except Exception:
            pass
        await asyncio.sleep(0.3)
    raise TimeoutError("shell renderer did not load /index.html")


async def amain() -> int:
    port = int(os.environ.get("FACE_BUS_PORT", "8010"))
    debug_port = int(os.environ.get("FACE_CDP_PORT", "9223"))
    shot = OUT_DIR / "shell-e2e.png"
    electron_log = OUT_DIR / "shell-e2e-electron.log"
    OUT_DIR.mkdir(exist_ok=True)
    env = {
        **os.environ,
        "FACE_BUS_PORT": str(port),
        "FACE_VOICE_OFF": os.environ.get("FACE_VOICE_OFF", "1"),
        "ELECTRON_ENABLE_LOGGING": "1",
    }
    logf = electron_log.open("w")
    proc = subprocess.Popen(
        [
            "npm",
            "start",
            "--",
            f"--remote-debugging-port={debug_port}",
            "--remote-allow-origins=*",
        ],
        cwd=REPO / "shell",
        env=env,
        stdout=logf,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    try:
        page = await wait_page(debug_port, 40)
        async with connect(page["webSocketDebuggerUrl"], max_size=20 * 1024 * 1024) as ws:
            next_id = [0]
            await cdp_call(ws, next_id, "Runtime.enable")
            await cdp_call(ws, next_id, "Page.enable")
            deadline = time.monotonic() + 20
            dom = {}
            while time.monotonic() < deadline:
                dom = await evaluate(
                    ws,
                    next_id,
                    """({
                      href: location.href,
                      title: document.title,
                      avatars: document.querySelectorAll('#avatar').length,
                      input: !!document.querySelector('#input'),
                      link: document.querySelector('#clink')?.textContent || '',
                      approvals: !!document.querySelector('#approvals')
                    })""",
                )
                if "ESTABLISHED" in dom.get("link", "").upper():
                    break
                await asyncio.sleep(0.4)
            print("dom", json.dumps(dom, ensure_ascii=False))
            if not (dom.get("avatars") == 1 and dom.get("input") and "ESTABLISHED" in dom.get("link", "").upper()):
                raise AssertionError("shell DOM/bus link not ready")

            await evaluate(
                ws,
                next_id,
                """(() => {
                  const input = document.querySelector('#input');
                  input.value = 'hello';
                  document.querySelector('#send').click();
                  return true;
                })()""",
            )
            deadline = time.monotonic() + 25
            conv = ""
            while time.monotonic() < deadline:
                conv = await evaluate(
                    ws,
                    next_id,
                    "document.querySelector('#conversation')?.innerText || ''",
                )
                if "mary ·" in conv:
                    break
                await asyncio.sleep(0.5)
            print("conversation", conv.replace("\n", " | ")[:600])
            if "mary ·" not in conv:
                raise AssertionError("typed turn did not produce a Mary message in the shell DOM")
            result = await cdp_call(ws, next_id, "Page.captureScreenshot", {"format": "png"})
            import base64

            shot.write_bytes(base64.b64decode(result["data"]))
            print("screenshot", shot)
        return 0
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGTERM)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(timeout=5)
        logf.close()


def main() -> None:
    raise SystemExit(asyncio.run(amain()))


if __name__ == "__main__":
    main()
