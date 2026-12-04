# Mary Noble / FACE — Detailed System Specification (index)

Status: **Draft v0.1 of the detailed spec** · 2026-12-03 · Decision owner: **Adam Gy. Nemes**
Parent vision: [`../SPEC.md`](../SPEC.md) (v0.2, not modified by this directory). When this directory and SPEC.md disagree, **stop and ask**; neither silently wins. Disagreements found so far are listed in [16](./16-open-questions-and-uncertainty.md).

Naming (SPEC Q11): **Mary Noble** = persona · **FACE** = shell/avatar app and, loosely, the running system · **H.A.P.I.** = the overall research direction.

---

## 1. How to read this

SPEC.md says *what and why*. This directory says *exactly how*, precisely enough that a Coder (Devin CLI) can build a work package without guessing and a human can check the result against a written contract.

Every doc follows the same template (§4), so you can jump to "Acceptance tests" or "Decisions needed" without reading the rest.

## 2. Conventions

| Marker | Meaning |
|---|---|
| **MUST / MUST NOT / SHOULD / MAY** | RFC 2119. MUST = a violation is a defect. |
| `ARC-012` | A numbered requirement. Prefix = doc (table below). IDs are stable; never reused. Acceptance tests cite them. |
| **[ASSUMPTION]** | I guessed. Overrule it. Listed again in the doc's §10. |
| **[OPEN-Qnn]** | A decision that is yours. Has a proposed default; **not decided** until recorded in SPEC §15 / doc 16. |
| **[U-nn]** | Uncertainty tracked in SPEC §16 or [16](./16-open-questions-and-uncertainty.md). |
| **[SPEC §x]** | Traceability back to SPEC.md. |
| **[FACE-LEGACY]** | Behaviour or lesson taken from the existing `AI/Assistant/Face` / `Hover` code. See [14](./14-migration-from-face.md). |

Requirement ID prefixes: `ARC` 00 · `DAT` 01 · `KER` 02 · `BRN` 03 · `VOI` 04 · `SEN` 05 · `MEM` 06 · `CAP` 07 · `WRK` 08 · `SHL` 09 · `PRO` 10 · `TEL` 11 · `QUA` 12 · `THR` 13 · `MIG` 14 · `PLN` 15.

Style: tables over prose, one fact per line, uncertainty written next to the claim it affects.

## 3. Documents

| # | Doc | Covers | Status |
|---|---|---|---|
| 00 | [architecture-and-contracts](./00-architecture-and-contracts.md) | zones, processes, channels, event bus, kernel RPC, IDs, errors, versioning, data dirs | **Gate 1 review** |
| 01 | [data-model](./01-data-model.md) | JSON Schemas, TOML manifests/policy, SQLite DDL, retention | **Gate 1 review** |
| 02 | kernel | policy engine, approvals, audit chain, secrets, model gateway, sandbox, watchdog | planned (after Gate 1) |
| 03 | brain | roles, router, tool calling, persona storage | planned |
| 04 | voice-loop | ack library, Talker⇄Doer handoff, barge-in, wake word, STT/TTS | planned |
| 05 | senses | Swift helper, S0–S3, denylist, scrubbing, timeline writer | planned |
| 06 | memory | four memories, vault layout, retrieval | planned |
| 07 | capabilities | folder contract, worker runtime, undo, MCP, builtin catalogue | planned |
| 08 | workshop-and-self-edit | 9-step pipeline, Devin CLI, auto-merge lane, rollback | planned |
| 09 | shell-ui | Electron port, approval cards, inbox, indicators | planned |
| 10 | proactivity | triggers, budget, morning brief / recap / weekly | planned |
| 11 | telegram | allowlisted full-trust channel | planned |
| 12 | quality-and-observability | tests, evals, replay, tracing, `face` CLI | planned |
| 13 | threat-model | assets, adversaries, mitigations, residual risk | planned |
| 14 | migration-from-face | file-by-file port map and lessons | planned |
| 15 | roadmap-and-wbs | work packages P0–P5 with human gates | planned |
| 16 | open-questions-and-uncertainty | new Qs, extended U-register | **started** (collects findings from 00/01 now) |

**Review gate (decided by Adam):** 00 and 01 were reviewed and the open questions decided on 2026-12-03. Docs 02+ build on the decided contracts.

## 4. Doc template (every subsystem doc)

```
# NN — Title
Status · version · owner · SPEC trace
1  Purpose and scope
2  Responsibilities / non-responsibilities (explicit)
3  Design (normative, numbered requirements)
4  Interfaces (calls, events, files; exact shapes live in 01)
5  State and storage
6  Failure modes (what breaks, what the user sees, what is logged)
7  Security and privacy
8  Configuration
9  Acceptance tests (each cites requirement IDs)
10 Assumptions, uncertainty, open items
11 Decisions needed from Adam
```

## 5. Traceability: SPEC.md section → spec doc

| SPEC § | Topic | Specified in |
|---|---|---|
| 1, 2 | Intent / summary | this README, 00 §1 |
| 3 | Principles | 00 §3 (made enforceable as ARC requirements), 13 |
| 4, 4.1 | Architecture, zones | **00 §2–4** |
| 4.2 | Processes | **00 §2, §5** |
| 5.1 | Roles | 03 (contracts), 01 (shapes) |
| 5.2 | Tool calling | 03, 07 |
| 5.3 | Model router, data classes | 03; egress enforcement in **00 §4 + 02**; classes in **01 §2** |
| 5.4 | Output contract per turn | **01 §4** |
| 5.5 | Voice loop | 04; events in **00 §7** |
| 6, 6.1 | Senses, privacy | 05; policy knobs in **01 §8**; retention in **01 §14** |
| 6.2 | Activity timeline | **01 §11, §13**; writer in 05 |
| 7 | Memory | 06; shapes in **01 §12** |
| 8.1 | Capability folder | 07; manifest in **01 §5** |
| 8.2 | Workshop pipeline | 08; shapes in **01 §15** |
| 8.3 | Core self-edit, auto-merge | 08; thresholds in **01 §8** |
| 8.4 | Watchdog | 02; startup/health in **00 §5** |
| 8.5 | Guard un-editable | **00 §3** (enforcement table), 02, 13 |
| 9 | Permissions, tiers, standing orders, taint | 02; shapes in **01 §6–9** |
| 10 | Proactivity | 10 |
| 11 | Life-management scope | 07 (catalogue), 15 (phases) |
| 12 | Quality | 12 |
| 13 | Audit | **01 §6, §13**; behaviour in 02 |
| 14 | Relationship to today's code | 14 |
| 15 | Decisions Q1–Q16 | each recorded where applied; matrix in 16 |
| 16 | Uncertainty U1–U11 | 16, plus 13 |
| 17 | Phases | 15 |
| 18 | Resources | 12 (budgets), 15 |
| 19 | Non-goals | 00 §2.3, 13 |
| 20 | Definition of success | 12 (turned into acceptance scenarios), 15 |

## 6. Decisions inherited from SPEC §15 (applied, not re-opened)

| Q | Decision | Where it bites first |
|---|---|---|
| Q1/Q14 | Auto-merge lane: ≥5 prior approvals of same kind · ≤40 lines · ≤3/day | 01 §8 (policy), 08 |
| Q2/Q12 | Coder = Devin CLI; Challenger = different vendor than Doer/Coder | 03, 08 |
| Q3 | Cloud for personal data: per-source opt-in, off by default | 01 §8, 02 |
| Q4/Q16 | Permissions configurable by prompt via T3 gate; v1 write scope = calendar + reminders + notes | 01 §8, 02 |
| Q5 | Vault for facts, SQLite for logs | 01 §12–14 |
| Q6 | Swift macOS helper | 00 §2, 05 |
| Q7 | Kernel protected by `chflags uchg` + separate dir | **00 §3 (with a hardening finding, see [OPEN-Q17])** |
| Q8/Q15 | Wake word "Hey Mary" on-device + push-to-talk; auto-mute on call apps | 04 |
| Q9 | S0 always on, S1 throttled | 05 |
| Q10/Q13 | Mac + Telegram; Telegram full-trust but no `personal` data | 11, 00 §4 |
| Q11 | Names | this README |

## 7. Findings raised by the detailed work — decided at Gate 1 (2026-12-03)

These changed or extended SPEC.md assumptions. Adam decided all of them on 2026-12-03; outcomes in [16](./16-open-questions-and-uncertainty.md) §2, accepted risks in its §3.1 ledger.

| ID | Finding (short) | Doc |
|---|---|---|
| OPEN-Q17 | `chflags uchg` alone does not stop the Zone 1 core process (same macOS user) from clearing the flag. Needs core-side sandbox denial and/or a separate user. | 00 §3 |
| OPEN-Q18 | Approval buttons rendered by the Electron shell (Zone 1, self-editable) can be forged by a modified shell. T3 needs a Zone 0 approver surface. | 00 §4, §9 |
| OPEN-Q19 | Kernel implementation language (Python vs Swift) | 00 §2 |
| OPEN-Q20 | Add a **model gateway** to the kernel so sensitivity routing and "which model saw what" cannot be bypassed by a self-edit and API keys never enter the core | 00 §4 |
| OPEN-Q21 | The Swift helper holds the macOS privacy grants (TCC) and so becomes Zone 0 (human-edit-only) | 00 §2 |
| OPEN-Q22 | Local WebSocket needs an auth token + Origin check; today's `/ws` has neither | 00 §6 |
| OPEN-Q23 | Network allowlists for capabilities cannot be enforced by `sandbox-exec` per hostname; route egress through a kernel proxy | 00 §4 |
| OPEN-Q24 | Microphone ownership: Swift helper (indicator + kill switch in Zone 0) vs Electron renderer (as today) | 00 §17, 04, 05 |
