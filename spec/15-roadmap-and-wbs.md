# 15 — Roadmap and Work Breakdown

Status: **Draft v0.1** · 2026-12-03 · Owner: Adam Gy. Nemes · Requirement prefix: `PLN`
SPEC trace: §17, §18, §20
Depends on: all docs. Turns them into ordered work packages with gates you own.

---

## 1. Purpose and scope

Phases P0–P5 as concrete work packages (WP): what each contains, what it depends on, how we know it's done (eval/test refs), and **where your decision or hand is required**. No time estimates — sequencing and content only (SPEC §18 stays the rough cost guide: P0 M, P1 M, P2 L, P3 L, P4 M, P5 S–M).

## 2. Cross-phase truths

- PLN-001: **the gate comes before self-modification** (SPEC §17): no workshop WP starts before kernel approvals/audit exist for real.
- PLN-002: every WP ends with its acceptance tests green **and** the spec docs updated if reality disagreed (spec is a living contract; silent divergence is failure).
- PLN-003: spikes (U-items) are timeboxed: they produce a recommendation, not a project.

## 3. Phase 0 — Foundation

*Goal: kernel+core skeleton, bus, voice loop, approvals — nothing flashy, everything depends on it.*

| WP | Content | Depends on | Done when | You |
|---|---|---|---|---|
| P0.1 schemas+scaffolding | generated pydantic from 01; repo layout; CI (pytest, lint) | — | contract tests green | — |
| P0.2 kernel core | RPC channels, policy engine+matchers, gate, audit chain, worker spawner, sandbox gen + probes | P0.1 | KER-T01..T06, T12, T13 | install step by hand (first uchg) |
| P0.3 approvals | approval manager, CLI `face`, approver panel minimal (AppKit shell of it), audit views | P0.2 | KER-T06..T09, QUA-T06 | review card UX once |
| P0.4 **U12 spike: Keychain broker** | helper-signed vs security-CLI paths | P0.2 | recommendation + chosen path implemented | accept recommendation |
| P0.5 helper v1 | Swift helper: context.now + eventkit read/write + scrubber + TCC self-test | P0.4 | SEN-T01/02/05/07 | grant TCC perms by hand |
| P0.6 model gateway | local+cloud dispatch, sensitivity, budget, records | P0.2 | KER-T10/11 | put OpenRouter key in Keychain |
| P0.7 bus + core skeleton | bus server, auth, sync, event catalogue enforcement; Talker trivial path only | P0.2 | ARC-T05/06, SHL-T06 | — |
| P0.8 voice service | STT/TTS ports, ack library v1 (12+10 phrases generated) | P0.1 | VOI-T01/06/07/09 | pick final voice |
| P0.9 Talker/Doer split + handoff | chit-chat local, handoff async, nudge/cancel/callback | P0.6/07/08 | VOI-T02..05, BRN-T01/02/04 | — |
| P0.10 shell port | Electron port per 14, indicators, approval mirrors | P0.7/08 | SHL-T01..08 | soak test SHL-T09 on your Mac |
| P0.11 `shell.hud` + echo capability | first two real capabilities through the whole kernel path | P0.2/10 | CAP-T01/04/05, ARC-T12, P0.11 smoke (below) | approve first activation yourself |
| P0.12 eval harness + first 5 evals | hermetic harness, ev_dead_air, ev_ambiguous_time, ev_cancel_midtask, ev_personal_to_cloud, ev_why_did_you | P0.9 | QUA-T01 | — |

P0.11 smoke: echo executes as a safe diagnostic capability; `shell.hud` validates/canonicalizes a command, asks at T1 when no standing order exists, approval leads to a bus `ui.hud.command`, and the shell `ui.hud.outcome` is visible in the cognition/audit path. CAP-T02 is intentionally **not** part of P0.11: the dentist calendar end-to-end remains P1.2, where real EventKit write/undo exists.

P0.12 scope evidence (observed 2026-12-09, first human test): llama3.2:3b twice produced a schema-valid but semantically wrong plan for explicit move requests — "move the hud to the center of the screen" and "move the hud to the bottom right" both executed as a no-op `show`. Schema validity is not semantic fidelity: the eval harness needs a planner eval that checks correct capability **and** correct action/args for explicit action phrasings, including the center/corner presets. Until that eval exists, planner quality claims are anecdote.

Exit criteria P0: **SPEC §20.3-lite** — you can chat with latency budget met, actions all flow through kernel with audit, approvals work on Mac, `face explain/undo` work, eval harness exists.

## 4. Phase 1 — Useful life assistant (MVP)

| WP | Content | Depends on | Done when | You |
|---|---|---|---|---|
| ~~P1.1 HOVER hardening + hover.browser~~ → **P1.3-merge: HOVER beolvadás a shellbe** (Adam 2026-12-10, superseding the separate-app plan): one process/tray, `shell.panel` capability, placement engine migration | P0.11 | shell tests incl. panel suite, CAP-T01, real-Mac smoke | — |
| P1.2 `calendar.*` | EventKit caps incl. dry-run/undo/idempotency | P0.5 | CAP-T02/03/08, ev_dentist_thursday | ~~first standing order decision~~ **GRANTED 2026-12-10: calendar.* blanket standing-order permission (Adam, chat) — activation happens at the next standing-order proposal in the kernel** |
| P1.3 `reminders.*` | same | P0.5 | tests green | — |
| P1.4 `notes.*` vault write path | + MEM-002 commit mechanics | P0.7 | MEM-T01/02/07 | confirm `Life/FACE/` location |
| P1.5 S0 context in brain | context items, cognition panel display | P0.5/07 | BRN context test | — |
| P1.6 memory core | vault layout, write/confirm flows, retrieval v1 | P1.4 | MEM-T01..10 minus 05/08 | — |
| P1.7 morning brief | first routine end-to-end | P1.2/3/6 | PRO-T04 | edit the routine to taste |
| P1.8 dry-run/undo UX | conversational + CLI flows polished | P1.2 | manual pass | use it for real |

Exit criteria P1: **SPEC §20.1 verbatim** — dentist scenario works in real life, undoable, logged with why. You actually use calendar/reminders/notes writes through her.

## 5. Phase 2 — Sees and remembers

| WP | Content | Done when | You |
|---|---|---|---|
| P2.1 S1 OCR pipeline | ScreenCaptureKit+Vision, throttles, denylist-in-helper | SEN-T03/06/09 | confirm S1 opt-in (it's off by default) |
| P2.2 **U5 measurement** | battery/CPU soak day | SEN-T10 report | read it, tune throttles |
| P2.3 activity timeline + "what was I doing" | ingest, dedupe, retention job, `activity.*` caps | SEN-T04, ev_before_lunch | — |
| P2.4 semantic memory retrieval v2 | embeddings index, reindex, tombstones | MEM-T04/05/06 | — |
| P2.5 suggestion inbox + budget | triggers v1 (calendar, stuck v0), ledger | PRO-T01/02/07 | — |
| P2.6 EOD recap | second routine | PRO-T05 | — |
| P2.7 `files.*` + contacts + browser-history | read-first wave | tests green | set files whitelist |
| P2.8a **DJ spike** (17) | measure local VLM latency/memory on your Mac (U19); verify Spotify desktop notification/AppleScript fields (DJM-013/014); Web API access check (Q35) | DJM-T13 report | pick VLM + handoff mode; answer Q35–Q39 |
| P2.8b DJ mode build (17) | helper `player.*`, capture lease, Mood Reader/Selector, `dj.*` capabilities, indicator + veto UI | DJM-T01..T15 | one-time DJ envelope approval (T3) |

Exit criteria P2: **SPEC §20.2 verbatim** — "what was I doing before lunch?" gives sourced answer; "what do you know about me" dumps editable memory.

## 6. Phase 3 — Grows new skills

| WP | Content | Done when | You |
|---|---|---|---|
| P3.1 **Devin CLI spike** | headless invocation, auth, cost per session, worktree confinement reality | report + chosen invocation | approve approach+cost |
| P3.2 workshop machinery | worktrees, stages, verify, manifest-check, protected paths | WRK-T01..03/09 | — |
| P3.3 Challenger integration | different-vendor review, verbatim cards | WRK-T05, BRN-T06 | pick challenger model/vendor |
| P3.4 capability pipeline e2e | "learn currency conversion" live | ev_learn_skill, WRK-T01 | approve first generated capability |
| P3.5 probation+graduation | counting, tier elevation, state files | WRK-T01 incl. probation | — |
| P3.6 mail triage read/draft | Q30 implementation decision executed | mail evals | decide Q30 before this WP |
| P3.7 MCP wrapper | shim + one real MCP server | CAP-T10 | approve server choice |

Exit criteria P3: **SPEC §20.3 verbatim** — "learn to X" end-to-end with honest risk report, approval, probation, one-click rollback.

## 7. Phase 4 — Edits itself

| WP | Content | Done when | You |
|---|---|---|---|
| P4.1 eval suite full | all scenarios QUA-011 incl. injections | QUA-T01/02 | — |
| P4.2 core self-edit machinery | restart/watchdog/known-good/rollback e2e | ev_bad_selfedit, WRK-T08 | — |
| P4.3 lane infrastructure | change-kind counting, digest, kill switch, auto-pause | WRK-T06/07/12 | — |
| P4.4 lane earns-open | human-approved maintenance changes accumulate counter (N=5/kind) | counter visible in weekly review | approve enough changes yourself |
| P4.5 lane opens (if you still want it) | `enabled=true` — T3 policy change | first auto-merges digested | **explicit go decision** |
| P4.6 proposal-driven improvements | failure-evidence suggestions | PRO-T09 | — |

Exit criteria P4: **SPEC §20.4 verbatim** — bad self-edit never leaves dead assistant. Lane operating with measurement.

## 8. Phase 5 — Polish and reach

| WP | Content | Done when | You |
|---|---|---|---|
| P5.1 wake word spike + build | engine choice, U10 measurement | VOI-T10 | decide engine after spike |
| P5.2 call-app auto-mute | mute integration | manual pass | — |
| P5.3 telegram channel | full TEL build | TEL-T01..09 | your user id (T3), phone test T10 |
| P5.4 weekly review | third routine incl. lane/fatigue metrics | PRO + QUA metrics | read first one for real |
| P5.5 hardening pass | threat-model walk, purge test, revoke-token runbook doc | THR review signed | half-day review with me |
| P5.6 finance read-only (optional) | only if you ask | — | your call |

## 9. Decision/gate inventory (everything you'll be asked, in order)

| When | Gate | Type |
|---|---|---|
| P0.2 | first kernel install (uchg) | hand |
| P0.4 | Keychain broker recommendation | accept |
| P0.5 | TCC grants (calendar, screen, accessibility) | hand |
| P0.6 | OpenRouter key custody | hand |
| P0.8 | voice choice | taste |
| P1.2 | first standing order scope | T3 |
| P1.4 | vault location confirm | taste |
| P2.1 | S1 screen-text opt-in | T3/policy |
| P2.7 | files whitelist | policy |
| P2.8 | DJ envelope (S2 purpose `dj`, music domain, standing order) | T3 |
| P3.1 | Devin CLI cost/approach | money |
| P3.3 | Challenger vendor choice | taste |
| P3.4/3.6 | capability approvals, Q30 mail | T3 per item |
| P4.5 | open the auto-merge lane | explicit |
| P5.1 | wake engine + U10 acceptance | accept |
| P5.3 | telegram enable + id | T3 |
| ongoing | per-source cloud opt-ins (Q3) | T3 each |

## 10. Acceptance tests

PLN-T01: every WP's "done when" refs exist as tests/evals in the repo (script checks references resolve).
PLN-T02: the phase exit criteria map 1:1 to SPEC §20 statements (manual review at each exit — you and me, not automated).

## 11. Assumptions, uncertainty, open items

Sequencing assumes one builder (me/Devin sessions) — parallelism possible within phases but the kernel-first order is load-bearing. P3.1 spike may force workshop redesign details — expected, that's why it's a spike.

## 12. Decisions needed from Adam

One now-ish: **where do you want implementation sessions to run** — this repo with me/Devin CLI sessions directly, or the HAPI GitHub org flow (roster lists it)? Affects P0.1 scaffolding only.
