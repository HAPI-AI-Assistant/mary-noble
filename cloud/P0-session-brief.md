# Cloud session brief — Mary Noble Phase 0 skeleton (P0.1–P0.4)

> Purpose of this file: the exact brief for a Devin cloud session. **Do not edit casually — it is the contract between Adam and the cloud agent.** Owner: Adam Gy. Nemes.

## Session configuration

- **Platform:** macOS (`platform: "macos"` / `runs-on: macos`)
- **Repo:** https://github.com/HAPI-AI-Assistant/mary-noble (public)
- **Title:** "Mary Noble P0.1–P0.4: schemas, kernel core, approvals, keychain spike"

## Brief (paste verbatim)

You are implementing the first work packages of Mary Noble, a local-first macOS AI assistant. The spec in `spec/` is the binding contract — when in doubt, the spec wins over your judgement, and if the spec is wrong or contradictory you STOP and open a GitHub issue instead of improvising.

Read first, in this order: `spec/README.md`, `spec/00-architecture-and-contracts.md`, `spec/01-data-model.md`, `spec/02-kernel.md`, `spec/12-quality-and-observability.md` (test conventions), `spec/15-roadmap-and-wbs.md` §3.

Implement exactly these work packages, in order:

1. **P0.1 schemas+scaffolding** — generate pydantic models from the JSON Schemas in `spec/01-data-model.md` (they are the source of truth; generation must be reproducible via a script, not hand-copied). Repo layout per `spec/00` file layout section. CI via GitHub Actions: pytest + lint on macos runner. Done when: contract tests green.
2. **P0.2 kernel core** — RPC channels, policy engine + matchers, decision gate, hash-chained audit log, worker spawner, sandbox profile generation + boot probes, per `spec/02-kernel.md`. Done when: KER-T01..T06, T12, T13 pass.
3. **P0.3 approvals** — approval manager, `face` CLI skeleton (explain/undo audit views), minimal approver panel. Done when: KER-T06..T09, QUA-T06 pass.
4. **P0.4 U12 spike: Keychain broker** — implement both candidate paths narrowly, measure, write the recommendation in `docs/spikes/u12-keychain-broker.md`. Done when: recommendation written; DO NOT choose the final path — that is Adam's decision.

Hard constraints (violating any of these = defective work):

- No secrets anywhere. No real API keys, no tokens. Tests use canary/fake values only.
- Do not modify anything under `spec/` — the spec is human-only editable. If implementation reveals a spec error, open a GitHub issue labeled `spec-conflict` describing the contradiction and stop that work package.
- Every acceptance test cited above must exist as a real automated test that actually exercises the behavior — no vacuous tests.
- Follow the data model exactly (ULID formats, enum values, schema field names). Validate against the JSON schemas in tests.
- Python 3.12 for the kernel (Q19 decision). No new dependencies without justification in the PR description; prefer versions at least a week old.
- Open ONE PR per work package, in order. Do not merge them yourself — Adam merges after review.

Out of scope for this session (later WPs, do not start): Swift helper (P0.5), model gateway (P0.6), bus/core (P0.7), voice (P0.8–P0.9), shell (P0.10).

Environment notes: you are on a macOS VM. `sandbox-exec` is deprecated but present — use it as speced. You cannot grant TCC permissions — design so tests don't need them. Voice/audio hardware does not exist — irrelevant for these WPs.
