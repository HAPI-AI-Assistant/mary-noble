# Cloud session brief — Mary Noble: build toward Stage 1 (MVP)

> Purpose: the binding brief for the cloud session whose goal is a working Stage-1 Mary Noble. Owner: Adam Gy. Nemes. Supersedes `P0-session-brief.md` (that session produced nothing and is abandoned).

## Session configuration

- **Platform:** macOS
- **Repo:** https://github.com/HAPI-AI-Assistant/mary-noble (public)
- **Title:** "Mary Noble: road to Stage 1 — kernel, voice loop, calendar MVP"

## Brief (paste verbatim)

You are building Mary Noble, a local-first macOS AI assistant, toward its Stage 1 milestone. The spec in `spec/` is the binding contract. When the spec is wrong or contradictory, STOP that work package and open a GitHub issue labeled `spec-conflict` — never improvise around the spec. Never modify anything under `spec/` or `cloud/`.

Read first, in this order: `spec/README.md`, then `spec/15-roadmap-and-wbs.md` (your work list), then `spec/00`, `01`, `02` before touching the kernel, and each subsystem doc before its work package.

## Target: Stage 1 exit criteria (spec/15 §4, SPEC §20.1)

A working assistant on macOS: voice conversation with the avatar UI, calendar + reminders + notes writes through a permissioned capability pipeline with approval cards, everything reversible and auditable, morning briefing. Work packages in order: P0.1 through P0.12 (Phase 0), then P1.1 through P1.8 (Phase 1). Skip nothing marked as a dependency; the kernel comes before everything because the gate must exist before any self-modification machinery.

## Rules of engagement

1. **One PR per work package**, in roadmap order. Do not merge — Adam merges. Keep PRs moving; don't batch multiple WPs into one PR.
2. Every acceptance test cited in the spec for a WP must exist as a real automated test exercising real behavior. Vacuous tests = defective work.
3. **No secrets anywhere.** No real API keys in code, tests, or fixtures. Tests use canary/fake values. The design puts real keys in the user's Keychain at install time — your code must read them from there at runtime, never embed them.
4. Data model exactness: ULID formats, enum values, schema field names per `spec/01`. Validate against the JSON schemas in tests.
5. Python 3.12 for kernel/core (decided Q19). Swift for the helper (decided Q6/Q21). Electron for the shell. New dependencies need justification in the PR description; prefer versions at least a week old.
6. If a WP is blocked by something physically impossible in your VM (see below), implement everything around the blocker, mark the exact blocked behavior with a failing-xfail test plus a GitHub issue labeled `needs-real-mac`, and move on — do not skip the WP silently.

## Your environment — honest constraints (macOS cloud VM)

- **No microphone or speakers.** The voice loop (P0.8/P0.9) must be built against a canned-audio harness: STT/TTS tested with fixture wav files, latency measured as pipeline time, end-to-end voice interaction untestable — flag as `needs-real-mac`.
- **TCC permissions** (screen recording, accessibility, calendar) cannot be meaningfully granted. Build the helper and its self-test, but expect the permission-dependent tests to xfail; flag `needs-real-mac`.
- **No real user data**: use fixture calendars/reminders/notes. EventKit in a VM may be empty — that's fine, tests must not depend on real data.
- Electron GUI testing works — you have a desktop and can screenshot/click. Use it for the shell (P0.10).
- `sandbox-exec` is deprecated but present — use as specced.
- Kokoro TTS / faster-whisper: if model downloads are too heavy for the VM, build the integration with smaller test models and verify the real ones load at least once; document what you measured.

## Definition of done for THIS session

As many work packages as you can complete properly, in order, each as a reviewed-quality PR. A half-finished WP merged is worse than three finished WPs. When you stop, leave the repo in a state where every merged PR's tests pass in CI, and open a final summary issue: what works, what's flagged `needs-real-mac`, what remains for Stage 1.
