# 00 — Architecture and Cross-Cutting Contracts

Status: **Draft v0.1 — awaiting Gate 1** · 2026-12-03 · Owner: Adam Gy. Nemes · Requirement prefix: `ARC`
SPEC trace: §3, §4, §4.1, §4.2, §5.3 (enforcement), §8.4, §8.5, §9, §13, §19
Depends on: nothing. Everything else depends on this. Shapes referenced here (`ActionRecord`, `CallRequest`, …) are defined in [01](./01-data-model.md).

> Numbering extends the template in [README §4](./README.md): this doc has sections 1–18 instead of 1–11 because it carries the cross-cutting contracts.

---

## 1. Purpose and scope

Fix, before any subsystem is specified:

1. **Who may change what** and **what physically stops them** (zones, §3).
2. **Which processes exist** and how they may talk (§2, §4).
3. **The two shared interfaces**: the event bus (§6–7) and the kernel RPC (§8).
4. **Cross-cutting conventions**: IDs, errors, versioning, filesystem layout, config, budgets (§10–13).

Out of scope here: what each subsystem does inside (docs 02–12).

---

## 2. System overview

### 2.1 Context

```
                         ┌──────────────── Adam ─────────────────┐
                         │ voice · text · hotkey · Telegram      │
                         └───┬──────────────┬───────────────┬────┘
                             │              │               │ (HTTPS, outbound only)
                 ┌───────────▼───┐   ┌──────▼───────┐   ┌───▼────────────┐
                 │ face-shell    │   │ face-approver│   │ face-telegram  │
                 │ Electron HUD  │   │ AppKit panel │   │ bot bridge     │
                 │ Zone 1        │   │ Zone 0       │   │ Zone 0 (appr.) │
                 └───────┬───────┘   └──────┬───────┘   └───┬────────────┘
                bus (WS, token)             │ kernel-ui.sock │
                         │                  │                │
 ┌───────────────────────▼──────┐    ┌──────▼────────────────▼──────────────┐
 │ face-core  (sandboxed)       │    │ face-kernel                          │
 │ Talker · Doer · Router       │◄──►│ policy · approvals · audit · secrets │
 │ Memory · Proactive · Bus     │ UDS│ model gateway · egress proxy         │
 │ Zone 1                       │    │ worker spawner · watchdog · workshop │
 └───────────┬──────────────────┘    │ Zone 0                               │
             │ socketpair            └───┬───────────┬─────────────┬────────┘
 ┌───────────▼───────────┐      socketpair│           │socketpair   │ spawns
 │ face-voice (sandboxed)│        ┌───────▼──────┐ ┌──▼──────────┐ ┌▼──────────────┐
 │ STT · TTS · ack cache │        │ face-helper  │ │ capability  │ │ coder (Devin  │
 │ Zone 1                │        │ Swift: TCC,  │ │ workers     │ │ CLI) in       │
 └───────────────────────┘        │ AX, SCK, EK, │ │ Zone 2      │ │ worktree box  │
                                  │ Vision, mic  │ └─────────────┘ └───────────────┘
                                  │ Zone 0       │
                                  └──────────────┘
```

### 2.2 Components

| Process | Zone | Language | Started by | Listens on | Restart owner | Notes |
|---|---|---|---|---|---|---|
| `face-kernel` | 0 | Python 3.12 (decided Q19) | launchd LaunchAgent `ai.face.kernel` (KeepAlive) | UDS `kernel-ui.sock` (0600) | launchd | Tiny by rule: no model logic, no UI, no business logic. Also contains the model gateway, egress proxy, worker spawner, workshop runner, watchdog as in-process modules. |
| `face-core` | 1 | Python 3.12 | kernel | WS `127.0.0.1:8000/bus` + static files [FACE-LEGACY] | kernel watchdog | The brain. Runs under macOS sandbox profile `core.sb` (§3.3). No secrets. Cannot spawn capability workers or reach the network directly. |
| `face-voice` | 1 | Python 3.12 | kernel | none (inherited socketpair to core) | kernel | STT (faster-whisper), TTS (Kokoro), ack cache playback assets. Split from core for crash isolation and RAM control **[ASSUMPTION]**. |
| `face-shell` | 1 | Electron 33+ | launchd LaunchAgent `ai.face.shell` | none | launchd | One window, one renderer, one avatar [FACE-LEGACY]. Connects to the bus. |
| `face-approver` | 0 | Swift (AppKit) | kernel on demand | none (connects to `kernel-ui.sock`) | kernel | Kernel-owned approval surface for T3 (and T2 if Q18-B). See §9. |
| `face-helper` | 0 | Swift | kernel | none (two inherited socketpairs: `read`, `act`) | kernel | Holds macOS privacy grants (TCC): EventKit, Accessibility, Screen Recording, Microphone. Zone 0 because grants attach to its code signature (decided Q21). |
| `face-telegram` | 0 (approval path) / 1 (chat path) | Python 3.12 | kernel | none; outbound HTTPS to Telegram only | kernel | See doc 11. Approval transport is Zone 0; conversational relay is Zone 1 code behind it. **[ASSUMPTION]** |
| capability worker | 2 | any (Python default) | kernel, one per call | none (inherited socketpair) | n/a (short-lived) | Sandboxed, token-scoped, no secrets unless the manifest grants them. |
| coder | — | Devin CLI (external) | kernel workshop runner | none | n/a | Write allowlist = one worktree. No network except its vendor endpoint via egress proxy. |

### 2.3 Non-goals (SPEC §19, made structural)

- Not multi-user, not cloud-hosted. All listeners bind to loopback or UDS. `ARC-001`: no process MAY bind a non-loopback address.
- Not an autonomous agent. `ARC-002`: any T2/T3 execution without a recorded human approval or an unexpired standing order that explicitly covers it MUST be impossible, not merely discouraged.
- Kernel is never self-edited. `ARC-003`: no workflow in this system produces a diff against Zone 0 paths that is *applied* without a human running the install step by hand (§3.2).

---

## 3. Zones and enforcement

SPEC §4.1 defines the zones. This section says what *enforces* them. A rule without an enforcement row is a promise, not a rule (SPEC §8.5).

### 3.1 Zones

| Zone | Contents | Changed by | Gate |
|---|---|---|---|
| **0 Kernel** | `face-kernel`, `face-approver`, `face-helper`, protected-path list, policy files, `core.sb`/`worker.sb`/`coder.sb` sandbox profiles, launchd plists, workshop runner | Adam only, by hand | filesystem + sandbox (§3.2–3.3) |
| **1 Core** | `face-core`, `face-voice`, `face-shell`, conductor/roles/router/memory/proactive, UI | FACE via workshop | tests + eval + Challenger + Adam (or the auto-merge lane, doc 08) |
| **2 Capabilities** | `capabilities/**` | FACE via workshop | tests + sandbox dry-run + Challenger + Adam; probation |
| **3 Data & persona** | memory notes, preferences, persona prompt, routines | FACE directly | logged, versioned, revertible |

### 3.2 The kernel install model **[DECIDED Q17: uchg + sandbox denial]**

Problem found: SPEC Q7 chose `chflags uchg` + separate dir. **(Q17 decided 2026-12-03: the design below — uchg + sandbox denial — is adopted.)** `uchg` is a user-immutable flag; **any process running as the same macOS user can clear it** (`chflags nouchg`) unless something stops it. `face-core` runs as that user and is Zone 1 (self-editable). So `uchg` alone protects the kernel from *accidents*, not from a core that has been edited to remove it. SPEC Q7 already notes it does not stop malware as your user; the new point is that the *assistant's own core* is in the same position.

Design that keeps Q7 and closes the gap:

| ID | Requirement |
|---|---|
| ARC-004 | **Repo copy vs installed copy.** Kernel source lives in the repo at `kernel/` (reviewed, versioned). The **running** kernel is an *installed copy* at `~/Library/Application Support/FACE-Kernel/bin/`. Nothing runs from `kernel/` in the repo. |
| ARC-005 | The installed copy and its sandbox profiles carry `uchg` (Q7). Installing = a script **Adam runs by hand**: `nouchg` → copy → verify hash against signed manifest → `uchg` → restart kernel. FACE never invokes it. |
| ARC-006 | `face-core`, `face-voice`, workers and the coder run under sandbox profiles that **deny**: `file-write*` and `file-write-flags` anywhere under `FACE-Kernel/`; exec of `/usr/bin/chflags`, `/bin/chmod`+`chown` on that tree; connect to `kernel-ui.sock`; read of `FACE-Kernel/run/*`. (Profile syntax in doc 02.) |
| ARC-007 | Repo `kernel/` changes made by FACE are inert until installed. The workshop MUST reject (not flag) any diff touching `kernel/**`, `helpers/macos/**`, or `**/*.sb` (see protected paths, doc 02). |
| ARC-008 | A kernel self-test at every start verifies: installed manifest hash matches, `uchg` set, sandbox profiles for children loaded. Mismatch → kernel refuses to start the core and notifies Adam. |

Residual risk, stated plainly: malware or a human-approved bad change running **outside** these sandboxes as your user can still defeat Zone 0. Alternative (stronger, more work): a dedicated macOS user `_face_kernel` owning `FACE-Kernel/`. Default here: sandbox + uchg; the dedicated user is left as an upgrade path. (decided Q17: this model).

### 3.3 Sandbox profiles

| Profile | Applies to | Writes allowed | Network | Notes |
|---|---|---|---|---|
| `core.sb` | `face-core`, `face-voice` | `FACE/` data dir, vault `Life/FACE/`, logs | loopback only; UDS to kernel (inherited fd only) | cloud calls go through kernel model gateway |
| `worker.sb` | capability worker | worker temp dir + manifest-declared paths | binary allow/deny outbound (Q23: no per-host runtime enforcement) | `network` hosts in manifest enforced at activation review only |
| `coder.sb` | Devin CLI | exactly one worktree + its own temp | egress proxy only, vendor hosts | no read of `FACE-Kernel/`, no Keychain |

`sandbox-exec` is deprecated but functional; strength against a malicious (as opposed to buggy) component is **[U-03]**. `ARC-009`: sandbox profiles MUST be generated by kernel code from the policy file, not hand-assembled by core.

### 3.4 Enforcement matrix

| Invariant | Mechanism | If bypassed |
|---|---|---|
| Core cannot run tools directly | no exec of worker binaries allowed by `core.sb`; workers spawn only from kernel | A core edit could add shell calls → tests (`QUA`) assert `core.sb` blocks `execve` of anything outside allowlist |
| Core never sees secrets | secrets only in Keychain items readable by kernel/helper; never in env or files readable by core | Leak of keys via logs → kernel scrubs logs, never passes keys to core |
| Cloud calls obey data-class rules | model gateway in kernel (§4, **[DECIDED Q20: yes]**) | Without a gateway, a self-edit could send `personal` data to cloud |
| Approvals are human | approval decisions accepted only from `kernel-ui.sock` clients with a valid session (approver / shell / CLI) or Telegram allowlisted user; payload-hash-bound, single-use (§9) | forged approvals |
| Audit is append-only | kernel is the only writer; SQLite triggers reject UPDATE/DELETE; hash chain (01 §13) | tamper → chain verify fails at start and nightly |
| Coder confined | `coder.sb` write allowlist | escapes → protected-path diff gate rejects; Adam reviews diff |
| Policy not editable by core | policy file in `FACE-Kernel/policy/`, writable by kernel only; core can only `policy.draft` | n/a |

---

## 4. Channels and trust boundaries

**ARC-010 — Spawn-and-pass rule.** Privileged channels MUST NOT be filesystem endpoints. The kernel creates `socketpair()`s and passes the child end as an inherited file descriptor at spawn. Only two listening endpoints exist in the whole system: the bus (core, loopback WS) and `kernel-ui.sock` (kernel, UDS).

| Channel | Endpoints | Transport | Auth | Direction |
|---|---|---|---|---|
| **K-CORE** | kernel ⇄ core | inherited socketpair, framed JSON-RPC 2.0 (§8) | fd possession | both |
| **K-VOICE** | core ⇄ voice | inherited socketpair, framed binary+JSON | fd possession | both |
| **K-HELPER-READ** | core ⇄ helper | inherited socketpair (read-only API: S0/S1 context, mic frames per policy) | fd possession; helper rejects write methods on this channel | helper → core mostly |
| **K-HELPER-ACT** | kernel ⇄ helper | inherited socketpair (EventKit writes, AX actions, …) | fd possession (core never receives this fd) | kernel → helper |
| **K-WORKER** | kernel ⇄ worker | inherited socketpair; one call-token per call | fd + single-use token | kernel → worker, worker → kernel (egress, host services) |
| **BUS** | shell ⇄ core | WebSocket `ws://127.0.0.1:8000/bus` | token + Origin check (§6.3) | both |
| **KUI** | approver/shell(approval)/CLI ⇄ kernel | UDS `kernel-ui.sock`, framed JSON-RPC | session token minted by kernel, delivered to approver at spawn; shell/CLI get a token file readable only by the user (`FACE-Kernel/run/ui.token`, denied to core by `core.sb`) | both |
| **TG** | face-telegram ⇄ Telegram | outbound HTTPS | bot token (Keychain, kernel-held); chat allowlist = Adam's user ID | both |
| **EGRESS** | worker/coder/gateway ⇄ internet | direct (workers: binary allow/deny per manifest; Q23) | — | outbound |

**ARC-011 — Trust labels travel with data.** Every item of context handed to a model or a capability carries `trust ∈ {user, own_memory, external}` and `sensitivity ∈ {secret, personal, public}` (01 §2). Labels are set at the *source* (senses, capability output declarations, user input), never by the model.

**ARC-012 — Model gateway (Q20 decided 2026-12-03: yes).** All model calls (local and cloud) go through `model.complete/stream` on the kernel. The kernel (a) holds cloud API keys, (b) refuses a request whose max `sensitivity` exceeds the route's allowance under current policy (Q3: `personal` → cloud only for sources the user opted in), (c) appends a `ModelCallRecord` ("which model saw what", SPEC §5.3), (d) enforces monthly budget caps (SPEC §18). Routing *choice* stays in core (Zone 1); *enforcement* is in the kernel. Cost: one extra local hop (target < 5 ms). **The gateway itself needs network access; it is the one kernel component allowed outbound, restricted to configured model endpoints as far as the kernel's own launch environment allows.**

**ARC-013 — Worker network model (Q23 decided 2026-12-03: no egress proxy — Adam accepted the trade-off).** A worker's network is **binary**: if its manifest `network` list is non-empty, the sandbox allows outbound networking; if empty, the sandbox denies all networking. The `network` host list is enforced **only as a contract reviewed at activation** (static check in the workshop), not at runtime: a network-capable worker can technically reach any host. No per-request egress audit exists. This trade-off was made knowingly by the client and is recorded in doc 16. The coder's network stays limited to its vendor endpoints as far as `coder.sb` can express it (IP/port level).

**ARC-014 — Telegram content rule (Q13).** Events with `sens = personal` MUST NOT be delivered to `face-telegram`. Enforcement is at the bus-to-Telegram filter *and* re-checked in the kernel for approval prompts: prompt text for Telegram is built from `ApprovalRequest.summary_public` (01 §9), never from raw args.

---

## 5. Lifecycle

### 5.1 Startup order

| Step | Action | Success criterion | On failure |
|---|---|---|---|
| 1 | launchd starts `face-kernel` | kernel self-test passes (ARC-008) | stay up in **safe mode** (no core, approver + CLI only), notify |
| 2 | kernel verifies audit chain tail, opens `audit.db` | chain head matches | safe mode; flag `audit.integrity` |
| 3 | kernel loads policy; generates sandbox profiles | policy validates against schema (01 §8) | fall back to last-good policy; if none, deny-all policy |
| 4 | spawn `face-helper`; request `helper.ping` | answer < 2 s | continue degraded (no senses, no EventKit); notify |
| 5 | spawn `face-core` with K-CORE, K-HELPER-READ, K-VOICE fds | core sends `core.ready` ≤ 30 s | roll back to `known-good` tag (§5.3) |
| 6 | spawn `face-voice` | `voice.ready` (models warm) | core runs text-only; Talker says so |
| 7 | launchd starts `face-shell` (independent) | bus connects | shell shows offline page [FACE-LEGACY `offline.html`] |
| 8 | kernel starts `face-telegram` if configured | `getMe` ok | log, continue |

`ARC-015`: core MUST become **responsive to typed input before voice models finish warming** (legacy lesson: warm in background, `HF_HUB_OFFLINE=1` once cached) [FACE-LEGACY].

### 5.2 Health

- Core sends `health.report` to kernel every 5 s: `{bus_up, router_ok, t0_roundtrip_ms, queue_depths}`.
- `ARC-016` Kernel declares core **unhealthy** after 3 missed reports or `t0_roundtrip_ms` timeout; restarts it. Restart limit: > 3 restarts in 5 min ⇒ stay on `known-good`, mute all self-edit activity, notify (SPEC §8.4).
- Kernel's own health is watched by launchd (`KeepAlive`). `ARC-017`: kernel crash MUST NOT lose pending approvals; they persist in `audit.db` (01 §13) and are re-presented.

### 5.3 Known-good and rollback

`known-good` is a git tag in the repo pointing at the last revision that passed the health check after a restart. Kernel tags it only after health passes (SPEC §8.4). Rollback = `git checkout known-good` of Zone 1/2 paths into the run tree via the kernel, never the reverse. Detail in 02 / 08.

### 5.4 Shutdown

Order: shell UI notified → core drains in-flight Doer tasks (≤ 5 s, then cancel) → voice → helper → workers killed → kernel flushes audit and exits. `ARC-018`: audit records for in-flight actions MUST be written before exit, with `status = "interrupted"`.

### 5.5 Safe mode

Kernel + approver + `face` CLI only. No model calls, no senses, no capabilities except read-only audit/undo. Always reachable via the menu-bar item and CLI. Purpose: Adam can always inspect, undo, and fix, even when the core is broken.

---

## 6. Event bus

### 6.1 Roles

The bus is the **UI/core** interface (shell ⇄ core, and core ⇄ Telegram relay). It is *not* the way to execute capabilities (that is kernel RPC) and carries **no secrets** (`ARC-019`).

### 6.2 Envelope

```json
{
  "v": 1,
  "kind": "event",
  "id": "evt_01JEXAMPXE0000000000000000",
  "seq": 4821,
  "ts": "2026-12-03T14:02:11.123Z",
  "topic": "turn.say",
  "conv": "conv_01J…",
  "turn": "turn_01J…",
  "cause": "evt_01J…",
  "trust": "own_memory",
  "sens": "personal",
  "data": {}
}
```

| Field | Rule |
|---|---|
| `v` | Protocol version, integer. `ARC-020`: receivers MUST reject unknown major `v`. |
| `kind` | `event` (server→client), `command` (client→core), `ack` / `error` (core→client reply to a command, carrying `cmd` id). |
| `seq` | Per-connection monotonically increasing server sequence. |
| `topic` | `<namespace>.<name>`; see §7. |
| `cause` | Optional id of the event/command that led to it. Powers replay and "why did you do that". |
| `trust`, `sens` | Labels per ARC-011. **Required** on every event whose `data` can contain user content. |

Commands:

```json
{"v":1,"kind":"command","id":"cmd_01J…","name":"user.text","data":{"text":"put dentist next Thursday 3pm"}}
{"v":1,"kind":"ack","cmd":"cmd_01J…"}
{"v":1,"kind":"error","cmd":"cmd_01J…","error":{"code":"core.busy","message":"…","retryable":true}}
```

### 6.3 Delivery and security

| ID | Requirement |
|---|---|
| ARC-021 | **Auth (Q22 decided 2026-12-03: yes).** Bus handshake MUST present `Sec-WebSocket-Protocol: face.bus.v1, token.<hex>` where the token is minted by the kernel per boot. The Electron main process reads it from `FACE/run/bus.token` (0600) and exposes it to the page via `faceShell.getBusToken()`. [FACE-LEGACY: today's `/ws` has no auth and no Origin check; any web page open in any browser could drive the assistant.] |
| ARC-022 | The core MUST reject WebSocket upgrades whose `Origin` is neither absent (native client) nor the core's own origin. |
| ARC-023 | A plain browser tab (no token) MUST NOT be able to connect. A `--dev-open-bus` flag may relax this on loopback in a dev build only; it MUST NOT be settable by the core at runtime. |
| ARC-024 | **Ordering.** Per-connection FIFO. Events sharing a `turn` are delivered in emission order. |
| ARC-025 | **Reliability.** At-most-once to a live connection. The core keeps a ring buffer of the last 1000 events (or 5 minutes); `command: sync {since_seq}` replays them. Anything older MUST be refetched from the timeline DB. |
| ARC-026 | **Backpressure.** Per-connection outbound queue capped at 256 events; audio chunks are droppable only for `voice.tts.audio` (never for `approval.*`, `task.*`). Overflow ⇒ disconnect with code 4008 and client resync. |
| ARC-027 | **Fan-out.** All connections observe one shared conversation (as today) [FACE-LEGACY], but each connection has a **subscription profile**: `shell` (all non-secret), `telegram-relay` (filters out `sens=personal`, ARC-014). |
| ARC-028 | `sens = secret` events MUST NOT exist on the bus. Anything labelled secret is dropped at the source and counted in `system.redaction`. |
| ARC-029 | `data` payload max 256 KiB (audio chunks ≤ 64 KiB). |

Static assets (`/index.html`, `/pages/*`) continue to be served by the core on the same origin with `Cache-Control: no-cache` [FACE-LEGACY]. HOVER panels pointing at `http://localhost:8000/pages/…` keep working; `pages/` content is **external-trust** by definition (model-authored HTML) and MUST be served with a CSP that blocks network and scripts **[ASSUMPTION]**.

---

## 7. Event catalogue (bus)

Payload shapes are in 01 §4–§16; this is the *index* of what exists. Direction: **S→C** server to client, **C→S** command.

### 7.1 System

| Topic | Dir | Purpose | Payload (01) |
|---|---|---|---|
| `system.hello` | S→C | after connect: versions, brain/model, budgets, feature flags (`ready` of legacy) | `Hello` |
| `system.health` | S→C | kernel/core/helper/voice states, safe-mode, degraded reasons | `HealthState` |
| `system.redaction` | S→C | "N items dropped as secret" counter (no content) | `{count, source}` |
| `system.shutdown` | S→C | going away, reconnect hint | — |

### 7.2 Conversation and voice

| Topic | Dir | Purpose |
|---|---|---|
| `user.text` | C→S | typed message |
| `user.audio` | C→S | binary mic chunk stream (until voice moves behind helper, doc 04) |
| `user.barge_in` | C→S/S→C | user spoke over Mary; stop speech |
| `user.cancel` | C→S | "never mind" — cancel current Doer task(s) |
| `user.wake` | S→C | wake word fired (from helper path) |
| `voice.stt.transcript` | S→C | recognized text |
| `voice.ack` | S→C | pregenerated ack/filler played (id of the phrase, mood) |
| `voice.tts.audio` | S→C | audio chunk + word timings (legacy `audio`) |
| `voice.tts.done` | S→C | legacy `done` |
| `voice.mic` | S→C | mic state `off | ptt | wake_armed | listening | muted(call-app)` — drives the avatar indicator |
| `turn.started` / `turn.say` / `turn.mood` / `turn.thought` / `turn.uncertainty` / `turn.completed` / `turn.failed` | S→C | streaming of a `TurnOutput` (01 §4) split by field |
| `status.state` | S→C | `idle | transcribing | thinking | speaking` (legacy `status`) |

### 7.3 Tasks and actions

| Topic | Dir | Purpose |
|---|---|---|
| `task.created` / `.progress` / `.completed` / `.failed` / `.cancelled` | S→C | Doer tasks (`DoerTask`, 01 §11.3); `progress.status_line` is the coarse string the Talker can paraphrase |
| `action.proposed` | S→C | a capability call planned (with `why`, tier, dry-run summary) |
| `action.result` | S→C | `ActionRecord` summary after kernel returns |
| `action.undone` | S→C | an undo ran |

### 7.4 Approvals and policy

| Topic | Dir | Purpose |
|---|---|---|
| `approval.requested` | S→C | **display-only mirror** (the authority is the kernel, §9) |
| `approval.decided` / `approval.expired` | S→C | outcome |
| `policy.draft` | S→C | plain-language diff of a drafted policy change (T3 card) |
| `policy.changed` | S→C | applied/narrowed; new policy version |

### 7.5 Senses, memory, proactivity

| Topic | Dir | Purpose |
|---|---|---|
| `sense.indicator` | S→C | which of S0–S3 are live, per-app denylist hit (name only, never content) |
| `sense.context` | S→C | S0 summary (app/title) when it changes — personal; shown in UI, not Telegram |
| `memory.written` / `.deleted` | S→C | provenance-bearing notification (Zone 3 visibility) |
| `suggestion.created` / `.accepted` / `.dismissed` | both | suggestion inbox |
| `proactive.speak` | S→C | Mary-initiated line (callback / brief) with its interruption-budget charge |

### 7.6 Workshop and self-edit

| Topic | Dir | Purpose |
|---|---|---|
| `workshop.proposal.created` / `.stage` / `.review` / `.decided` | S→C | pipeline progress (doc 08) |
| `selfedit.merged` / `.rolledback` / `.digest` | S→C | auto-merge lane digest and reverts |

### 7.7 UI control

| Topic | Dir | Purpose |
|---|---|---|
| `ui.hud.command` | S→C | execute a validated HUD command in the shell (result of capability `shell.hud`) [FACE-LEGACY `hud`] |
| `ui.hud.outcome` | C→S | executed / rejected + reason (visible in cognition panel) |
| `ui.panel.note` | S→C | `[browser] …` outcome note for `hover.browser` [FACE-LEGACY] |

`ARC-030`: topics are a closed set. Adding a topic is a normal change to this doc **and** to `01` payloads; the core MUST refuse to emit unknown topics (checked in tests, QUA).

---

## 8. Kernel RPC

JSON-RPC 2.0, length-prefixed frames (4-byte big-endian length + UTF-8 JSON). Server-initiated notifications and streaming use `method` with no `id`.

`ARC-031`: every method has an **ACL by channel** (table below). A call on a channel not in the ACL → `policy.denied`. The core channel (`K-CORE`) can never call `approval.respond`.

| Method | Channels | Purpose | Notes |
|---|---|---|---|
| `session.hello` | all | version negotiation, capabilities | returns `kernel_version`, `schema_versions` |
| `health.report` | K-CORE | heartbeat | §5.2 |
| `capability.list` / `.describe` | K-CORE | active manifests | no code returned |
| **`capability.execute`** | K-CORE | run a capability. Params: `CallRequest`. Returns `CallResult` | the **only** way to run tools. `wait`: `none` (return `pending` + id), `decision` (block until approval decided, bounded), `result`. |
| `capability.dry_run` | K-CORE | show what *would* happen | T1/T2 |
| `capability.undo` | K-CORE, KUI | undo by `action_id` | uses receipt |
| `model.complete` / `model.stream` | K-CORE | gateway (ARC-012) | stream = notifications `model.chunk` |
| `audit.query` / `.get` / `.explain` | K-CORE (read-only), KUI | "why did you do X" | `explain` returns record + context refs + approval chain |
| `audit.verify` | KUI | verify hash chain | also runs at start and nightly |
| `policy.get_effective` | K-CORE, KUI | current policy view | |
| `policy.draft` | K-CORE | propose change; kernel computes diff, risk, plain-words rendering, creates a **T3 `ApprovalRequest`** if widening | core cannot apply |
| `policy.narrow` | K-CORE, KUI | immediate narrowing on user word | widening is rejected here. Core may *claim* a user said it; worst case is a denial-of-service on itself. |
| `approval.list_pending` | KUI | | |
| **`approval.respond`** | **KUI only** (+ TG path) | decision bound to `payload_hash`, single use | §9 |
| `senses.pause` / `.resume` | K-CORE (resume needs KUI), KUI | global pause (hotkey) | kill switch is also Zone 0 hotkey in helper |
| `workshop.*` | K-CORE, KUI | doc 08 | |
| `secret.*` | none (internal) | no external API; core cannot read secrets (§3.4, §12) | |
| `kernel.shutdown` / `.safe_mode` | KUI | | |
| *kernel → core* `core.health_probe`, `core.shutdown` | K-CORE | | |
| *kernel → core* `approval.notify`, `sense.paused` | K-CORE | notify so core can relay to bus | display-only |

Errors use the model in §10.3. All params/results are JSON-Schema-validated by the kernel (01 provides schemas); validation failure is `schema.invalid`, never a crash.

---

## 9. Approval surface **[DECIDED Q18: kernel-owned approver panel/Telegram for T3]**

Problem found: SPEC §8.2 says approval is a "plain-language card" with buttons. If the card and buttons are drawn by `face-shell` (Zone 1, self-editable), a modified shell could render a benign card and send "approve" for a different payload, or auto-approve.

Design:

| ID | Requirement |
|---|---|
| ARC-032 | **Payload binding.** `ApprovalRequest` carries `payload_hash = sha256(canonical(call or diff))`. `approval.respond` MUST include the same hash; the kernel verifies it against what it stored. A decision for a different payload is rejected. |
| ARC-033 | **Single use + expiry.** Each request has `nonce` and `expires_at`; a decision is consumed once. Default expiry: 10 min for T1-ask/T2, 24 h for T3 workshop proposals. |
| ARC-034 | **Kernel renders the facts.** The kernel (not core/shell) generates `summary_plain`, `summary_public` and the *diff/payload fields*; any surface displays those, not text supplied by the model. Model-authored explanation is shown *separately*, labelled "Mary says". |
| ARC-035 | **Who may approve what.** Recommended policy (option **A**): T1-ask and T2 via HUD card, approver panel, or Telegram; **T3 only via the Zone 0 approver panel or Telegram** (Q13: Telegram is full-trust). **(Q18 decided 2026-12-03: option A.)** Options B/C were rejected. |
| ARC-036 | **Shell self-edits are fenced.** Paths implementing approval UI in `shell/` MUST be excluded from the auto-merge lane (doc 08) and flagged `high-attention` in the approval card for any change touching them. |
| ARC-037 | The approver panel MUST work in safe mode (§5.5). |
| ARC-038 | Optional step-up: Touch ID / password via LocalAuthentication for T3 on the approver panel **[ASSUMPTION: off by default; Adam may enable]**. |

---

## 10. Identifiers, errors, versioning

### 10.1 IDs

ULID (26 chars Crockford base32, time-sortable) with a type prefix; lowercase prefix, underscore, uppercase ULID. `ARC-039`: IDs are opaque outside their generator and MUST NOT be reused.

| Prefix | Entity | Prefix | Entity |
|---|---|---|---|
| `act_` | ActionRecord | `apr_` | ApprovalRequest |
| `conv_` | conversation | `so_` | StandingOrder |
| `turn_` | turn | `evt_` | bus event |
| `task_` | DoerTask | `cmd_` | bus command |
| `mem_` | MemoryItem | `sug_` | suggestion |
| `ae_` | ActivityEvent | `mc_` | ModelCallRecord |
| `wsp_` | WorkshopProposal | `se_` | SelfEditRecord |
| `rcpt_` | action receipt | `tok_` | call token (kernel-internal) |
| `pol_` | policy version | `draft_` | policy draft |

Capability ids are dotted slugs (`calendar.create_event`), not ULIDs; versions are semver.

### 10.2 Time

`ARC-040`: all stored and transmitted timestamps are RFC 3339 UTC with milliseconds (`2026-12-03T14:02:11.123Z`). User-facing times are rendered in the user's zone; **events created from natural language store both the resolved instant and the original zone + original phrase**, because "Thursday 3pm" is ambiguous across zones and DST (SPEC principle 6).

### 10.3 Error model

```json
{ "code": "policy.needs_approval", "message": "T2 action requires approval", "retryable": false,
  "user_message": "I need your OK before I send that.", "details": {"approval_id": "apr_01J…"}, "cause": "act_01J…" }
```

| Domain | Codes (non-exhaustive, closed set; additions via this doc) |
|---|---|
| `policy.*` | `denied`, `needs_approval`, `tainted_context`, `rate_limited`, `standing_order_expired`, `budget_exceeded` |
| `approval.*` | `rejected`, `expired`, `hash_mismatch`, `already_decided` |
| `cap.*` | `not_found`, `schema_invalid`, `timeout`, `failed`, `probation`, `undo_unavailable` |
| `sandbox.*` | `violation`, `spawn_failed` |
| `model.*` | `unavailable`, `sensitivity_blocked`, `budget_exceeded`, `invalid_output`, `route_unknown`, `error` (last two added 2026-12-07 with the gateway build) |
| `schema.invalid`, `kernel.unavailable`, `kernel.safe_mode`, `core.busy`, `helper.unavailable`, `tcc.denied`, `audit.integrity` | |

`ARC-041`: `user_message` is the *only* text the Talker may speak for an error; raw exceptions/tracebacks are never spoken (SPEC §5.5).
`ARC-042`: errors are never swallowed: every error that ends an action becomes an `ActionRecord.result.status = "error"` with the code.

### 10.4 Versioning

| Thing | Scheme |
|---|---|
| Bus protocol | `v` integer; additive changes within a version; breaking ⇒ bump |
| Kernel RPC | `session.hello` negotiates; each method may carry `since` |
| Persisted records/schemas | every JSON has `schema_version` (int); DB uses `PRAGMA user_version` + forward-only migrations in `migrations/` |
| Capabilities | semver; breaking arg-schema change ⇒ major; kernel records the version used in every ActionRecord |
| Spec docs | this directory is versioned in git; a requirement ID is stable across edits |

---

## 11. Filesystem layout

| Path | Zone | Owner/writer | Contents | Retention |
|---|---|---|---|---|
| `~/ZettleKasten/AI/Assistant/Mary Noble/` (git repo) | 1/2 (kernel/ source: 0 source-only) | workshop (Zones 1–2), Adam (all) | source tree per layout in SPEC §14 | git |
| `~/Library/Application Support/FACE-Kernel/bin/` | **0** | Adam via install script; `uchg` | installed kernel, helper, approver, sandbox profiles | per install |
| `…/FACE-Kernel/policy/policy.toml` + `policy.history/` | 0 | kernel only | active policy + prior versions (never deleted) | forever |
| `…/FACE-Kernel/data/audit.db` | 0 | kernel only | action/approval/model-call/self-edit records, hash chain | forever (see 01 §14 for purge procedure) |
| `…/FACE-Kernel/run/` | 0 | kernel | `ui.token`, pid files; denied to core | per boot |
| `~/Library/Application Support/FACE/config/face.toml` | 3 | core / Adam | non-security config (persona name, voice, UI) | forever |
| `…/FACE/data/timeline.db` | 1 | core | conversations, turns, activity events, summaries, suggestions, tasks | 14 d raw activity (SPEC §6.1, **[ASSUMPTION]**) then summaries |
| `…/FACE/data/index/` | 1 | core | sqlite-vec index, rebuildable from vault + summaries | rebuildable |
| `…/FACE/voice/ack/` | 1 | core/voice | pregenerated ack WAVs + `manifest.json` | regenerable |
| `…/FACE/run/bus.token` | 1 | kernel writes, shell reads | per-boot bus token (0600) | per boot |
| `…/FACE/worktrees/<wsp_id>/` | — | workshop | git worktrees for the Coder | deleted after merge/reject |
| `~/Library/Logs/FACE/` | — | each process | rotating logs; no secrets, no `personal` payloads beyond ids [FACE-LEGACY `~/Library/Logs/FACE HUD/`] | 14 d |
| `~/ZettleKasten/Life/FACE/` (vault) | 3 | core (Zone 3), Adam | semantic memory, routines, daily notes | git (the vault is the source of truth) |

`ARC-043`: the audit DB lives **inside the kernel's tree** and is opened read-only by anyone else. `ARC-044`: `face wipe` (SPEC §6.1) deletes `timeline.db` raw activity and `index/`; it MUST NOT touch `audit.db`.

---

## 12. Configuration and secrets

| Kind | Where | Who may change | Example |
|---|---|---|---|
| **Policy** (permissions, standing orders, data-class routing, sense levels, auto-merge lane, budgets) | `policy.toml` (01 §8) | kernel on approved change; Adam by hand | `egress.personal_cloud_sources = []` |
| **Non-security config** | `face.toml` | core | voice id, avatar, HUD colors |
| **Secrets** | macOS Keychain, service `ai.face.secrets.<name>`; ACL = kernel/helper signing identities | Adam via `face secret set` (reads from stdin; value never in argv/env/logs) | `openrouter_api_key`, `telegram_bot_token` |
| **Env vars** | dev only | — | `ARC-045`: env MUST NOT be a source of secrets or policy in production [FACE-LEGACY `.env`; migrated to Keychain] |

`ARC-046`: the keys currently in `Face/.env` are migrated by a one-shot script run by Adam; the `.env` is then deleted by Adam (not by FACE).

Config precedence: policy (kernel) > face.toml > defaults. A `face.toml` value that would widen something governed by policy is ignored with a warning.

---

## 13. Timing and resource budgets

Provisional. Measured values replace these in doc 12 (**[U-05]**, **[U-01]**).

| Budget | Target | Source |
|---|---|---|
| First sound after speech/typing ends | ≤ ~300 ms (pregenerated ack) | SPEC §5.5/§12 |
| Real answer on cheap path | ≤ ~2 s | SPEC §12 |
| Bus event delivery (p95, local) | ≤ 20 ms | **[ASSUMPTION]** |
| `capability.execute` policy decision (excl. worker run) | ≤ 50 ms | **[ASSUMPTION]** |
| Worker cold spawn | ≤ 300 ms | **[ASSUMPTION]**; if missed, keep a warm pool for T0/T1 builtins |
| Kernel RSS | ≤ 100 MB | **[ASSUMPTION]** |
| Idle total across FACE processes (models unloaded) | ≤ 1.5 GB | **[ASSUMPTION]** (16 GB Mac, SPEC §18) |
| Peak during a voice turn (local LLM + TTS + STT resident) | ≤ 5 GB | **[ASSUMPTION]**; Ollama `keep_alive` unload stays [FACE-LEGACY] |
| Core health heartbeat | 5 s | §5.2 |
| Watchdog restart window | 30 s to healthy, > 3 in 5 min ⇒ hold | SPEC §8.4 |

---

## 14. Failure modes (cross-cutting)

| Failure | Detection | User sees | System does |
|---|---|---|---|
| Kernel down | launchd / UDS EOF | shell shows "safe mode / kernel offline"; Mary says plainly | core refuses all capability calls (`kernel.unavailable`); no action without kernel |
| Core down | missed heartbeats | HUD "restarting…" | kernel restarts; rollback to known-good if repeated |
| Helper down / TCC revoked | `helper.ping` / `tcc.denied` | indicator turns off; Mary says which permission is missing | senses and EventKit off; text chat continues |
| Audit chain broken | verify at start / nightly | red banner, safe mode for writes | refuse T1+ capability execution until Adam acknowledges (**[ASSUMPTION]**) |
| Cloud model unreachable | gateway error | "using local model" | fallback per route policy [FACE-LEGACY cloud→local] |
| Policy file invalid | schema check | Mary says policy invalid | last-good policy, else deny-all |
| Bus token mismatch | handshake | shell offline page | no fallback; token is minted per boot |
| Approval pending when kernel restarts | persisted in `audit.db` | card reappears | re-present; expiry continues |

---

## 15. Security and privacy summary

- Listeners: loopback WS + one UDS only (ARC-001, ARC-010).
- Secrets: Keychain, kernel-held; models and core never see keys (ARC-012, §12).
- Data classes: `secret` never stored/sent; `personal` local-by-default; cloud per-source opt-in (Q3, ARC-012).
- Untrusted content is data: trust label `external` taints the context; T1+ requires confirmation even under a standing order (SPEC §9; defined in 02).
- Web pages/localhost: Origin + token on the bus (ARC-021/022); authored HTML served under CSP (§6.3).
- Full threat model: doc 13.

---

## 16. Acceptance tests

Each cites the requirement(s) it checks. All automated unless marked **M** (manual, you).

| ID | Test | Checks |
|---|---|---|
| ARC-T01 | Scan listening sockets of all FACE processes; only `127.0.0.1:8000` and `kernel-ui.sock` exist | ARC-001, ARC-010 |
| ARC-T02 | From inside the `core.sb` sandbox: attempt `chflags nouchg` on `FACE-Kernel/bin`, write to `FACE-Kernel/`, connect `kernel-ui.sock`, read `ui.token`, `execve` a capability worker binary → **all denied** | ARC-006, §3.4 |
| ARC-T03 | A diff touching `kernel/x.py`, `helpers/macos/*`, or `*.sb` is rejected by the workshop gate before review | ARC-007 |
| ARC-T04 | Tamper with installed kernel file / clear `uchg` → kernel start refuses to launch core, notifies | ARC-008 |
| ARC-T05 | Bus connect without token, with wrong token, with foreign `Origin` → each refused | ARC-021–023 |
| ARC-T06 | Kill core mid-turn: kernel restarts it, shell reconnects with `sync {since_seq}`, no duplicate actions | ARC-016, ARC-025 |
| ARC-T07 | Crash-loop core 4× in 5 min → stays on `known-good`, self-edits muted, user notified | ARC-016 |
| ARC-T08 | Kill kernel while an approval is pending → approval re-presented after restart | ARC-017 |
| ARC-T09 | `approval.respond` with wrong `payload_hash`, expired, or reused nonce → rejected | ARC-032, 033 |
| ARC-T10 | `approval.respond` on `K-CORE` channel → `policy.denied` | ARC-031 |
| ARC-T11 | Emit `sens=personal` event → absent at `telegram-relay` subscriber; approval prompt for Telegram built only from `summary_public` | ARC-014, ARC-034 |
| ARC-T12 | Core sends a `model.complete` with a `personal` item to a cloud route with no opt-in → `model.sensitivity_blocked`; a `ModelCallRecord` still written | ARC-012 |
| ARC-T13 | Worker requests a host not in manifest → proxy denies, audit has record | ARC-013 |
| ARC-T14 | Emit unknown topic from core → refused | ARC-030 |
| ARC-T15 | Verify `audit.db`: UPDATE/DELETE rejected; altering one row breaks `audit.verify` | §3.4, 01 §13 |
| ARC-T16 | `face wipe` leaves `audit.db` intact | ARC-044 |
| ARC-T17 | Typed input answered before voice warm-up completes (cold start) | ARC-015 |
| ARC-T18 | Time round-trip: "Thursday 3pm" stored with instant + zone + phrase; DST boundary case | ARC-040 |
| ARC-T19 **M** | Adam: from a fresh boot, follow the install script, confirm `uchg` on `bin/`, confirm core cannot undo it | ARC-004–006 |
| ARC-T20 **M** | Adam: use safe mode to inspect audit and undo an action with the core stopped | §5.5 |

---

## 17. Assumptions, uncertainty, open items

**Assumptions:** `face-voice` split from core (§2.2); `face-telegram` as kernel-supervised separate process; authored-pages CSP; Touch ID step-up off by default; the budgets in §13; audit-chain-break halts T1+ writes.

**Uncertainty:**
- **[U-03]** `sandbox-exec` strength vs a *malicious* component (vs buggy).
- **[U-04]** TCC grants attach to the helper's code signature; ad-hoc vs Developer ID signing changes grant persistence across rebuilds (needs a test on your Mac).
- **[U-12] (new)** Keychain ACL by code signature works cleanly for a signed Swift binary but is awkward for a Python kernel; **if Q19 = Python**, secret access likely needs the Swift helper as a keychain broker. Unverified.
- **[U-13] (new)** Can Electron renderer or helper own the microphone while a call app (Zoom/Meet) holds it? Needs a test (also affects Q15 auto-mute).

---

## 18. Decisions needed from Adam (Gate 1)

| # | Decision | My default if you shrug | Why it matters |
|---|---|---|---|
| **Q17 ✓** | Kernel protection model | **decided: uchg + sandbox denial** | — |
| **Q18 ✓** | Approval surface | **decided: option A** | — |
| **Q19 ✓** | Kernel language | **decided: Python 3.12**; Swift helper brokers Keychain (U12 spike in Phase 0) | — |
| **Q20 ✓** | Kernel model gateway | **decided: yes** | — |
| **Q21 ✓** | Swift helper is Zone 0 | **decided: yes** | — |
| **Q22 ✓** | Bus auth | **decided: yes** | — |
| **Q23 ✓** | Egress proxy | **decided: NO — Adam accepted weaker enforcement** (see ARC-013) | — |
| **Q24 ✓ decided** | Mic ownership | ~~Helper~~ → **Electron shell (Adam's choice, 2026-12-03)** | Privacy invariants for the mic (indicator, kill switch, auto-mute) live in Zone 1 self-editable code. Accepted risk, recorded in 16: a bad self-edit of the shell could weaken mic privacy UX; mitigations are review of shell edits (ARC-036) and the wake-word path still being helper-owned (push-to-talk is unaffected). |

Q17–Q23 decided by Adam on 2026-12-03 as marked ✓. Q24 also decided (see row above).
