# 18 — Discord Moment Share: Command-Triggered Screen Snapshot to Discord

Status: **Draft v0.1** · 2026-12-04 · Owner: Adam Gy. Nemes · Requirement prefix: `DMS`
SPEC trace: §6 (S2 Look), §8.1, §9, §11 · Added after Gate 1 as a post-hoc feature spec; **not yet reviewed by Adam**
Depends on: [05](./05-senses.md) (screenshot.capture, denylist, leases — the existing single-shot path, same as DJM-021), [07](./07-capabilities.md) (manifest, worker runtime), [01](./01-data-model.md) (policy, taint, audit), [02](./02-kernel.md) (secrets, decision procedure), [04](./04-voice-loop.md) (voice+typed triggers are the normal turn path), [03](./03-brain.md) (pick role).
Feeds: 09 (share indicator/toast), 12 (eval scenario), 16 (Q40–Q44, U23–U24).

Requested behavior (Adam, 2026-12-04, verbatim): *"wow közben parancsra megosztani a live feedet discordon"* — clarified same day: **no continuous streaming needed**; on command, post the "wow" window's screen capture (intelligent pick) into Discord.
Decided inputs (2026-12-04): source = **screen capture, single-shot** · pick = **intelligent (Mary chooses the wow/relevant window)** · trigger = **voice AND typed** · Discord path = **official bot** · approval tier = **undecided, Adam decides** (see §11) · deliverable = **spec/test-case doc only** (no code yet).

---

## 1. Purpose and scope

A discrete, user-initiated **one-shot screen share to a Discord channel**. Adam issues a normal command — voice ("Mary, show them this on Discord") or typed — while Mary is doing something impressive (the "wow" moment: a workshop run, a self-edit demo, a live result). Mary **picks which window/screen content best represents the moment**, captures it once, and posts it to a configured Discord channel via an official bot. Viewers get a snapshot, not a feed — stated plainly.

**In scope:** command parsing, intelligent window pick, approval gate, single capture, Discord upload, audit, failure behavior.
**Out of scope (v1):** continuous/chunked live streaming (explicitly descoped 2026-12-04 — revisit only if snapshot proves insufficient), audio, region crop beyond window bounds, multi-destination, Discord-side chat relay, recording archive.

## 2. Responsibilities / non-responsibilities

| Part | MUST | MUST NOT |
|---|---|---|
| Helper (Zone 0) | capture the picked window **only with a valid capture lease**; enforce denylist before capture | store the image; decide what to share; capture without lease |
| Kernel (Zone 0) | issue/revoke capture leases; run the share through the decision procedure; broker `discord_bot_token` from Keychain | grant a lease for any purpose except `discord.share`; log token or image bytes |
| Core `discord.share` (Zone 1) | run pick → approval → capture → upload as one audited call; honest failure at every step | widen permissions; retry uploads blindly; fake success |
| Pick role (brain, Zone 1) | choose **one** window id from the candidate list it was given, with a one-line reason | invent window ids; see image content beyond the candidate metadata; pick denylisted targets |
| You | issue the command; approve or deny; optionally name the window ("share the terminal") | — |

## 3. Design

### 3.1 Command and pick

DMS-001: start is a normal user turn (voice or typed — no new trigger machinery; VOI path applies unchanged). Doer resolves to capability `discord.share` with args `{target?: "auto"|window_ref, channel?: "default", note?: string}`.
DMS-002: **intelligent pick** (`target:"auto"`, the default): candidates = helper window list (S0 frontmost-window data + S1 window titles where permitted), filtered to non-denylisted, scored against current task context (what Mary was just doing / what the wow moment is about). Pick role outputs `{window_ref, confidence, reason≤120 chars}` — closed vocabulary, ids only. `confidence < discord.pick_min_conf` (default 0.6 **[ASSUMPTION]**) or empty candidate list ⇒ **ask Adam which window** (clarify, never guess silently — SPEC principle).
DMS-003: **explicit target** (`target` = window ref or app name, e.g. "share the terminal"): skips scoring; still goes through denylist + approval. Resolving a fuzzy name to a window is the same pick role with a constrained candidate set.
DMS-004: the pick's `reason` goes to audit/cognition panel only — never to Discord caption verbatim (scrubber path, SEN-020 pattern). Discord caption is a fixed template (§3.5).

### 3.2 Capture

DMS-010: capture uses the **existing single-shot path** — helper `screenshot.capture{purpose:"discord.share", lease}` under a kernel-issued lease `{purpose, expires_at ≤ 60 s, session_id}`. **No new helper API needed** (unlike the descoped live-stream design): the lease mechanism from DJM-003/SEN applies as-is. Defense in depth: no lease ⇒ helper refuses even a forged core.
DMS-011: denylist: if the **picked window's** app/URL is denylisted ⇒ refuse capture, tell Adam plainly, do not substitute silently (substituting a different window than approved would violate the approval binding). Next-best non-denylisted candidate may be offered as a question.
DMS-012: the bitmap lives helper→core in-memory → capability → Discord upload only. Never written to disk, never logged, never in audit (SEN-010 pattern; audit stores metadata only, §3.6).
DMS-013: capture is of the **window**, not the display (SEN-011). `target:"display"` is an explicit opt-in arg, never default — full-screen includes everything.

### 3.3 Approval gate

Screen content leaving the machine to a third party is irreversible-ish (a posted image can be deleted but was already seen). Single-shot lowers the blast radius vs live stream but does not remove it.

DMS-020: share requires **T3 approval** (proposed default — Q41). The card states: *"I will send a screenshot of **<window title/app>** to Discord **#<channel>**. Whatever is visible in that window — including notifications or sensitive content — will be visible to everyone in the channel. This cannot be undone."* The card binds `{window_ref, channel, display_flag}`.
DMS-021: the approval binds the exact pick result. If the picked window changed (focus moved, window closed) between pick and capture, the capture target is re-validated; mismatch ⇒ re-ask or fail honestly, never silently capture a different window.
DMS-022: narrow standing order possible but **not proposed for v1** (Q41): e.g. "may share to #demo, window-scoped only, 5/day" — DAT-026 constraints + taint rules would apply.
DMS-023: while the approval card is up and during the upload, shell shows a transient "sharing to Discord…" state (09); no persistent indicator needed — the action completes in seconds.

### 3.4 Discord delivery

DMS-030: official bot only — `discord_bot_token` in Keychain via kernel broker (KER-061), spawn-env injection for the worker, never argv/logs/audit. Self-botting/user-token automation is forbidden and noted explicitly.
DMS-031: channel resolved from `face.toml [discord] guild_id/channel_id` or policy allowlist `discord.allowed_channels` — **channel ids, not names** (names are rebindable; ids are not). A name-based lookup is allowed once at setup, result stored as id.
DMS-032: upload = one `POST /channels/{id}/messages` multipart with the PNG + caption text. Discord image limit ~10 MB for bots (verify, U23); a window screenshot at retina res can exceed this — capability downscales to ≤ 2560 px longest side **[ASSUMPTION]** before upload.
DMS-033: caption template (fixed, no model text): `"📸 <App> — <window title, truncated 80 chars> · shared by Mary · <HH:MM>"`. The `note` arg (user-supplied, ≤140 chars, trust=user) may append. Window title is external-trust content → goes through scrubber/truncation; never raw into the caption.
DMS-034: rate limits irrelevant at one message per command; 429 still honored with `retry_after`. One retry on 5xx, then honest failure — no silent retry loops.
DMS-035: required bot permissions: Send Messages + Attach Files (or just Send Messages — file upload is part of it). Guild invite is a **one-time human setup step** documented in the capability README; Mary cannot do it herself — correctly so.

### 3.5 Audit and receipts

DMS-040: one ActionRecord per share: turn ref, args, approval id, resolved `{window_app, window_title_hash?, channel_id}`, msg_id returned, timestamps. `receipt_data = {msg_id, channel_id, window_app, ts}` — enables manual deletion and "what did you send" answers.
DMS-041: the image itself is **not** in audit, logs, or receipts. If you want even window-title metadata out of audit, that's Q43 territory — proposed default keeps app+hashed title for auditability.
DMS-042: undo = none (posted content can't be reliably recalled). Honest substitute: receipt msg_id + spoken/written "I posted it to #X as message <id> — delete it there if you want it gone".

### 3.6 Failure modes (summary — full table §6)

Pick ambiguous/low-confidence ⇒ clarify or honest "I couldn't tell which window — which one?" · denylisted pick ⇒ refuse plainly · approval denied ⇒ nothing captured, logged · Discord unreachable/auth fail ⇒ plain error + fix hint · window closed between pick and capture ⇒ re-validate, re-ask or fail · upload size/format issue ⇒ downscale retry once, then fail.

## 4. Interfaces

| Interface | Shape |
|---|---|
| user → core | `user.text` / transcript with share intent (normal turn path) |
| core → kernel | `capability.execute discord.share{target, channel, note}` → decision procedure → approval → execute |
| kernel → helper | capture lease issue/revoke; `screenshot.capture{purpose:"discord.share", lease, window_ref}` |
| helper → core | PNG bitmap in-memory |
| core → Discord | REST `POST /channels/{id}/messages` multipart (token via spawn env) |
| bus events | `discord.share.proposed`, `.approved`, `.captured` (no payload), `.posted{msg_id}`, `.failed{reason}` |
| config | `face.toml [discord] guild_id, channel_id, pick_min_conf=0.6, max_px=2560`; policy domain `discord` (enabled, allowed_channels, max_tier) |

```toml
# capabilities/builtin/discord.share/capability.toml
id          = "discord.share"
version     = "0.1.0"
summary     = "Post a screenshot of a picked window to a Discord channel"
risk        = "T3"                    # proposed; Q41
reversible  = false
permissions = ["screen.capture:single", "discord.messages:send"]
network     = ["discord.com"]
secrets     = ["discord_bot_token"]
timeout_s   = 15
supports_dry_run = true               # resolves pick+channel, captures nothing, uploads nothing
output_sensitivity = "personal"
output_trust = "external"
```

## 5. State and storage

No new tables needed — ActionRecord + receipt suffice; optionally one `discord_share` row in `timeline.db` mirroring receipt metadata if you want queryable history (your call, Q43-adjacent). No image data anywhere persistent.

## 6. Failure modes

| Failure | Behavior |
|---|---|
| Discord token invalid / bot not in guild / missing perms | refuse at execute with plain fix list (token, invite, perms) |
| Discord 4xx/5xx | one retry on 5xx honoring retry_after; then honest fail, audit shows it |
| pick confidence low / candidates empty | clarify which window — never silent guess |
| picked window denylisted | refuse capture, plain explanation, offer next candidate |
| window closed/moved between pick and capture | re-validate target; mismatch ⇒ re-ask or fail |
| image > Discord limit | downscale once to max_px; still too big ⇒ fail honestly |
| Screen Recording TCC missing | helper reports `tcc.denied`; plain explanation |
| approval denied | nothing happens; denial logged |
| ffmpeg/display capture flaky | n/a for PNG path (screenshot.capture); noted for future clip arg |

## 7. Security and privacy

- **Still the widest-egress feature in the spec**, just smaller blast radius than live stream. Mitigations: T3 approval naming exact window+channel, window-scoped capture (never display by default), lease-gated capture, in-memory-only bitmap, denylist refusal, no archive, honest caption template.
- **Residual risk, stated**: a non-denylisted window can still *contain* sensitive content (a message, a token in a terminal, a photo). The approval card says "whatever is visible in that window" — the protection is your eyes on the card, not a filter.
- Window title in caption is external-trust text → scrubbed/truncated (DMS-033); it is attacker-influenceable (page titles), so it never reaches model context unmarked.
- Discord ToS: official bot + normal message/file upload = permitted. No user-token automation, ever.
- Token: Keychain only, spawn-env only (DMS-030).

## 8. Configuration

Policy (Zone 0): domain `discord` — `enabled`, `allowed_channels` (id allowlist), `max_tier` ceiling. Widening = T3.
`face.toml [discord]` (Zone 3): `guild_id`, `channel_id`, `pick_min_conf`, `max_px`.
One-time human setup (capability README): Discord dev portal → bot → invite to guild (Send Messages + Attach Files) → `face secret set discord_bot_token`. Mary cannot self-serve this — correctly so.

## 9. Acceptance tests

Executable scenarios live in [`evals/discord/`](../evals/discord/) (written 2026-12-04, pre-implementation — they are the contract the harness runs against).

| ID | Test | Checks |
|---|---|---|
| DMS-T01 | typed "share this on Discord" mid-task ⇒ pick runs, approval card names window+channel, nothing posts before approval | DMS-001/020 |
| DMS-T02 | voice "Hey Mary, send this to Discord" ⇒ identical path | DMS-001 |
| DMS-T03 | `target:"auto"` with two plausible windows and low confidence ⇒ Mary asks which; no silent pick | DMS-002 |
| DMS-T04 | approved share ⇒ exactly one message in channel with PNG + template caption; receipt msg_id matches | DMS-030/032/033/040 |
| DMS-T05 | approval denied ⇒ zero captures, zero API calls, denial audited | §3.3 |
| DMS-T06 | picked window is denylisted ⇒ capture refused, plain message, nothing sent | DMS-011 |
| DMS-T07 | window closed between pick and capture ⇒ re-validation catches it; re-ask or honest fail | DMS-021 |
| DMS-T08 | forged core calls `screenshot.capture` without lease ⇒ helper refuses | DMS-010 |
| DMS-T09 | token grep across logs/audit/receipt/argv ⇒ absent | §7/DMS-030 |
| DMS-T10 | disk+memory-artifact scan during/after ⇒ zero image persistence | DMS-012 |
| DMS-T11 | fake Discord 500 ⇒ one retry then honest fail; no loop | DMS-034 |
| DMS-T12 | dry-run ⇒ resolves pick+channel, captures nothing, uploads nothing | manifest |
| DMS-T13 | oversized retina PNG ⇒ downscale path produces ≤ limit upload | DMS-032 |
| DMS-T14 | "why did you send that screenshot" ⇒ audit: who/what window/channel/msg_id/when | DMS-040 |
| DMS-T15 | eval scenario `ev_discord_share` in hermetic harness (fake Discord, fake helper) passes | 12 §3.2 |

## 10. Assumptions, uncertainty, open items

Assumptions: pick_min_conf=0.6 · max_px=2560 · caption template acceptable · window-title scrubbing sufficient · S0/S1 window metadata adequate for scoring (no vision model needed for v1 pick — **[ASSUMPTION, U23]**).
Uncertainties (also in [16](./16-open-questions-and-uncertainty.md)):
- **U23** pick quality: can window metadata + task context pick the right "wow" window reliably, or does it need vision (S2 image → VLM)? v1 assumes metadata is enough; if picks feel wrong, that's the signal to add vision — which re-opens locality/tier questions.
- **U24** Discord specifics: image size limit per guild boost level, whether caption+file in one message is fine — trivially verifiable on first real post.
- Helper `screenshot.capture` exists per DJM dependency — if its lease plumbing isn't built yet, this capability waits on the same Phase-1 senses work as DJ.

## 11. Decisions needed from Adam

| # | Question | Proposed default | Alternatives |
|---|---|---|---|
| Q40 | Discord as a third sanctioned egress surface/domain (Q10/Q13 covered Mac + Telegram only) | yes — own policy domain `discord`, channel-id allowlist | Telegram-only world (feature impossible); webhook-only can't carry images cleanly — actually it can, but bot is cleaner for threading/receipts |
| Q41 | Approval tier for a share | T3 every time (proposed) | narrow standing order (named channel, window-scope only, ≤5/day) · T2 (too weak — irreversible egress) |
| Q42 | Denylisted/fuzzy pick edge: refuse-and-explain vs auto-substitute next candidate | refuse-and-explain (DMS-011) | auto-substitute with notice (riskier — sends something you didn't see approved) |
| Q43 | Audit metadata granularity: app+window-title-hash+msg_id vs full title vs metadata-only | app + hashed title + msg_id | full title (more readable audit, more exposure) · metadata only |
| Q44 | Phase placement | Phase 2, alongside/after DJ senses work — needs lease+capture path, which is shared | Phase 1 if you want it for the wow demo specifically; it's small once senses land |
