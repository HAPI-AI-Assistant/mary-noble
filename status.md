# Status — Mary Noble

> The single source of truth for where this project stands. Updated by the project owner; never silently mutated by a codebase.

Last updated: `2026-12-09`

---

## Phase

Current: **Phase 0 implementation** — P0.1–P0.10 merged on GitHub. Next package: P0.11 capabilities. Development sessions run locally in this repo on Adam's Mac (Q32 decided 2026-12-08).

## Next step

- [ ] Start P0.11 capabilities from a clean branch off current `main` (P0.10 merged as PR #12).
- [ ] Pending questions Q30–Q34 (spec/16 §2): mail backend, spec-edit protection, vault location, hotkey — none blocking P0.11. Q32 decided 2026-12-08: implementation sessions run locally in this repo on Adam's Mac.

- [ ] Review `spec/17-dj-mode.md` (new, Draft v0.1) and answer Q35–Q39 (spec/16 §2); notably Q36 (taint treatment of screen descriptor) and Q39 (Spotify AI-ingestion clause). Not blocking Phase 0; DJ is Phase 2 (P2.8, spike first).
- [ ] Review `spec/18-discord-moment-share.md` (new, Draft v0.1) and answer Q40–Q44 (spec/16 §2); notably Q40 (Discord as a new egress surface beyond Mac+Telegram) and Q41 (approval tier for screen shares). Not blocking Phase 0; proposed Phase 2.
- [ ] Review `spec/19-ai-media-editor.md` (new, Draft v0.1) and answer Q45–Q50 (spec/16 §2); notably Q45 (input legality/boundary) and Q50 (placement — proposed experimental, post-P3). Not blocking Phase 0.
- [ ] Review `spec/20-adaptive-window-placement.md` (new, Draft v0.1) and answer Q51–Q54 (spec/16 §2). Your four decisions of 2026-12-07 are baked in (triggers, both-depths-switchable, both window kinds, pin + full decision logging). Not blocking Phase 0; proposed Phase 2.

## Blockers

- No active implementation blocker. P0.10 is merged; P0.11 capability design/implementation is the next engineering step. Accepted unproven edges carried forward: live approval-card clicking, real speaker output heard by a human, and the SHL-T09 fullscreen/Spaces soak test.

## Open questions

- none blocking — Q1–Q16 all decided by Adam (SPEC §15). Active uncertainties U1–U11 tracked in SPEC §16, notably:
  - U1: can a 3B–8B local model do reliable tool calling/planning? Needs benchmark.
  - U5: battery cost of S1 OCR unmeasured.
  - U7/U8: auto-merge lane and review fatigue unproven.

## Recent decisions

- 2026-12-09 — P0.10 MERGED (PR #12, merge commit `0d3b5c6`): Adam manually opened the shell, sent `hi`, and observed a real answer (“so far so good”); final PR head `fb2e867` CI was green before merge (GitHub Actions run `48192545301`). Typed-chat shell is now on `main` with the post-review privacy/voice-loop hardening. Accepted carried-forward limits: live approval-card click not human-tested, real speaker playback not heard, SHL-T09 fullscreen/Spaces soak still manual. Source: Adam manual test + implementation agent.
- 2026-12-08 — P0.10 POST-REVIEW HARDENING (commit `0a87d20`, PR #12): typed-chat slice no longer asks macOS mic/camera permission or implicitly grants media permissions; core publishes runtime mic state `off` because this shell has no mic capture yet; barge-in invalidates not-yet-sent TTS chunks core-side; deterministic fallback is exposed as degraded in `turn.completed` and the cognition log; compact HUD opacity restored to legacy 0.6. Verified locally: ruff/format/spec/schema pass, Python suite 425 passed/1 skipped/2 xfailed, shell tests 21/21, npm audit 0, fresh real-Mac smoke typed `hello` -> Mary reply through the real local model path (screenshot `.runtime/shell-e2e.png`); PR branch CI green after commit `0a87d20` (GitHub Actions run `48190777215`). Honest limits unchanged: real speaker playback not GUI-heard, no human clicked a live approval card, SHL-T09 fullscreen/Spaces soak remains manual. Source: implementation agent.
- 2026-12-08 — P0.10 IMPLEMENTED (PR #12, branch CI green): Electron shell-port first vertical slice — one clickable frameless HUD window, typed chat over authenticated bus -> real sandboxed core Talker -> kernel model-gateway, bus-origin static renderer with CSP/origin checks, reconnect/resync, display-only approval/sense mirrors, KUI-only HUD decisions, T3 summon-only, schema-conform `system.hello` from effective policy. SHL-T01..08 covered by unit/integration/static tests plus real-Mac cold-start smoke; full local suite 423 passed/1 skipped/2 xfailed, shell tests 19/19, Swift approver tests 5/5, npm audit 0. Smoke evidence: typed `hello` produced Mary reply through the real local model path, screenshot `.runtime/shell-e2e.png`. Honest limits: real speaker playback not GUI-verified; no human clicked a live approval card in the smoke; approval mirrors are expanded-console UI, not compact-mode cards; local 3B Hungarian quality remains poor; Electron 42.11.16 is a security-first implementation decision delegated back to the agent by Adam after the popup. Source: implementation agent.
- 2026-12-08 — MIC MODE (human gate): Adam picked **wake word "Hey Mary" as the target mode**, accepting the bystander/false-accept risks (U10/U13) with eyes open. Practical sequence agreed: launch with push-to-talk (the only voice-input mode that exists pre-spike), upgrade to wake when the Phase-5 engine spike lands with measured false-accept rates. Off remains available as fallback. Reversible config anytime. Source: Adam in chat, 2026-12-08, via the mic-mode decision aid.
- 2026-12-08 — VOICE PICK (human gate): Adam picked **af_heart** (Kokoro) after listening to 8 local samples (af_heart/af_bella/af_sky/af_nova/af_sarah/af_river/bf_emma/bf_isabella). Matches the current default, so no code change; the decision is now explicit, not inherited. Mic mode and ack-style tuning remain open within the voice gate. Source: Adam in chat, 2026-12-08.
- 2026-12-08 — P0.7 MERGED (PR #8, 17:44) and main CI verified green: authenticated bus, deterministic Talker skeleton, K-CORE link, kernel supervision under core.sb, ARC-T05/T06 + SHL-T06 covered by tests, full suite 391 passed/1 skipped/2 xfailed. Known accepted limit: bus ring buffer is per-boot in-memory; durable replay is the P1 timeline DB. Next package: P0.8 voice service. Source: implementation agent.
- 2026-12-08 — P0.9 MERGED (PR #11, CI green): Talker/Doer split — model-driven Talker through kernel gateway (schema-validated, corrective retry, honest fallback), async Doer lifecycle (nudge once/10s, cancel with unspoken results, callback exactly once). BRN-T01/02/04 + VOI-T02/T04/T05 pinned; full suite 416 passed. MEASURED: ollama completion works through gateway but 14.7s for a trivial turn — fast-tier model strategy is an open latency question. Doer work is honest stub until P0.11 capabilities. FACE_BRAIN_OFF=1 keeps tests hermetic. Next: P0.10 shell window — START IN A FRESH SESSION (biggest UI package; Electron port from legacy Face/desktop). Source: implementation agent.
- 2026-12-08 — P0.8 IMPLEMENTED (PR #9, branch CI pending): voice/ child process (spawn-and-pass, spec/04 §4) with Kokoro TTS (af_heart, word timings), faster-whisper STT (int8 cpu base.en), 34-phrase pregenerated ack library (real wavs), core integration with text-only degraded fallback. Validated with real models on target hardware: synth->transcribe roundtrip verbatim. Full suite 410 passed/1 skipped/2 xfailed. Honest limits: wake word is a fail-safe stub (engine spike is Phase 5), no speaker playback yet (shell P0.10), voice supervision hardening is future kernel work. Disk pressure noted: ~1.6 GiB free after uv cache prune; huggingface cache ~600MB and growing. Source: implementation agent.
- 2026-12-08 — P0.7 implementation checkpoint pushed as PR #8: authenticated loopback bus, deterministic core Talker skeleton, K-CORE link, and kernel supervision under `core.sb`. Local checks: ruff/spec/schema pass; targeted tests 7 passed; pre-template-sync full run 389 passed / 1 skipped / 2 xfailed with the one template-drift failure fixed and targeted-verified. PR #7 merged green before this. Source: implementation agent.
- 2026-12-08 — Adam delegated git/code mechanics to the implementation agent: branching, pushing, PR repair, and merges may proceed without per-PR git confirmation. Scope limit: security/product/policy choices, TCC/secret custody, voice choice, standing orders, and other human gates remain Adam-owned. Source: chat, 2026-12-08.
- 2026-12-08 — OpenRouter key provisioned locally in macOS Keychain as `ai.face.secrets.openrouter_api_key` (presence and `sk-or-v1-` prefix verified; value not copied into logs/chat). Xcode 27.2 is installed; local Swift test invocations need `DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer` until `xcode-select` is switched system-wide. Source: local verification.

- 2026-12-08 — Implementation sessions move from the cloud macOS VM to local Devin on Adam's Mac; Q32 decided accordingly. Rationale: real-Mac validation and direct access to local constraints. Owner: Adam.

- 2026-12-07 — Stage-1 build started in cloud: session https://app.devin.ai/sessions/152caa7cf1b24739a9e792ac23a55222 (macOS VM), bound by `cloud/stage1-session-brief.md`. First P0 session produced nothing (suspended idle). Rule: one PR per work package, Adam merges; VM-impossible behavior flagged `needs-real-mac`.

- 2026-12-07 — New behavior requested: **adaptive window placement** (avatar + HOVER panels reposition smoothly on tab/focus changes). Decided by Adam same day: triggers = Brave tabs + app/window focus (not spaces); geometry-first with switchable content-aware mode; both window kinds; manual placement pins for a cooling-off period; every move + rationale logged. Written as `spec/20-adaptive-window-placement.md` (Draft v0.1, **unreviewed**); open items Q51–Q54, U30–U31. Owner: Adam.

- 2026-12-04 — New behavior requested: **DJ mode** (screenshot ~10 s before a song ends, pick the next from screen activity). Decided by Adam: player = Spotify desktop; consent = session opt-in + local vision model only; deliverable = spec only. Written as `spec/17-dj-mode.md` (Draft v0.1, **unreviewed**); open items Q35–Q39, U19–U22, spec edits E4–E6 in spec/16. Owner: Adam.

- 2026-12-03 — Gate 1 of detailed spec approved. Q17–Q29 decided (kernel protection uchg+sandbox; T3 approvals kernel-owned; Python kernel; model gateway yes; helper human-only; bus auth yes; no egress proxy; mic owned by Electron shell; audit purge human-only; narrow T2 standing orders; small features may auto-merge; retention 14d/90d; taint tagging brain-only). Owner: Adam.
- 2026-12-03 — Detailed specification written: spec/00–16 (17 docs). Decision owner: Adam (review pending).

- 2026-12-03 — Project created from SPEC v0.2. Decision owner: **Adam Gy. Nemes**. Rationale: materialize the ideal-version FACE/Mary Noble spec as a full project under `AI/Assistant`; prior `Face` codebase registered as the previous working version whose hover-panel implementation experience must be reused.
- 2026-12-03 — Q1–Q16 decided (SPEC §15): auto-merge lane with bounded thresholds (5 prior approvals · ≤40 lines · ≤3/day), Coder = Devin CLI, Challenger = different vendor, per-source cloud opt-in, wake word "Hey Mary" on-device, Mac + Telegram surfaces (no `personal` data to Telegram), v1 scope = calendar/reminders/notes writes.

---

## Codebases

See [`roster.md`](./roster.md) for the authoritative list.
