# 09 — Shell UI (FACE)

Status: **Draft v0.1** · 2026-12-03 · Owner: Adam Gy. Nemes · Requirement prefix: `SHL`
SPEC trace: §4 (shell), §5.4 (thought/mood display), §6.1 (indicator), §8.2.6 (cards), §10 (inbox), Q24
Depends on: [00](./00-architecture-and-contracts.md) (bus, approval surface), [04](./04-voice-loop.md) (playback), [07](./07-capabilities.md) (`shell.hud`).
Feeds: nothing downstream (terminal surface).

---

## 1. Purpose and scope

The Electron app you live with: what gets ported from the legacy FACE HUD, what changes (bus auth, approval mirrors, suggestion inbox, senses/mic indicators), and the hard-won macOS lessons that must not be rediscovered. One window, one renderer, one avatar [FACE-LEGACY].

## 2. Responsibilities / non-responsibilities

**Shell MUST:** render conversation, face, moods, audio; show approval mirrors (display-only — decisions route through kernel KUI, KER-042); show senses/mic state truthfully **as reported by kernel events**; implement playback interruption; own mic capture (Q24); execute validated `shell.hud` commands; never trust its own rendering for security (kernel binds payloads).
**MUST NOT:** talk to the kernel's capability paths directly; hold secrets; decide anything about policy; execute raw HTML/JS from event payloads.

## 3. Design

### 3.1 What ports verbatim or near-verbatim [FACE-LEGACY]

| Legacy piece | Fate |
|---|---|
| `desktop/main.js` window mechanics | port: frameless transparent window, screen-saver always-on-top, all-Spaces + fullscreen recipe, `assertSpaceFlags` re-assertion pattern (from HOVER too), compact/expanded single-window mode switching, position persistence, tray menu + color system, single instance lock, `ELECTRON_RUN_AS_NODE` guard, global summon hotkey Control+Alt+Space |
| `web/index.html`/`app.js` avatar | **ported P1.3+ (2026-12-10): TalkingHead 1.8 + avaturn.glb vendored in `shell/renderer`, cyberpunk lighting, mood from bus events, cursor-gaze, compact=head/expanded=upper; wireframe canvas kept as fallback** — still open: lipsync/TTS wiring, webcam face-tracking, gallery picker, render-loop power management |
| keyboard/focus fixes | port exactly: `app.dock.show()` ordering, `acceptFirstMouse`, permission handlers, the `onkeydown` boolean trap lesson (never `=> cond && fn()`) |
| offline page | port: shown when bus unreachable |

SHL-001: the migration rule from legacy: **behavior first, redesign never** — visual/interaction redesigns are out of scope for the port; new elements (cards, inbox, indicators) slot into the existing panel system.

### 3.2 What changes

| Area | Legacy | New |
|---|---|---|
| backend connection | open WS `/ws` | token + subprotocol auth (ARC-021/022); token from main process via `faceShell.getBusToken()`; reconnect with `sync {since_seq}` (ARC-025) |
| LLM reply handling | `reply` blob | event-driven `turn.*` stream; cognition panel per event |
| audio | `audio` events same shape | same, + playback interruption (VOI-020/023) and stale-turn discard |
| approvals | none | mirror cards (below) |
| senses/mic | none | indicators (below) |
| suggestions | none | inbox panel |

### 3.3 Approval mirror cards

SHL-010: cards render **kernel-provided fields only** (`summary_plain`, `facts[]`, `risks[]` verbatim, `undo_hint`); model-authored text appears in a visually separate, labeled "Mary says" block (DAT-060). Buttons: Approve / Reject / Ask for changes (+ optional reason). Actions call `approval.respond` over **KUI** — the shell main process holds a KUI session token read from `FACE-Kernel/run/ui.token` (0600; core can't read it, ARC-006) [ASSUMPTION — mechanism: main process bridges; renderer never touches KUI directly].
SHL-011: T3 requests **do not appear as actionable in the HUD** (Q18-A): the card shows "use the approver panel or Telegram" with a button that *summons* the approver panel. This is deliberate friction, not a bug.
SHL-012: `shell/approval/` code paths are high-attention in review and excluded from auto-merge (WRK-003).

### 3.4 Indicators

| Indicator | Source of truth | Rendering |
|---|---|---|
| senses active (S0/S1/S2) | `sense.indicator` events (kernel/policy state) | small eye icon on the avatar frame; paused-by-denylist state distinguishable |
| mic | `voice.mic` events | mic dot: off / ptt-armed / wake-armed / listening / muted-by-call-app |
| brain/route | `system.hello` + `turn.*` model info | legacy brain indicator kept |
| safe mode/degraded | `system.health` | persistent banner |

SHL-020: because indicators live in Zone 1 (Q24 consequence), the mitigation is: the data comes from kernel events, so a self-edit would have to *hide* rather than *forge* state — and shell edits are high-attention review items. Honest residual risk ledgered in 16 §3.1.

### 3.5 Suggestion inbox

SHL-030: panel section listing suggestions (`suggestion.created`): reason, age, accept/dismiss buttons. Dismiss optionally captures a reason (feeds dismissal learning, 10). Badge count respects interruption budget — inbox is passive, never sound.

### 3.6 Cognition panel and audit visibility

Legacy thought log extended: each turn shows mood, model/route (+fallback flag), actions with their `why`, uncertainty list, capability outcomes. "Why did you do X" deep-link queries `audit.explain` and renders the record chain (12). Everything personal stays local — the panel is Mac-only surface.

### 3.7 Panel windows (merged HOVER, implemented P1.3)

The standalone HOVER app is merged into this shell (Adam 2026-12-10, superseding the spec/14 "separate app" note): one Electron process, one tray icon. Panels are additional frameless webview windows managed by `shell/panels.js`; the shared window mechanics (spaces recipe, always-on-top, activation) live in `shell/windowKit.js` and serve both the HUD avatar and panels. Panels are driven two ways:

- by Mary: the `shell.panel` capability (T1) — worker canonicalizes, core emits `ui.panel.command`, the shell actuates and reports `ui.panel.outcome`. This is what makes panels Mary's interface rather than a side app: she can open/navigate/close them as governed actions with audit and standing orders.
- externally: the token-authenticated control server (127.0.0.1:8791, bearer token in userData 0600 — the 16-T4 hardening, carried over) for the placement engine (spec/20) and automation. Narrow routes only; no arbitrary JS execution.

Invariants kept from both ancestors: webview only inside panels, never the main HUD; ghost (click-through) always has two escape hatches (tray checkbox + Control+Alt+G); panel ipc uses the `panel:*` namespace so it can never collide with the HUD's `shell:*` channels.

## 4. Interfaces

| Interface | Shape |
|---|---|
| bus | 00 §6/§7 topics; subscription profile `shell` |
| KUI bridge | main process → `kernel-ui.sock` |
| mic capture | renderer getUserMedia (Q24), chunks → `user.audio` |
| hud commands | execute `ui.hud.command` events through validated legacy logic, report `ui.hud.outcome` |

## 5. State and storage

`~/Library/Application Support/FACE HUD/state.json` equivalent (window pos, colors, mode) [FACE-LEGACY]. Everything else is server-side. No conversation copy in the shell beyond session memory.

## 6. Failure modes

| Failure | Behavior |
|---|---|
| bus disconnect | offline page/state, exponential reconnect + resync |
| kernel down (core up) | banner "safe mode — actions unavailable"; chat may still work read-only |
| token stale after reboot | re-read token file; never cache beyond boot |
| control server port taken | panels work; external automation offline, error logged |

## 7. Security and privacy

- no remote content in the shell window (local origin only; CSP) [ASSUMPTION]; webview only inside HOVER panels, never the main HUD [FACE-LEGACY consistent].
- token handling per ARC-021; renderer gets token via preload, never persisted to disk by renderer.
- approval buttons can't approve T3 (structural — no such code path).

## 8. Configuration

Colors/mode/gaze in state.json + `face.toml` persona-linked pieces. Hotkeys fixed in code with policy override only for the kill-switch (kernel side).

## 9. Acceptance tests

| ID | Test | Checks |
|---|---|---|
| SHL-T01 | cold start: backend spawning, single window/avatar, position restore | legacy parity |
| SHL-T02 | reconnect resync: kill core mid-turn, no duplicate/gapped events | ARC-025 |
| SHL-T03 | approval card renders kernel fields; "Mary says" separated; T3 shows summon-only | SHL-010/011 |
| SHL-T04 | indicators track kernel events incl. denylist pause and call-app mute | SHL-020 |
| SHL-T05 | barge-in: playback stops ≤150 ms, stale audio discarded | VOI-020/023 |
| SHL-T06 | bus auth: foreign origin/tab can't connect | ARC-021/022/023 |
| SHL-T07 | hide/quit deferral until speech completes [FACE-LEGACY] | legacy parity |
| SHL-T08 | hud command validation rejects malformed exactly as legacy tests | port parity (`hudControl.test.js`) |
| SHL-T09 **M** | fullscreen/Spaces stickiness soak test on your Mac | legacy lesson |
| SHL-T10 | no remote origins loaded in main window (CSP test) | §7 |

## 10. Assumptions, uncertainty, open items

Assumptions: KUI bridge in main process; hover token file sharing; no visual redesign.
Uncertainty: none new beyond legacy-known macOS flakiness ([U-4] adjacent).
Open: exact inbox placement in compact HUD mode (UI detail, decide during implementation with screenshots).

## 11. Decisions needed from Adam

None blocking.
