# Status — Mary Noble

> The single source of truth for where this project stands. Updated by the project owner; never silently mutated by a codebase.

Last updated: `2026-12-03`

---

## Phase

Current: **discovery** (spec drafted, no new code yet; prior working version exists at `AI/Assistant/Face`)

## Next step

- [ ] Phase 0 — Foundation (SPEC §17): capability registry + manifest format + kernel `execute()` + audit log + approval cards in the HUD; port existing `hud`/`browser` tools onto it; Talker/Doer split + voice loop.

## Blockers

- none

## Open questions

- none blocking — Q1–Q16 all decided by Adam (SPEC §15). Active uncertainties U1–U11 tracked in SPEC §16, notably:
  - U1: can a 3B–8B local model do reliable tool calling/planning? Needs benchmark.
  - U5: battery cost of S1 OCR unmeasured.
  - U7/U8: auto-merge lane and review fatigue unproven.

## Recent decisions

- 2026-12-03 — Project created from SPEC v0.2. Decision owner: **Adam Gy. Nemes**. Rationale: materialize the ideal-version FACE/Mary Noble spec as a full project under `AI/Assistant`; prior `Face` codebase registered as the previous working version whose hover-panel implementation experience must be reused.
- 2026-12-03 — Q1–Q16 decided (SPEC §15): auto-merge lane with bounded thresholds (5 prior approvals · ≤40 lines · ≤3/day), Coder = Devin CLI, Challenger = different vendor, per-source cloud opt-in, wake word "Hey Mary" on-device, Mac + Telegram surfaces (no `personal` data to Telegram), v1 scope = calendar/reminders/notes writes.

---

## Codebases

See [`roster.md`](./roster.md) for the authoritative list.
