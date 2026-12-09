"""P0.11 real-Mac smoke: typed echo + HUD approval/actuation through the live shell.

Opens a visible shell window and clicks the HUD approval card through the real renderer.
Not part of pytest. Evidence is written under .runtime/.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from websockets.asyncio.client import connect  # noqa: E402

from tools.shell_e2e import cdp_call, evaluate, wait_page  # noqa: E402

OUT_DIR = REPO / ".runtime"


async def dom_state(ws, next_id):
    return await evaluate(
        ws,
        next_id,
        """({
          link: document.querySelector('#clink')?.textContent || '',
          mind: document.querySelector('#mind-log')?.innerText || '',
          conversation: document.querySelector('#conversation')?.innerText || '',
          approvals: document.querySelectorAll('.approval').length,
          approveButtons: [...document.querySelectorAll('.approval button')]
            .filter(b => b.textContent.trim().toLowerCase() === 'approve').length,
          compact: document.body.classList.contains('compact'),
          approvalPanelVisible: (() => {
            const panel = document.querySelector('[data-tag="APPROVALS"]');
            if (!panel) return false;
            const cs = getComputedStyle(panel);
            const r = panel.getBoundingClientRect();
            return cs.display !== 'none' && cs.position === 'fixed' && r.width > 0 && r.height > 0;
          })(),
          linkState: document.querySelector('#link-state')?.textContent || ''
        })""",
    )


async def type_text(ws, next_id, text: str):
    expression = """(() => {
      const input = document.querySelector('#input');
      input.value = REPLACE_ME;
      document.querySelector('#send').click();
      return input.value;
    })()""".replace("REPLACE_ME", json.dumps(text))
    return await evaluate(ws, next_id, expression)


async def wait_for(ws, next_id, predicate, timeout: float, label: str):
    deadline = time.monotonic() + timeout
    state = {}
    while time.monotonic() < deadline:
        state = await dom_state(ws, next_id)
        if predicate(state):
            return state
        await asyncio.sleep(0.5)
    raise AssertionError(f"{label} timed out; final state: {json.dumps(state, ensure_ascii=False)[:1200]}")


async def amain() -> int:
    port = int(os.environ.get("FACE_BUS_PORT", "8010"))
    debug_port = int(os.environ.get("FACE_CDP_PORT", "9223"))
    shot = OUT_DIR / "p011-smoke.png"
    electron_log = OUT_DIR / "p011-smoke-electron.log"
    OUT_DIR.mkdir(exist_ok=True)
    env = {
        **os.environ,
        "FACE_BUS_PORT": str(port),
        "FACE_VOICE_OFF": os.environ.get("FACE_VOICE_OFF", "1"),
        "ELECTRON_ENABLE_LOGGING": "1",
    }
    logf = electron_log.open("w")
    proc = subprocess.Popen(
        ["npm", "start", "--", f"--remote-debugging-port={debug_port}", "--remote-allow-origins=*"],
        cwd=REPO / "shell",
        env=env,
        stdout=logf,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    evidence = {}
    try:
        page = await wait_page(debug_port, 40)
        async with connect(page["webSocketDebuggerUrl"], max_size=20 * 1024 * 1024) as ws:
            next_id = [0]
            await cdp_call(ws, next_id, "Runtime.enable")
            await cdp_call(ws, next_id, "Page.enable")
            await wait_for(ws, next_id, lambda s: "ESTABLISHED" in s["link"].upper(), 25, "bus link")

            echo_text = "echo p011 kernel echo"
            await type_text(ws, next_id, echo_text)
            echo_state = await wait_for(
                ws,
                next_id,
                lambda s: "Echo: p011 kernel echo" in s["mind"] or "Echo: p011 kernel echo" in s["conversation"],
                45,
                "echo capability evidence",
            )
            evidence["echo"] = {
                "mind": echo_state["mind"][-700:],
                "conversation": echo_state["conversation"][-700:],
            }

            await evaluate(
                ws,
                next_id,
                "window.faceShell && window.faceShell.setMode ? "
                "(window.faceShell.setMode('compact'), 'compact-requested') : 'no-mode-api'",
            )
            hud_text = "move the hud to the bottom right"
            await type_text(ws, next_id, hud_text)
            approval_state = await wait_for(ws, next_id, lambda s: s["approveButtons"] >= 1, 45, "HUD approval card")
            evidence["approval_card_count"] = approval_state["approvals"]
            evidence["compact_mode"] = approval_state["compact"]
            evidence["approval_panel_visible"] = approval_state["approvalPanelVisible"]
            evidence["link_state"] = approval_state["linkState"]
            if approval_state["compact"] and not approval_state["approvalPanelVisible"]:
                raise AssertionError("approval card is not visible in compact mode — P0.11-hotfix regression")
            clicked = await evaluate(
                ws,
                next_id,
                """(() => {
                  const button = [...document.querySelectorAll('.approval button')]
                    .find(b => b.textContent.trim().toLowerCase() === 'approve');
                  if (!button) return false;
                  button.click();
                  return true;
                })()""",
            )
            if not clicked:
                raise AssertionError("approval approve button not clickable")
            # The 3B planner is stochastic: it may canonicalize the request to any valid HUD
            # command (observed: move bottom_right, or a no-op show). Planner semantic quality is
            # P0.12 eval scope; this smoke proves the command→actuation→outcome-truth plumbing,
            # so accept whichever canonical command the planner produced and record it as evidence.
            hud_state = await wait_for(
                ws,
                next_id,
                lambda s: "HUD ·" in s["mind"] and "executed successfully" in s["mind"],
                30,
                "HUD outcome evidence",
            )
            evidence["hud"] = {"mind": hud_state["mind"][-900:], "approvals": hud_state["approvals"]}
            result = await cdp_call(ws, next_id, "Page.captureScreenshot", {"format": "png"})
            shot.write_bytes(base64.b64decode(result["data"]))
            evidence["screenshot"] = str(shot)
        print(json.dumps(evidence, ensure_ascii=False, indent=2))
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
