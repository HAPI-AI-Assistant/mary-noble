# 08 — Workshop and Self-Edit Pipeline

Status: **Draft v0.1** · 2026-12-03 · Owner: Adam Gy. Nemes · Requirement prefix: `WRK`
SPEC trace: §8 (all), Q1, Q2, Q12, Q14, U2, U7, U8
Depends on: [00](./00-architecture-and-contracts.md) (zones, enforcement), [01](./01-data-model.md) (WorkshopProposal, SelfEditRecord, policy), [02](./02-kernel.md) (gates ownership), [03](./03-brain.md) (Coder/Challenger), [07](./07-capabilities.md).
Feeds: 09 (approval cards), 12 (eval suite), 15 (phases 3–4).

---

## 1. Purpose and scope

The exact machinery of "learn to X" and "fix yourself": the 9-stage pipeline, how the Devin CLI is confined, what the static checks prove, what you see before approving, the auto-merge lane, probation and rollback. The kernel owns every gate; Zone 1/2 code produces content but cannot pass its own gates.

## 2. Responsibilities / non-responsibilities

**The workshop (kernel-side machinery) MUST:** confine the Coder to one worktree; require tests before code; run verification in sandbox; enforce protected paths; present verbatim review; tag everything for rollback; implement probation; implement the auto-merge lane exactly as policy states.
**MUST NOT:** start work without a human-seeded intent (user intent or accepted suggestion, DAT-077); merge anything touching protected paths; auto-merge outside the lane; interpret the diff semantically (it measures, the Challenger judges, you decide).

## 3. Design

### 3.1 Pipeline (SPEC §8.2, made exact)

```
① intent ─► ② spec+tests ─► ③ build ─► ④ verify ─► ⑤ review ─► ⑥ YOU ─► ⑦ activate ─► ⑧ probation
                                  │           │           │         │
                                  └─ iterate (bounded) ◄──┴─────────┴── changes_requested
                                                                      └─ reject → ⑨-end (audited)
                                                              rollback (any time after ⑦): ⑨
```

| Stage | Actor | Output | Gate to next stage |
|---|---|---|---|
| ① intent | you, or suggestion accepted | `WorkshopProposal{stage=intent}` | kernel: intent text non-empty + user origin verified |
| ② spec+tests | Coder (in worktree) | `SPEC.mini.md` [ASSUMPTION: name] + failing acceptance tests committed **before** implementation code | kernel check: test files exist, reference the manifest/feature, **and fail** against empty impl (tests-first proof — tests that pass before code exists are rejected as fake) |
| ③ build | Coder | implementation | tests now pass in worktree sandbox |
| ④ verify | kernel | `verify` block (01 §15) | all green: tests, lint, types (pyright-based for python [ASSUMPTION]), dry-run with fake data, **manifest-vs-code static check** (§3.3), evals non-regression for core edits |
| ⑤ review | Challenger | verbatim `findings[]` | artifact produced (even "no findings") |
| ⑥ YOU | Adam | approve / reject / changes_requested (+reason, optional) | T3 approval, payload-hash bound to exact diff |
| ⑦ activate | kernel | merge + tag `cap/<id>/<ver>` or `core/<sha>`; hot-load or restart-under-watchdog | health check passes (core edits) |
| ⑧ probation | kernel | `.state.json` counting | N successful uses (05 for caps, DAT-025) |
| ⑨ rollback | you or auto | revert to `tag_before`, one command/button; auto on failed health | — |

WRK-001: iteration bound: max 3 verify↔build cycles and 2 review rounds per proposal, then it goes to you as-is or `abandoned` [ASSUMPTION — prevents infinite token burn].
WRK-002: worktrees live in `FACE/worktrees/<wsp_id>/` on branch `ws/<wsp_id>` off `known-good`; deleted after merge/reject. The Coder's write access is exactly this directory (`coder.sb`).
WRK-003: **protected paths** (kernel-owned list, 00 §3): `kernel/**`, `helpers/macos/**`, `**/*.sb`, `launchd/**`, `policy/**`, `spec/**` [ASSUMPTION — spec edits should be yours too? arguably zone-1.5; flagged in 16], `.git/**` internals, `shell/approval/**` (ARC-036). Diff touching any ⇒ stage forced `rejected` before review (DAT-101). Note: `shell/approval/**` rejection applies to *auto* path; human-approved changes to it are allowed but flagged `high_attention` — correction: protected = hard reject; `shell/approval` = high-attention-not-hard-reject **[ASSUMPTION — reason: you may legitimately want the card UI improved]**.
WRK-004: **suggestion-originated** proposals carry `suggestion_id`; kernel refuses otherwise (DAT-077). Gap-detection itself (noticing repeated failures) is Zone 1 logic that can only *create suggestions*.

### 3.2 Coder invocation (Q2: Devin CLI)

WRK-010: kernel spawns `devin` CLI [ASSUMPTION: headless mode + session api — exact flags determined in the Phase-3 spike; the CLI skill docs are the reference] with:
- cwd = worktree, env scrubbed (no secrets except what it needs for its own vendor auth, which is **Adam's Devin credentials from Keychain, injected by kernel**, never written to disk)
- `coder.sb` sandbox: write = worktree only; network = vendor endpoints (binary sandbox allows outbound — Q23 note: enforcement is best-effort)
- input: the stage instructions (spec-first prompt for ②, implementation prompt for ③) generated from templates in the kernel
- output contract: it must end with the worktree in a clean git state; kernel inspects the diff — the Coder's *claims* are never trusted, only the measured artifacts.

WRK-011: all Coder sessions are recorded: prompt hash, model, session id, cost, diff hash → `SelfEditRecord` (DAT-104) + the Devin session link stored for auditability [ASSUMPTION — link is enough, not full transcript mirroring].

### 3.3 Manifest-vs-code static check (SPEC §8.2.4)

For capabilities (and core edits touching network/fs):
1. parse the worktree code (AST for Python): collect imports opening sockets (`httpx`, `requests`, `socket`, `urllib`), file writes outside temp, subprocess use, env reads.
2. compare with manifest declarations: `network` non-empty required if socket-ish imports exist (binary semantics, Q23); `fs.write` covers write paths; `secrets` covers env reads of `SECRET_*` pattern.
3. mismatch ⇒ `verify.manifest_check.ok=false`, auto-fail, mismatches listed verbatim.
WRK-020: honest limitation: static analysis is conservative, not sound — dynamic resolution can evade it. It's a tripwire, not a proof; the real defense is review + sandbox + your approval. Stated in 13.

### 3.4 The approval card content (SPEC §8.2.6)

Kernel-rendered (KER-043), for workshop approvals:
```
capability activation:  "new skill: train-booking — search and book trains"
  what: creates bookings on oebb.at using your stored confirmation email
  touches: network oebb.at; reads mail; writes calendar
  permissions: network + mail.read + calendar.write   secrets: none
  risks (Challenger, verbatim): …
  diff: 3 files, +210/−0 · full diff: <path>
  probation: first 5 uses will ask each time
  undo: one-click rollback, tag cap/train-booking/1.0.0
```
WRK-030: `changes_requested` sends your text back into stage ③ as guidance (counted in iteration bound).

### 3.5 Auto-merge lane (Q1/Q14, decisions incl. Q27)

Eligibility — ALL must hold, computed fresh at merge time (DAT-102):

| # | Condition | Source |
|---|---|---|
| 1 | `autonomy.auto_merge.enabled = true` — and it starts **false** until the track-record counter fills (SPEC Q1 note: the lane earns its way open) | policy |
| 2 | zone ∈ policy zones (1/2), no protected paths, not `shell/approval/**` | diff |
| 3 | changed lines ≤ 40, files small count | diff |
| 4 | no new permissions, network hosts, dependencies (lockfile/manifest diff empty) | static check |
| 5 | tests + eval green, zero high-severity Challenger findings | verify/review |
| 6 | same `change_kind` (zone, path_prefix, class) approved by you ≥ 5 times before | audit count |
| 7 | ≤ 3 auto-merges today | audit count |
| 8 | capability not in probation (16-T6) | state |

WRK-040: each auto-merge: individual tag `am/<date>/<seq>` (one-step revert), `SelfEditRecord` with `decision.mode=auto_merge`, post-hoc digest event same day ("I merged 2 small changes today: …" with revert buttons) [SPEC §8.3].
WRK-041: **kill switch**: `auto_merge.enabled=false` is narrowing → instant on your word. The kill switch is also automatic: any rollback of an auto-merged change ⇒ lane pauses until you re-enable [ASSUMPTION].
WRK-042: measurement for U7/U8: approval rate, digest dismissals, auto-merge revert rate — tracked in audit; surfaced in weekly review.

### 3.6 Core self-edit specifics (SPEC §8.3)

- everything above, plus: full test suite **and** eval suite non-regression (12); diff ≤ 300 lines hard cap [ASSUMPTION per SPEC]; restart-under-watchdog with health check (02 §3.3); `known-good` tag updated only after health passes.
- WRK-050: a core edit may not change its own tests to weaker assertions in the same diff — heuristic check: test-file diffs in a core-edit proposal force `high_attention` + lane exclusion [ASSUMPTION — heuristic, not proof].

### 3.7 Proposal-driven improvements

Zone 1 can propose ("I noticed X keeps failing, here's a fix") only as suggestions (10); entering the workshop requires your accept. The proposal includes the failure evidence (audit refs) so you can judge whether it's real [SPEC §17 Phase 4].

## 4. Interfaces

| Interface | Shape |
|---|---|
| `workshop.propose` | K-CORE/KUI: `{kind, intent, suggestion_id?}` → proposal id |
| `workshop.status/list` | query |
| `workshop.decide` | via `approval.respond` (T3) |
| `workshop.rollback` | KUI + core request → T3-lite? **[ASSUMPTION: rollback is narrowing/safe → instant on your word or automatic on health fail]** |
| bus events | `workshop.*` (00 §7.6) |

## 5. State and storage

`WorkshopProposal` records in `FACE-Kernel/data/registry.json` [ASSUMPTION] + `workshop_stage` audit records + worktrees + git tags. Self-edit records in audit (`selfedit`).

## 6. Failure modes

| Failure | Behavior |
|---|---|
| Coder CLI unavailable/crashes | proposal `abandoned` with reason; nothing half-merged (merge only happens at ⑦) |
| verify flake | rerun once; persistent fail = honest fail, shown |
| health check fail after activation | auto rollback + notify (SPEC §8.4) |
| Adam rejects after changes ×2 | proposal `abandoned`, reason logged — no pestering |
| worktree disk leak | cleaner removes stale worktrees > 7 days [ASSUMPTION] |

## 7. Security and privacy

- strongest enforcement in the system lives here: worktree confinement (sandbox), protected paths (diff gate), payload-bound approvals, vendor-independent review, secrets hygiene for the coder.
- diffs may contain personal data (your vault) — the approval card's public summary redacts (KER-043); full diff view is Mac-only.

## 8. Configuration

Policy `autonomy.*` (01 §8). Iteration bounds in kernel constants. Devin CLI path/version pinned in `face.toml` [ASSUMPTION].

## 9. Acceptance tests

| ID | Test | Checks |
|---|---|---|
| WRK-T01 | end-to-end "learn to X" toy capability: all stages, card contents, activation, probation counting, graduation | pipeline |
| WRK-T02 | tests that pass before code ⇒ rejected (tests-first proof) | ② gate |
| WRK-T03 | diff touching `kernel/x` ⇒ rejected pre-review; touching `shell/approval` ⇒ high-attention not auto | WRK-003 |
| WRK-T04 | manifest mismatch (undeclared socket import) ⇒ auto-fail | §3.3 |
| WRK-T05 | forged approval for modified diff (hash mismatch) ⇒ no merge | KER-041 |
| WRK-T06 | auto-merge lane: simulate counter fill; verify each of the 8 conditions gates correctly; rate limit day cap | §3.5 |
| WRK-T07 | auto-merged change rollback ⇒ lane pauses | WRK-041 |
| WRK-T08 | health fail post-merge ⇒ auto rollback to known-good, audit chain complete | §3.6 |
| WRK-T09 | Coder can write only worktree: probe paths inside coder.sb | WRK-002 |
| WRK-T10 | test-weakening heuristic triggers lane exclusion | WRK-050 |
| WRK-T11 | suggestion-origin without accept ⇒ refused | DAT-077 |
| WRK-T12 | digest emitted same day with correct refs; one-click revert works | WRK-040 |

## 10. Assumptions, uncertainty, open items

Assumptions: iteration bounds, 300-line cap, worktree retention, lane auto-pause, spec/ protected, test-weakening heuristic, Devin CLI invocation details pending spike.
Uncertainty: [U-2] honesty of generated tests (tests-first proof helps but gaming is possible — a test can be written to pass trivially; mitigations: Challenger reads tests too, evals are kernel-owned not generated); static check evasion; lane psychology [U-7/U-8].
Open: exact Devin CLI headless interface (Phase-3 spike); whether spec/ should be workshop-editable at all (currently protected — flagged for your call).

## 11. Decisions needed from Adam

Non-blocking: should `spec/` be editable through the workshop (human-approved) or stay protected-hard? My default: protected — specs are your contract with the system.
