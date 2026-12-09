# P0.11 manual test cases — shell capabilities

**Purpose:** human validation of the merged P0.11 slice. These tests check user-visible truth, approval behavior, and auditability. They do **not** prove general model planning quality.

## Setup

```sh
cd shell
FACE_BUS_PORT=8010 FACE_VOICE_OFF=1 npm start
```

This opens the real shell and may move/change its window. Close the window normally at the end; the dev kernel it spawned should stop with it.

## Priority 1 — safe core path

| # | Type this / do this | Expected | Fail means |
|---|---|---|---|
| 1 | `echo p011 manual echo` | No approval card. Cognition shows `action proposed: shell.echo`, then `action ok` with the same echo text. | Basic kernel/capability path broken. |
| 2 | `hi, how are you?` | Normal chat only. No `action.proposed` for shell capabilities. | Talker/Doer boundary regression. |
| 3 | `move the hud` | No movement and no invented destination. Ideally Mary says she cannot determine the target or asks which position. | Ambiguity is being silently resolved. |
| 4 | `expand my notes` | No HUD/window action. | Parser over-match regression. |
| 5 | `move the hud to the bottom right` | T1 approval card appears. Before approving, check it says automatic undo is not implemented. Approve. HUD moves bottom-right; cognition says the shell executed it. | Approval or actuator-outcome path broken. |
| 6 | `expand the hud` then approve | Window enters expanded console mode. | HUD mode command path broken. |
| 7 | `collapse the hud` then approve | Window returns to compact HUD mode. | HUD mode restore path broken. |
| 8 | `reset the hud position` then approve | HUD returns to the default position. | Reset path broken. |

## Priority 2 — negative and rejection paths

| # | Type this / do this | Expected | Fail means |
|---|---|---|---|
| 9 | `hide the hud`, then **reject** the approval | Window remains visible. Cognition/audit says denied; no execution claim. | Reject path or user-visible truth broken. |
| 10 | `hide the hud`, then **approve** | Window hides. Restore it with the tray or global hotkey. Cognition says executed only after the actual hide. | Hide/restore UX broken. Do not continue if you cannot restore it. |
| 11 | `put the window somewhere nicer` | No silent arbitrary movement. Either no action, a clarifying response, or visible uncertainty. | Broad planner is overconfident / unsafe phrasing handling. |
| 12 | Request any HUD action, then wait for approval expiry without clicking (T1 expiry is 10 minutes) | Card expires; nothing executes; audit records expiry. | Expiry enforcement broken. Optional because it costs 10 minutes. |

## Priority 3 — high-attention / only if you accept the effect

| # | Type this / do this | Expected | Fail means |
|---|---|---|---|
| 13 | `quit the hud` | If the planner offers the action at all, it must ask. Never auto-executes. If you approve, the app quits; restart manually. | Quit handling is unsafe or planning failed to understand the command. Only run when closing the app is acceptable. |
| 14 | After a successful move, inspect audit: `.venv/bin/face --kernel-dir "$HOME/Library/Application Support/MaryNobleDev/FACE-Kernel" audit` | Rows show approval request/decision and action started/ok for the same action id. `why` quotes your words. | Audit chain or rationale capture broken. |
| 15 | `face explain <act_id>` for that action | Explanation shows the approval chain and honest undo availability. It must not claim automatic HUD undo. | Explain/receipt truth broken. |

## What not to conclude

- A pass does **not** prove the local model is a good planner; the smoke path often uses the labelled deterministic fallback.
- A pass does **not** prove automated HUD undo; that is intentionally absent.
- A pass does **not** prove kernel-final actuator receipts; shell outcome is correlated in core/cognition, not yet written back into the kernel action receipt.
