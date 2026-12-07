# Mary Noble / FACE — Detailed System Specification (index)

Status: **Draft v0.1 of the detailed spec** · 2026-12-03, docs 17–18 added 2026-12-04, doc 19 added 2026-12-05, doc 20 added 2026-12-07 · Decision owner: **Adam Gy. Nemes**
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

Requirement ID prefixes: `ARC` 00 · `DAT` 01 · `KER` 02 · `BRN` 03 · `VOI` 04 · `SEN` 05 · `MEM` 06 · `CAP` 07 · `WRK` 08 · `SHL` 09 · `PRO` 10 · `TEL` 11 · `QUA` 12 · `THR` 13 · `MIG` 14 · `PLN` 15 · `DJM` 17 · `DMS` 18 · `AME` 19 · `AWP` 20.

Style: tables over prose, one fact per line, uncertainty written next to the claim it affects.

## 3. Documents

| # | Doc | Covers | Status |
|---|---|---|---|
| 00 | [architecture-and-contracts](./00-architecture-and-contracts.md) | zones, processes, channels, event bus, kernel RPC, IDs, errors, versioning, data dirs | reviewed, amended post-gate |
| 01 | [data-model](./01-data-model.md) | JSON Schemas, TOML manifests/policy, SQLite DDL, retention | reviewed, amended post-gate |
| 02 | [kernel](./02-kernel.md) | policy engine, approvals, audit chain, secrets, model gateway, sandbox, watchdog | written v0.1 |
| 03 | [brain](./03-brain.md) | roles, router, tool calling, persona storage | written v0.1 |
| 04 | [voice-loop](./04-voice-loop.md) | ack library, Talker⇄Doer handoff, barge-in, wake word, STT/TTS | written v0.1 |
| 05 | [senses](./05-senses.md) | Swift helper, S0–S3, denylist, scrubbing, timeline writer | written v0.1 |
| 06 | [memory](./06-memory.md) | four memories, vault layout, retrieval | written v0.1 |
| 07 | [capabilities](./07-capabilities.md) | folder contract, worker runtime, undo, MCP, builtin catalogue | written v0.1 |
| 08 | [workshop-and-self-edit](./08-workshop-and-self-edit.md) | 9-step pipeline, Devin CLI, auto-merge lane, rollback | written v0.1 |
| 09 | [shell-ui](./09-shell-ui.md) | Electron port, approval cards, inbox, indicators | written v0.1 |
| 10 | [proactivity](./10-proactivity.md) | triggers, budget, morning brief / recap / weekly | written v0.1 |
| 11 | [telegram](./11-telegram.md) | allowlisted full-trust channel | written v0.1 |
| 12 | [quality-and-observability](./12-quality-and-observability.md) | tests, evals, replay, tracing, `face` CLI | written v0.1 |
| 13 | [threat-model](./13-threat-model.md) | assets, adversaries, mitigations, residual risk | written v0.1 |
| 14 | [migration-from-face](./14-migration-from-face.md) | file-by-file port map and lessons | written v0.1 |
| 15 | [roadmap-and-wbs](./15-roadmap-and-wbs.md) | work packages P0–P5 with human gates | written v0.1 |
| 16 | [open-questions-and-uncertainty](./16-open-questions-and-uncertainty.md) | new Qs, extended U-register, accepted-risk ledger | updated post-Gate-1 |
| 18 | [discord-moment-share](./18-discord-moment-share.md) | command-triggered window snapshot to Discord (test case); evals in [`../evals/discord/`](../evals/discord/README.md) | **Draft v0.1, unreviewed** (2026-12-04) |
| 17 | [dj-mode](./17-dj-mode.md) | screen-aware Spotify DJ: capture 10 s before track end, pick next from your pool; S2 lease, roles, veto/undo | **Draft v0.1, unreviewed** (2026-12-04) |
| 19 | [ai-media-editor](./19-ai-media-editor.md) | interest-aware scene analysis and non-destructive cutting for local films/series; provenance-separated taste profile, continuity guard, review-first export | **Draft v0.1, unreviewed** (2026-12-05) |
| 20 | [adaptive-window-placement](./20-adaptive-window-placement.md) | avatar + HOVER panels reposition/resize/dock on tab+focus changes; geometry-first, content-aware opt-in; pins, logged rationale | **Draft v0.1, unreviewed** (2026-12-07) |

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
| Q7 | Kernel protected by `chflags uchg` + separate dir | **00 §3 (hardened: DECIDED Q17 — uchg + sandbox denial)** |
| Q8/Q15 | Wake word "Hey Mary" on-device + push-to-talk; auto-mute on call apps | 04 |
| Q9 | S0 always on, S1 throttled | 05 |
| Q10/Q13 | Mac + Telegram; Telegram full-trust but no `personal` data | 11, 00 §4 |
| Q11 | Names | this README |

## 7. Findings raised by the detailed work — decided at Gate 1 (2026-12-03)

These changed or extended SPEC.md assumptions. Adam decided all of them on 2026-12-03; outcomes in [16](./16-open-questions-and-uncertainty.md) §2, accepted risks in its §3.1 ledger.

| ID | Finding (short) | Doc |
|---|---|---|
| Q17–Q24 | **All decided 2026-12-03** — see [16](./16-open-questions-and-uncertainty.md) §2. Short version: kernel protected by uchg+sandbox denial; T3 approvals via kernel-owned approver panel/Telegram; kernel in Python; model gateway yes; helper is Zone 0; bus auth yes; **no egress proxy** (trust manifest — weaker per-site enforcement, accepted); mic owned by the Electron shell | 00, 16 |
| Q25–Q29 | **All decided 2026-12-03** — audit purge human-only with archive; narrow T2 standing orders allowed; small features may auto-merge; retention 14d/90d; taint tagging brain-only (weaker, accepted) | 01, 16 |

## 8. Open questions after Gate 1 (not decided)

Full text, proposed defaults and decision column in [16](./16-open-questions-and-uncertainty.md) §2.

| IDs | Topic | Raised in |
|---|---|---|
| Q30–Q34 | mail backend, spec-edit protection, where sessions run, vault location, kill-switch hotkey | 06, 07, 08, 05, 15 |
| Q35–Q39 | DJ mode: Spotify access, descriptor taint, vision locality (Q37 decided: local only), phase, Spotify AI clause | 17 |
| Q40–Q44 | Discord moment share: egress surface, approval tier, denylisted pick, audit granularity, phase | 18 |
| Q45–Q50 | AI media editor: input legality/boundary, first output form, taste-source precedence, retention, model route, placement | 19 |
| Q51–Q54 | window placement: phase, yabai dependency, content mode timing, dock undocking behavior | 20 |
