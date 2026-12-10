# 07 — Capabilities

Status: **Draft v0.1** · 2026-12-03 · Owner: Adam Gy. Nemes · Requirement prefix: `CAP`
SPEC trace: §8.1, §11, Q16
Depends on: [01](./01-data-model.md) (manifest, CallRequest/Result, receipt), [02](./02-kernel.md) (worker spawning, secrets, rate limits), [05](./05-senses.md) (EventKit act channel).
Feeds: 08 (generated capabilities), 15 (phases).

---

## 1. Purpose and scope

The capability folder contract, the worker runtime protocol, undo semantics, MCP wrapping, and the full builtin catalogue with per-capability manifests. A capability is the **only** way anything real happens (SPEC §3.2).

## 2. Responsibilities / non-responsibilities

**A capability MUST:** declare everything it needs in its manifest; implement `run` (+`undo` if reversible); pass its tests; produce a receipt for anything undoable; be idempotent when given an `idempotency_key`.
**MUST NOT:** read secrets/env/files outside what the manifest declares (enforced by sandbox + review); hold state between calls beyond its declared state file; execute other capabilities (only the kernel does that); write to the audit log directly.

## 3. Design

### 3.1 Folder contract (SPEC §8.1, made exact)

```
capabilities/<area>/<id>/           # area: builtin | generated | mcp
  capability.toml                   # manifest (01 §5) — validated at load
  run.py                            # async def run(ctx, args) -> Result dict
  undo.py                           # async def undo(ctx, receipt_data) -> dict   (required if reversible)
  schema/input.json                 # JSON Schema for args (validated by kernel pre-spawn)
  schema/output.json                # JSON Schema for output
  tests/                            # pytest; MUST exist and pass (kernel runs them at activation)
  README.md                         # what/why, written for Adam, plain language
  .state.json                       # kernel-owned runtime state (probation, counters) — NOT writable by worker
```

CAP-001: `run.py` interface (Python default; other languages possible via the same stdin/stdout protocol, 3.2):

```python
async def run(ctx: Context, args: dict) -> dict:
    # ctx.call_id, ctx.dry_run, ctx.secrets (declared only), ctx.progress(msg),
    # ctx.host_service(name, payload) — routed services below
    # return value MUST validate against schema/output.json
```

CAP-002: `dry_run`: when `ctx.dry_run` is true, the capability MUST compute everything except the side effect and return `dry_run_summary` instead. A capability that can't honestly dry-run declares `supports_dry_run=false` — and then can never get a standing order (DAT-026).
CAP-003: **idempotency**: the kernel passes `idempotency_key` when the core supplies one (retries). Receipts are keyed on it; a repeated call with the same key returns the original receipt without re-executing. Builtin writers implement it via the receipt store lookup **[ASSUMPTION — per-capability implementation detail, kernel provides helper]**.

### 3.2 Worker protocol

```
kernel → spawn: sandbox-exec -f worker.sb /usr/bin/env python3 run.py
stdin (json lines):  {"type":"call","token":"tok_…","args":{…},"dry_run":false,"secrets":{"x":"…"}}
                     then, per service request: {"type":"service_response","id":"srv_N","ok":true,"result":{…}}
                     or {"type":"service_response","id":"srv_N","ok":false,"code":"…","message":"…"}
stdout (json lines): {"type":"progress","message":"…"}*
                     {"type":"service_request","token":"tok_…","id":"srv_N","service":"eventkit.write","payload":{…}}*
                     {"type":"result","output":{…},"receipt_data":{…},"undo":{…}}  — exactly once, last line
                     or {"type":"error","code":"…","message":"…","user_message":"…"}
stderr → kernel log (capped)
```

CAP-011a: **service mediation**: `ctx.host_service(name, payload)` emits a `service_request` and awaits the
kernel's `service_response` on stdin. The kernel only serves services declared in the manifest `services` array;
an undeclared request is answered with `ok:false, code:"policy.denied"` and audited. Mediation never grants the
worker new channels — requests and responses travel on the existing stdin/stdout pipes, so the sandbox profile
is unchanged. `eventkit.write`/`eventkit.read` are routed to the helper act channel; a missing helper answers
`ok:false, code:"helper.unavailable"`.

CAP-010: the kernel validates: token matches the spawn, output validates against `schema/output.json`, result arrives within `timeout_s`. Violations ⇒ `cap.failed`/`cap.timeout`; misbehaving workers are killable at any time.
CAP-011: **host services**: some capabilities need things only the helper/kernel can do. They don't do it themselves — they call `ctx.host_service`:

| service | implemented by | used by |
|---|---|---|
| `eventkit.read/write` | helper act channel | calendar.*, reminders.* |
| `http.fetch` | kernel (binary network per Q23: if manifest network non-empty the worker may also fetch directly; the service exists for declared-host logging convenience) **[ASSUMPTION — simple version: workers with network do it directly; host service only for workers without network but one approved endpoint]** | web-ish capabilities |
| `notify.user` | kernel → bus | long-running capabilities |
| `vault.write` | core-side service via kernel relay | notes.* (keeps vault writes consistent with MEM-002 commits) |
| `player.play_uri` | helper act channel (Spotify AppleScript; helper owns the Automation TCC grant) | dj.play_next (direct handoff, [17](./17-dj-mode.md)) |

### 3.3 Undo

CAP-020: `receipt_data` is opaque capability JSON stored in the Receipt (01 §6). `undo.py` receives exactly that. Undoability windows are declared (`undo.expires_at` when known — e.g. you can't un-send). Undo execution is itself an audited capability call `<id>.undo` (01 §6 note) at the **same tier** as the original (undoing a delete is a create; undoing a send is impossible).
CAP-021: if a capability is deactivated/upgraded, old receipts still undo: the kernel keeps the last activated version of each capability in `capabilities/.archive/` for exactly this purpose **[ASSUMPTION]**.

### 3.4 MCP wrapping

CAP-030: an MCP server registers as one capability per exposed tool (`origin=mcp`, `output_trust=external` forced by schema, DAT/MCP rule). The kernel runs the MCP server as a supervised child with its own sandbox profile derived from the manifest; the worker shim translates `run` ⇄ MCP `tools/call`. MCP servers never get ambient network beyond their manifest (binary rule, Q23) and never get secrets not declared. **[ASSUMPTION — MCP is Phase 3+; the wrapper is designed here, built there]**

### 3.5 Lifecycle states

`present → validated (schemas+tests) → active | inactive → probation (generated only) → graduated`. Registry state lives in `FACE-Kernel/data/registry.json` [ASSUMPTION] + `.state.json` files; activation/deactivation are audited. Hot-load: capabilities reload without core restart (SPEC §8.2.7).

## 4. Builtin catalogue

Tier/domain per SPEC §11 and Q16 (v1 write scope = calendar, reminders, notes, plus user-approved shell self-control). `P` = phase.

### 4.1 `shell.*` — diagnostic and HUD control

#### `shell.echo`

| field | value |
|---|---|
| id | `shell.echo` |
| risk | **T0** reversible-vacuously (no side effect) |
| permissions | none |
| summary | Echo a short text back as a safe end-to-end diagnostic |
| implementation | sandboxed worker returns the validated text unchanged; no files, network, secrets, or UI control |
| notes | exists to prove the activation/execution/audit path without meaningful side effects; not a user-facing productivity feature |

#### `shell.hud`

| field | value |
|---|---|
| id | `shell.hud` |
| risk | **T1** reversible (moving windows is reversible; hide/quit are disruptive-but-harmless) [ASSUMPTION — could argue T0; T1 chosen because it manipulates your screen] |
| permissions | `shell.hud:write` |
| summary | Move/mode/hide/show/reset/quit the FACE HUD window |
| implementation | validated command → bus `ui.hud.command` → shell executes, outcome returns via `ui.hud.outcome` [FACE-LEGACY `hud.py` validation logic ported nearly verbatim — it is battle-tested] |
| notes | `quit` is **never** auto-approved (constraint forced in kernel: quit requires human even with standing order) [ASSUMPTION]. Undo is intentionally not claimed in P0.11: correct undo needs shell state capture (prior bounds/mode/visibility) in the receipt path and remains P1+ design work; until then `undo.py` is absent rather than pretending approximate inverses are truth. |

### 4.2 `shell.panel` (T1) — implemented P1.3, supersedes the `hover.browser` plan

| field | value |
|---|---|
| risk | T1 reversible (close/navigate panels; closing loses panel state — mild) |
| permissions | `shell.panel:write` |
| summary | Open/navigate/focus/mode/list/close floating web panels — Mary's merged HOVER windows |
| implementation | worker canonicalizes the legacy `browser.py` contract (action aliases, url/q validation); core dispatches `ui.panel.command` on the bus, the shell actuates on the merged panel windows and reports `ui.panel.outcome` — same pattern as `shell.hud`. youtube `q` resolution and duplicate-open suppression are execution-side in the shell (as legacy). The panel control API hardening (16-T4) is satisfied by the merged shell's bearer-token control server |
| network | `www.youtube.com` — actuator-side q-resolution scrape, not worker network |
| notes | v1 deviations, explicit not silent: `html`/pages.publish stays out (its own capability per spec/14); undo is absent for the same reason as `shell.hud` — bus-actuated capabilities have no undo dispatch path yet; the capability was named `shell.panel` rather than `hover.browser` because the merge retires the HOVER name (Adam 2026-12-10) |

### 4.3 `calendar.*` — domain calendar (SPEC §11 row 1)

| id | tier | reversible | notes |
|---|---|---|---|
| `calendar.list_events` | T0 | — | range query via EventKit read |
| `calendar.create_event` | T1 | yes (delete created event) | constraints-friendly: `calendar`, `invitees` empty-check etc. Supports `original_phrase`+`tz` (ARC-040) |
| `calendar.move_event` | T1 | yes | needs event ref |
| `calendar.cancel_event` | T1 | yes-ish (recreate from receipt data) | invitees on the event ⇒ forced T2 **per-call upgrade**: the kernel runs the manifest `escalation_probe` (DAT-111) — `eventkit.read kind=event` before the gate; `has_invitees` ⇒ effective T2. Decided 2026-12-10 (was spec/16 E2 open item) |
| `calendar.invite` | T2 | no | always asks |

### 4.4 `reminders.*` — domain reminders

| id | tier | notes |
|---|---|---|
| `reminders.list` | T0 | incl. due-today for morning brief |
| `reminders.create` | T1 reversible | |
| `reminders.complete` | T1 reversible (uncomplete) | |

### 4.5 `notes.*` — domain notes (vault)

| id | tier | notes |
|---|---|---|
| `notes.search` | T0 | FTS+vec over vault |
| `notes.read` | T0 | reads vault file; trust depends on frontmatter |
| `notes.create` | T1 reversible | into `Life/FACE/` or inbox path; commits per MEM-002 |
| `notes.append` | T1 reversible | append with provenance comment; respects DAT-082 (never overwrite Adam's) |

### 4.6 `activity.*` — domain activity (Phase 2)

| id | tier | notes |
|---|---|---|
| `activity.query` | T0 | "what was I doing" over timeline + summaries |
| `activity.summarize_range` | T0 | on-demand recap |

### 4.7 `files.*` — domain files (Phase 2)

| id | tier | notes |
|---|---|---|
| `files.read` | T0 | whitelisted dirs only — whitelist is policy, not manifest [ASSUMPTION] |
| `files.create`/`files.move` | T1 reversible | |
| `files.delete` | T2 | trash-only (never unlink), receipt = trash path for restore |

### 4.8 `mail.*` — domain mail (Phase 3)

| id | tier | notes |
|---|---|---|
| `mail.triage` | T0 | read/summarize; output external trust |
| `mail.draft` | T1 | creates draft only |
| `mail.send` | T2 | never standing-order-able unless narrow (Q26 allows narrow: e.g. 3 named recipients) |

Implementation source undecided in SPEC: Apple Mail via helper vs Gmail API (the AISecretary project used Gmail API + oauth — mined, not merged). **[OPEN-Q30 for you, default: Apple Mail via helper first since it's local and already granted]**

### 4.9 `contacts.read` (T0, Phase 2) · `browser_history.search` (T0, Phase 2 — via browser profile copies, [ASSUMPTION]) · `system.resources` (T0, port of legacy `resources.py` [FACE-LEGACY], expanded-mode dashboard) · `pages.publish` (T1, authored-html publishing extracted from legacy browser.py — used by hover.browser internally).

### 4.10 `dj.*` — domain music (Phase 2, spec in [17](./17-dj-mode.md))

| id | tier | reversible | notes |
|---|---|---|---|
| `dj.session` | T0 | — | start/stop DJ mode; start issues the S2 capture lease (SEN-013); only Mary's own mode changes |
| `dj.play_next` | T1 | yes (replay previous track, 10 min) | standing order from the one-time DJ envelope; pool-membership check inside the worker; network `api.spotify.com`, secret `spotify_refresh_token` |

### 4.11 `media.*` + `taste.import` — media analysis/editing (experimental, spec in [19](./19-ai-media-editor.md), unreviewed)

| id | tier | reversible | notes |
|---|---|---|---|
| `media.scan` | T0 | — | probe local media metadata/codecs/subtitles inside explicit input-dir whitelist |
| `media.index` | T1 | yes | create/update local media index/cache entries |
| `media.analyze` | T1 | yes | long-running local-first scene/audio/subtitle analysis; progress required; no network by default |
| `taste.import` | T1 | yes | imports user-supplied GPT/Trakt/playback/profile evidence as a draft taste-profile diff with provenance |
| `media.propose_edit` | T1 | yes | writes an edit proposal draft only; no playlist/render |
| `media.export_playlist` | T1 | yes | writes non-destructive playback plan/sidecar from an approved edit decision list |
| `media.render` | T1 | yes | renders approved edit decision list to a new output file; never overwrites source or existing output |

Policy domain: `media`, disabled until Q45–Q50 are decided. Local-only by default; external metadata providers are separate exact-host opt-ins. Originals are read-only inputs; destructive overwrite is forbidden by design, not just by policy.

## 5. Interfaces

Covered in §3. Registry RPC: `capability.list/describe/execute/dry_run/undo` (00 §8). Events: `action.proposed/result/undone` (00 §7.3).

## 6. State and storage

`.state.json` per capability (kernel-owned); receipts in audit; archive copies in `capabilities/.archive/`; registry json.

## 7. Failure modes

| Failure | Behavior |
|---|---|
| manifest invalid at load | capability inactive, error surfaced in health; system continues |
| worker crashes | `cap.failed`; counts toward capability error stats; probation unaffected (only successful uses decrement) |
| schema/output violation | treated as cap bug: failed + flagged in digest |
| panels unavailable | `shell.panel` reports honest failure note, never raises [FACE-LEGACY] |
| undo unavailable (expired) | plain answer + what manual steps remain |

## 8. Security and privacy

Per manifest + sandbox + Q23 binary network note. Capabilities returning external content force `external` trust. x-redact for secret-shaped args (DAT-032). The static manifest-vs-code check is in 08.

## 9. Acceptance tests

| ID | Test | Checks |
|---|---|---|
| CAP-T01 | every builtin: manifest validates, tests exist and pass in sandbox | CAP activation |
| CAP-T02 | dentist end-to-end: create → receipt → `face undo` removes it | SPEC §20 |
| CAP-T03 | idempotency: same key twice ⇒ one event | CAP-003 |
| CAP-T04 | dry-run creates nothing, returns summary | CAP-002 |
| CAP-T05 | worker exceeding timeout killed, audit correct | CAP-010 |
| CAP-T06 | capability with undeclared secret access attempt blocked by sandbox/review | static check (08) |
| CAP-T07 | deactivate capability then undo old receipt via archive | CAP-021 |
| CAP-T08 | tier upgrade: cancel event with invitees ⇒ T2 ask | §4.3 |
| CAP-T09 | quit never auto even with wildcard-ish order | §4.1 |
| CAP-T10 | MCP shim round-trips a test server (Phase 3) | CAP-030 |

## 10. Assumptions, uncertainty, open items

Assumptions: shell.hud=T1, quit never auto, archive-for-undo, tier_upgrades mechanism, files whitelist in policy, Apple-Mail-first.
Uncertainty: EventKit write granularity for Google-synced calendars (test on your machine); browser history access per-browser sandboxing of profiles.
Open: Q30 mail implementation source.

## 11. Decisions needed from Adam

Q30 (mail backend) — needed by Phase 3, not before.
