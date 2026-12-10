# 05 — Senses: Seeing What You Do

Status: **Draft v0.1** · 2026-12-03 · Owner: Adam Gy. Nemes · Requirement prefix: `SEN`
SPEC trace: §6, §6.1, §6.2, Q6, Q9, U4, U5
Depends on: [00](./00-architecture-and-contracts.md) (channels, zones), [01](./01-data-model.md) (ActivityEvent, policy `senses`), [02](./02-kernel.md) (helper supervision, channels).
Feeds: 03 (context items), 06 (timeline for memory), 10 (proactivity triggers).

---

## 1. Purpose and scope

How FACE perceives: the Swift helper and its API, sense levels S0–S3, the denylist, secret scrubbing, retention and the activity timeline writer. Privacy rules here are non-negotiable (SPEC §6.1) — several are enforced structurally rather than by policy prose.

## 2. Responsibilities / non-responsibilities

**The helper (Zone 0, Q21) MUST:** expose a narrow read API (frontmost app/window/URL, OCR text on demand, EventKit reads) and an act API (EventKit writes, AX actions) on separate channels (00 §4); own the TCC-granted capabilities; implement denylist filtering **inside the helper** so denied content never crosses a channel; implement the global senses kill switch.
**MUST NOT:** store anything (it is stateless apart from TCC grants); decide policy (policy comes from the kernel); interpret content.

**The core senses-ingest (Zone 1) MUST:** subscribe to the read channel, throttle, write the activity timeline, scrub secrets, produce digests for the brain. It MUST NOT bypass the helper to reach TCC APIs directly.

## 3. Design

### 3.1 Helper architecture

Swift binary `face-helper`, launched by kernel with two inherited socketpairs (00 §4):

| Channel | Consumer | Methods |
|---|---|---|
| read | core | `context.now` (frontmost app, bundle id, window title, browser URL if any, idle seconds) · `screen.ocr` (S1 capture+OCR of frontmost window, on demand) · `eventkit.read` (calendars, events range, reminders) · `screenshot.capture` (S2, on demand only) · `mic.frames` (only when wake mode arrives, Phase 5 — see Q24/VOI-060) · `player.state` / `player.changed` (Spotify playback clock for DJ mode, [17](./17-dj-mode.md)) |
| act | kernel only | `eventkit.write` (create/update/delete event or reminder) · `eventkit.read` (spec/07 CAP-011 services table routes both through the act channel: the kernel-only channel is the more privileged one, so serving reads there adds no new exposure) · `ax.action` (accessibility actions — future) · `secret.get/set/delete` (Keychain broker, KER-061) · `player.play_uri` (Spotify direct play, DJ mode handoff H1, [17](./17-dj-mode.md)) |

SEN-001: methods on the wrong channel are rejected by the helper itself (defense in depth — the core physically never holds the act fd, but the helper checks anyway).
SEN-002: the helper enforces the **denylist before anything leaves**: if the frontmost app's bundle id ∈ `denylist_apps` or the browser URL matches `denylist_url_patterns`, then `context.now` returns `{denied: true}` with **only the fact of denial** — no app name, no title (SPEC §6.1: "not even S0 title is stored"). Wait — honest correction: returning `{denied:true}` itself reveals you're in a sensitive app. SPEC says denylisted = not even S0 title is stored. Resolution [ASSUMPTION]: the event is simply **not emitted** (a gap in the timeline), and the indicator shows "paused by denylist" without saying which app.
SEN-003: the helper pushes `context.now` deltas (on change), throttled to ≥ 1 s apart; OCR is pull-only.
SEN-004: the helper displays/owns nothing UI except what macOS TCC shows. The senses indicator is the shell's job (09) driven by `sense.indicator` events the kernel emits from policy state — so the indicator reflects *policy truth*, not helper behavior. Kill switch: global hotkey `Control+Alt+M` [ASSUMPTION] handled by the kernel (via helper's global event tap) → `senses.pause` → all levels off until resume on KUI only.

### 3.2 Levels

| Level | What | Trigger | Throttle | Output |
|---|---|---|---|---|
| S0 context | frontmost app, title, URL, idle | always on (Q9) | on change, ≥ 1 s | ActivityEvent level s0 |
| S1 text | visible window text | on change + user paused ≥ `s1_min_pause_s` | ≥ `s1_throttle_s` between captures | ActivityEvent level s1, text scrubbed ≤ 8 KiB |
| S2 look | screenshot → vision model | **explicit on-demand** ("what's this error?") or per-app opt-in | n/a | image discarded after the model call; only the answer is stored **[ASSUMPTION]** |
| S3 ears | mic | PTT / wake (04) | — | transcripts only |

SEN-010: **the screenshot bitmap never persists** (S1: OCR in-memory, discard; S2: discard after use). No image of your screen ever hits disk — structural enforcement of a SPEC §6.1 spirit item.
SEN-011: S1 uses ScreenCaptureKit + Vision OCR (`VNRecognizeTextRequest`, on-device). Fast path: capture only the frontmost window, not the display. Battery cost unmeasured [U-5]; the throttle knobs are policy.
SEN-013: S2 has a third trigger beyond on-demand and per-app opt-in: a **purpose-scoped lease** (`senses.s2_purposes`, e.g. `["dj"]`, [17](./17-dj-mode.md)). The kernel issues the helper a short-lived lease `{purpose, expires_at, session_id}`; the helper refuses `screenshot.capture` without a valid lease for that purpose, and the kernel revokes leases on `senses.pause`. Adding a purpose to `s2_purposes` is a widening (T3, DAT-050). Denylist (SEN-002) and no-persistence (SEN-010) apply unchanged.
SEN-012: S2 vision calls go through the model gateway like everything else; sensitivity = `personal`, so cloud vision needs explicit opt-in (Q3) — default is a local vision model or refusal with a plain explanation.

### 3.3 Secret scrubbing

SEN-020: before OCR text or titles are stored or forwarded, they pass the scrubber: regexes for tokens/keys/passwords + entropy scan (≥ 20-char high-entropy strings), ported and extended from the ChatGPT-export tagger redaction logic (SPEC §6.1/background). Matches replaced with `[redacted]`, count in `redactions` field (DAT-071).
SEN-021: scrubbing happens **in the helper before returning S1 text** (Zone 0) **and again** in core ingest (defense in depth, cheap). The kernel audit never sees raw screen text either way.
SEN-022: the scrubber pattern list lives in Zone 0 (helper) and is human-edit-only; a Zone 3-tunable *additional* list in `face.toml` can only add patterns.

### 3.4 Timeline writer (core ingest)

```
helper deltas → ingest queue → dedupe (same app+title within 5 s ⇒ merge, extend duration)
→ scrub (2nd pass) → insert activity_event → emit sense.context (S0 only) on bus
```

SEN-030: dedupe keeps `ts` of first occurrence and tracks duration implicitly via subsequent events **[ASSUMPTION — duration reconstruction is a query-time concern, 06]**.
SEN-031: retention job (daily): delete events older than `raw_retention_days` (14 d, Q28) **after** the Summarizer has covered their range or the range is marked intentionally-unsummarized; delete runs even if summarization didn't (retention is a privacy rule, not conditional on memory quality).

### 3.5 EventKit data class

Calendar events and reminders are `personal`. Reads power the brain context and morning brief; writes happen **only** through capabilities (`calendar.*`, `reminders.*` — 07) which the kernel executes by calling the helper's act channel. The helper validates write payloads minimally (dates parse, calendar exists) and returns the EventKit identifiers that become undo receipts.

## 4. Interfaces

| Interface | Shape |
|---|---|
| helper read API | framed JSON-RPC on inherited fd (00 §4); exact method list in §3.1 |
| helper act API | same framing; kernel-only |
| ingest → timeline | SQL (01 §13.2) |
| ingest → brain | ContextItems (`source.kind=screen|calendar|activity`, trust=external, sensitivity=personal) |
| kernel ⇄ policy | `senses.*` keys (01 §8); `senses.pause/resume` RPC |

## 5. State and storage

- helper: stateless (TCC grants are macOS-side).
- core: `timeline.db` activity tables; scrubber metrics; throttle timestamps.
- nothing image-like anywhere, ever (SEN-010).

## 6. Failure modes

| Failure | Behavior |
|---|---|
| TCC permission missing/revoked | helper reports `tcc.denied` per domain; brain degrades gracefully ("I can't see your calendar — permission missing"); indicator shows off |
| Screen Recording perm flaky after update [U-4] | same path; the helper performs a cheap capture self-test at start and reports per-permission status |
| OCR timeout | skip cycle; no backlog growth |
| helper crash | kernel restarts; ingest shows stale; timeline gap (honest — no fabricated continuity) |
| browser URL unreadable (no AX permission for that browser) | url absent, title still captured; never error-spam |

## 7. Security and privacy

- Structural guarantees: denylist-in-helper (SEN-002), no bitmap persistence (SEN-010), scrub-before-store (SEN-021), kernel-owned indicator truth (SEN-004).
- The activity timeline is `personal` data at rest in `FACE/data` — same-user malware caveat applies globally (13); beyond that, no process besides core reads `timeline.db` (file perms 0600 **[ASSUMPTION]**).
- `face wipe` coverage (DAT-097) verified by test.

## 8. Configuration

Policy `senses.*` (01 §8): levels, throttles, retention, denylists, call-app mute list. Adding apps to denylist = narrowing = instant on your word (DAT-050). Removing = T3.

## 9. Acceptance tests

| ID | Test | Checks |
|---|---|---|
| SEN-T01 | open 1Password (denylisted) ⇒ zero timeline rows for the period, indicator shows paused | SEN-002 |
| SEN-T02 | plant string `sk-test-…` high-entropy on screen ⇒ stored text has `[redacted]`, count ≥ 1 | SEN-020/021 |
| SEN-T03 | kill helper mid-capture ⇒ restart, no duplicate events, gap visible | §6 |
| SEN-T04 | retention: insert 15-day-old event ⇒ nightly job deletes; audit untouched | SEN-031/DAT-097 |
| SEN-T05 | `senses.pause` via hotkey ⇒ all levels stop ≤ 1 s; resume only via KUI | SEN-004 |
| SEN-T06 | S1 captures ≤ 1 per `s1_throttle_s` under rapid window switching | §3.2 |
| SEN-T07 | write attempt to act channel from a forged core fd ⇒ rejected by helper | SEN-001 |
| SEN-T08 | EventKit create→ receipt id round-trips through undo | §3.5 (with 07) |
| SEN-T09 | no `.png`/bitmap artifacts in data dirs after 1 h of S1 operation | SEN-010 |
| SEN-T10 **M** | measure CPU/battery of S1 for a workday; report vs [U-5] budget | U5 |

## 10. Assumptions, uncertainty, open items

Assumptions: denylist emits nothing at all (no tombstone); dedupe windows; file perms 0600; kill-switch hotkey.
Uncertainty: [U-4] TCC persistence across rebuilds/ad-hoc signing (spike early: sign helper with stable identity or grants reset every build — this decides signing approach); [U-5] battery.
Open: which browsers expose URLs via AX reliably (Brave yes presumably; verify); whether S1 should OCR only on explicit user pause or also on window close (privacy/utility trade-off — currently pause-only).

## 11. Decisions needed from Adam

One small one, non-blocking: the kill-switch hotkey `Control+Alt+M` — tell me if it clashes with anything you use.
