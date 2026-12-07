# Status — Mary Noble

> The single source of truth for where this project stands. Updated by the project owner; never silently mutated by a codebase.

Last updated: `2026-12-07`

---

## Phase

Current: **specification** — detailed spec complete (spec/00–16, Draft v0.1). Gate 1 approved; all gate questions Q17–Q29 decided. Ready for Phase 0 implementation pending your go.

## Next step

- [ ] Your go-ahead on the detailed spec (or corrections) — then Phase 0 per `spec/15-roadmap-and-wbs.md` (P0.1 scaffolding first).
- [ ] Pending questions Q30–Q34 (spec/16 §2): mail backend, spec-edit protection, session location, vault location, hotkey — none blocking spec acceptance.

- [ ] Review `spec/17-dj-mode.md` (new, Draft v0.1) and answer Q35–Q39 (spec/16 §2); notably Q36 (taint treatment of screen descriptor) and Q39 (Spotify AI-ingestion clause). Not blocking Phase 0; DJ is Phase 2 (P2.8, spike first).
- [ ] Review `spec/18-discord-moment-share.md` (new, Draft v0.1) and answer Q40–Q44 (spec/16 §2); notably Q40 (Discord as a new egress surface beyond Mac+Telegram) and Q41 (approval tier for screen shares). Not blocking Phase 0; proposed Phase 2.
- [ ] Review `spec/19-ai-media-editor.md` (new, Draft v0.1) and answer Q45–Q50 (spec/16 §2); notably Q45 (input legality/boundary) and Q50 (placement — proposed experimental, post-P3). Not blocking Phase 0.
- [ ] Review `spec/20-adaptive-window-placement.md` (new, Draft v0.1) and answer Q51–Q54 (spec/16 §2). Your four decisions of 2026-12-07 are baked in (triggers, both-depths-switchable, both window kinds, pin + full decision logging). Not blocking Phase 0; proposed Phase 2.
- [ ] Review `spec/20-adaptive-window-placement.md` (new, Draft v0.1) and answer Q51–Q54 (spec/16 §2). Your four decisions of 2026-12-07 are baked in (triggers, both-depths-switchable, both window kinds, pin + full decision logging). Not blocking Phase 0; proposed Phase 2.

## Blockers

- none

## Open questions

- none blocking — Q1–Q16 all decided by Adam (SPEC §15). Active uncertainties U1–U11 tracked in SPEC §16, notably:
  - U1: can a 3B–8B local model do reliable tool calling/planning? Needs benchmark.
  - U5: battery cost of S1 OCR unmeasured.
  - U7/U8: auto-merge lane and review fatigue unproven.

## Recent decisions

- 2026-12-07 — Stage-1 build started in cloud: session https://app.devin.ai/sessions/152caa7cf1b24739a9e792ac23a55222 (macOS VM), bound by `cloud/stage1-session-brief.md`. First P0 session produced nothing (suspended idle). Rule: one PR per work package, Adam merges; VM-impossible behavior flagged `needs-real-mac`.

- 2026-12-07 — New behavior requested: **adaptive window placement** (avatar + HOVER panels reposition smoothly on tab/focus changes). Decided by Adam same day: triggers = Brave tabs + app/window focus (not spaces); geometry-first with switchable content-aware mode; both window kinds; manual placement pins for a cooling-off period; every move + rationale logged. Written as `spec/20-adaptive-window-placement.md` (Draft v0.1, **unreviewed**); open items Q51–Q54, U30–U31. Owner: Adam.

- 2026-12-07 — New behavior requested: **adaptive window placement** (avatar + HOVER panels reposition smoothly on tab/focus changes). Decided by Adam same day: triggers = Brave tabs + app/window focus (not spaces); geometry-first with switchable content-aware mode; both window kinds; manual placement pins for a cooling-off period; every move + rationale logged. Written as `spec/20-adaptive-window-placement.md` (Draft v0.1, **unreviewed**); open items Q51–Q54, U30–U31. Owner: Adam.

- 2026-12-04 — New behavior requested: **DJ mode** (screenshot ~10 s before a song ends, pick the next from screen activity). Decided by Adam: player = Spotify desktop; consent = session opt-in + local vision model only; deliverable = spec only. Written as `spec/17-dj-mode.md` (Draft v0.1, **unreviewed**); open items Q35–Q39, U19–U22, spec edits E4–E6 in spec/16. Owner: Adam.

- 2026-12-03 — Gate 1 of detailed spec approved. Q17–Q29 decided (kernel protection uchg+sandbox; T3 approvals kernel-owned; Python kernel; model gateway yes; helper human-only; bus auth yes; no egress proxy; mic owned by Electron shell; audit purge human-only; narrow T2 standing orders; small features may auto-merge; retention 14d/90d; taint tagging brain-only). Owner: Adam.
- 2026-12-03 — Detailed specification written: spec/00–16 (17 docs). Decision owner: Adam (review pending).

- 2026-12-03 — Project created from SPEC v0.2. Decision owner: **Adam Gy. Nemes**. Rationale: materialize the ideal-version FACE/Mary Noble spec as a full project under `AI/Assistant`; prior `Face` codebase registered as the previous working version whose hover-panel implementation experience must be reused.
- 2026-12-03 — Q1–Q16 decided (SPEC §15): auto-merge lane with bounded thresholds (5 prior approvals · ≤40 lines · ≤3/day), Coder = Devin CLI, Challenger = different vendor, per-source cloud opt-in, wake word "Hey Mary" on-device, Mac + Telegram surfaces (no `personal` data to Telegram), v1 scope = calendar/reminders/notes writes.

---

## Codebases

See [`roster.md`](./roster.md) for the authoritative list.
