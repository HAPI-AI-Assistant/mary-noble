# 16 — Open Questions and Uncertainty Register

Status: **Started at Gate 1** (collects what docs 00 and 01 raised; extended by every later doc) · 2026-12-03 · Owner: Adam Gy. Nemes · Requirement prefix: n/a

**Q17–Q29 were decided by Adam on 2026-12-03** (Gate 1 review). Outcomes are recorded in the rightmost column. Where a decision weakens a default protection, the accepted risk is restated plainly in §3.1 below — visible, not smoothed.

## 1. SPEC §15 decisions carried forward (already yours)

Q1–Q16 are recorded in SPEC §15 and applied as listed in [README §6](./README.md). None is re-opened here.

## 2. New questions raised by the detailed spec

| # | Question | Raised in | Proposed default | Alternatives | Why it matters | Your decision |
|---|---|---|---|---|---|---|
| Q17 | How is the kernel really protected from the Zone 1 core? | 00 §3.2 | `uchg` on an *installed copy* + `core.sb` denies write/`chflags`/UDS access to the kernel tree | dedicated macOS user `_face_kernel`; `uchg` only (weak) | `uchg` alone is clearable by any same-user process, including an edited core | **uchg + sandbox denial** |
| Q18 | Who renders and accepts approvals? | 00 §9 | **A**: T3 only via Zone 0 approver panel or Telegram; T1/T2 via HUD | **B** approver panel for T2+T3; **C** HUD for all | A self-edited shell could forge approvals | **A: T3 approver panel/Telegram** |
| Q19 | Kernel language | 00 §2.2 | Python 3.12, Swift helper brokers Keychain | Swift kernel | attack surface, signing, Keychain ACLs vs build speed | **Python** |
| Q20 | Kernel model gateway (all model calls via kernel) | 00 §4 ARC-012 | Yes | direct calls from core (then §5.3 enforcement is only as good as the unedited core) | sensitivity routing, "which model saw what", budget caps, key custody | **Yes, gateway** |
| Q21 | Swift helper is Zone 0 (human-edit-only) | 00 §2.2 | Yes | Zone 1 helper (then TCC grants are exposed to self-edits) | adding a sense = you edit Swift | **Yes, Zone 0** |
| Q22 | Bus auth: per-boot token + Origin check; plain browser tab disallowed | 00 §6.3 | Yes | keep open loopback | legacy `/ws` is drivable by any local web page | **Yes, token + Origin** |
| Q23 | Egress proxy for workers and coder | 00 §4 ARC-013 | Yes | trust manifest `network` field only | `sandbox-exec` can't allowlist hostnames | **NO proxy — accepted weaker enforcement** |
| Q24 | Microphone ownership | 00 §17 | Swift helper (indicator + kill switch in Zone 0) | Electron renderer (as today) | privacy invariants should not live in self-editable code | **Electron shell (mic in Zone 1)** |
| Q25 | Audit purge allowed? | 01 §14.2 | procedure exists, human-only, never automatic, requires archive | never purge | "auditable forever" vs size/privacy | **human-only purge with archive** |
| Q26 | Standing orders cover T1 only | 01 DAT-040 | Yes | allow T2 with narrow constraints | auto-sending/deleting on a standing order is the risk SPEC §9 avoids | **narrow T2 allowed** |
| Q27 | `new_feature` changes never auto-merge | 01 DAT-103 | Yes | allow when small | keeps the lane to maintenance-type changes | **small features may auto-merge** |
| Q28 | Retention: activity 14 d raw, conversations 90 d raw | 01 §14 | as listed | different numbers | privacy vs usefulness | **14 d / 90 d** |
| Q29 | Taint = kernel-observed ∪ core-claimed | 01 DAT-030 | Yes | core-claimed only | core can't launder external content | **brain-only** |

### Questions raised after Gate 1 (by docs 02–15)

| # | Question | Raised in | Proposed default | Your decision |
|---|---|---|---|---|
| Q30 | Mail backend: Apple Mail via helper (local, already granted) vs Gmail API (AISecretary heritage, cloud tokens) | 07 §4.8 | Apple Mail via helper first | — needed by Phase 3 |
| Q31 | Is `spec/` workshop-editable with human approval, or hard-protected? | 08 WRK-003 | hard-protected — specs are your contract | — |
| Q32 | Where implementation sessions run: this repo directly vs HAPI GitHub org | 15 §12 | this repo directly | **local Devin on Adam's Mac, in this repo (2026-12-08)** |
| Q33 | `Life/FACE/` as vault location for memory | 06 §11 | yes, as speced | — |
| Q34 | Kill-switch hotkey `Control+Alt+M` clash check | 05 §11 | keep unless it clashes | — |
| Q35 | DJ: pool source and Spotify access | 17 §11 | Web API OAuth (Premium) read of listed playlists + queue handoff | — |
| Q36 | DJ: taint treatment of closed-vocabulary screen descriptor (`taint=false`, residual risk stated) | 17 §3.5 | accept as stated; else DJ unusable | — |
| Q37 | DJ: vision locality | 17 §11 | local only | **local only (2026-12-04)** |
| Q38 | DJ: phase placement | 17 §11 | Phase 2, WP P2.8, spike first | — |
| Q39 | DJ: Spotify "no ingestion into AI" clause vs local Selector seeing own-library titles | 17 §7 | acceptable (local, no training) — your interpretation call | — |
| Q40 | Discord as a third sanctioned egress surface/domain (Q10/Q13 covered Mac + Telegram only) | 18 §11 | own policy domain `discord`, channel-id allowlist | — |
| Q41 | Approval tier for a screen share to Discord | 18 §11 | T3 every time; narrow standing order possible | — |
| Q42 | Denylisted/fuzzy pick edge behavior | 18 §11 | refuse-and-explain, offer next candidate | auto-substitute (riskier) |
| Q43 | Audit metadata granularity for shares | 18 §11 | app + hashed title + msg_id | full title / metadata-only |
| Q44 | Phase placement for Discord moment share | 18 §11 | Phase 2, with DJ senses work | Phase 1 for the wow demo |
| Q45 | AI media editor input boundary | 19 §12 | local legally playable files only; no DRM/stream ripping | include lawful personal disc backups; defer streaming entirely |
| Q46 | AI media editor first output form | 19 §12 | reviewable edit decision list + playlist before rendered output | direct render first / analysis-only first |
| Q47 | Taste-source precedence | 19 §12 | explicit rules > confirmed interview > behavior/imports > external ratings > inference | flat weighted blend / manual-only |
| Q48 | Media-analysis retention | 19 §12 | keep derived scene features; delete raw extracted frames after analysis | keep everything / delete all derived data after export |
| Q49 | Media-analysis model route | 19 §12 | local-only v1; cloud only after explicit per-source opt-in | cloud-assisted media analysis |
| Q50 | AI media editor placement | 19 §12 | experimental post-P3/optional work package, not core MVP | separate Zettelkasten project / Phase 2 spike |
| Q51 | Window placement phase | 20 §11 | Phase 2 with P2.8 | **earlier — before the other Phase-2 features (2026-12-07)** |
| ~~Q52~~ | ~~Helper may use yabai when present~~ | 20 §11 | **DECIDED 2026-12-10: yabai-when-present + fallback** | — |
| ~~Q53~~ | ~~Content-aware placement timing~~ | 20 §11 | **DECIDED 2026-12-10: geometry v1 first, content mode specced but deferred** | — |
| ~~Q54~~ | ~~Edge-docked panels auto-undock~~ | 20 §11 | **DECIDED 2026-12-10: auto-undock when space reappears** | — |

### Spec edits needed (small, mechanical — flagged for transparency)

| # | What | Why | Where |
|---|---|---|---|
| E1 | `egress.route[].cost_per_mtok` field added to PolicyFile schema | budget enforcement needs per-model cost (02 §8) | 01 §8 |
| E2 | ~~`tier_upgrades` rule~~ → DECIDED 2026-12-10: `escalation_probe` in CapabilityManifest (DAT-111) — kernel-side pre-flight `eventkit.read kind=event`, `has_invitees` ⇒ T2 | per-call tier upgrade mechanism (07 §4.3) | 01 §5 |
| E3 | x-redact convention documented in capability input-schema conventions | secret-shaped args (01 §17 U16) | 07 |
| E4 | `egress.route` `local_vision` entry (vision-capable Ollama model, `max_sensitivity=personal`) | DJ Mood Reader (17 §3.4) — today's `local` route is text-only | 01 §8 |
| E5 | `senses.s2_purposes` policy key (array, default `[]`; widening = T3) and `music` domain | purpose-scoped S2 lease (05 SEN-013, 17 §3.1) | 01 §8 |
| E6 | `[dj]` section in `face.toml` schema; new bus events `dj.*` | 17 §8, §4 | 00 §7, 01 |

### Spec-conflict decisions from the P0 build (decided 2026-12-07, authority: Adam delegated small mechanical decisions)

| # | Conflict (found by cloud agent measurement) | Decision |
|---|---|---|
| SC1 | verbatim `core.sb` cannot start Homebrew Python (missing `file-read-metadata` on `/opt`); unresolved symlinked substitutions silently disable kernel-tree deny | add the metadata rule; substitution must use resolved real paths — spec 02 amended |
| SC2 | T1 `auto` tier had no truthful ActionRecord approval mode | new mode `auto_policy` added — spec 01 amended |
| SC3 | `deny default` blocks `process-fork`, making the exec allowlist dead letter | `(allow process-fork)` added — spec 02 amended |
| SC4 | no role value for human-initiated calls | `user` added to Role enum — spec 01 amended |
| SC9 | keychain service name inconsistent (`ai.face.` vs `ai.face.secrets.`) | `ai.face.secrets.<name>` — spec 02 amended |
| SC5-8, 11-13 | P0.3/P0.5 implementation assumptions (undo supersedes, restart re-present, idle ≥ 60 s, etc.) | accepted as implemented; reviewed when PRs merge |
| SC10 | `kSecAttrAccessibleAfterFirstUnlock` needs data-protection keychain + provisioning | deferred — tied to U12 signing-identity decision, still Adam's |

## 3.1 Accepted-risk ledger (decisions that consciously weakened a default)

These are **client decisions**, honored as made. They are listed here so a future reader — including Adam — sees the trade-off explicitly rather than discovering it. No re-asking; this is a record.

| Decision | What you gain | What you gave up | Partial mitigation left |
|---|---|---|---|
| Q23: no egress proxy | less build cost, simpler | per-website enforcement for capability network use — a network-capable skill can technically reach any host, and there is no per-request network log | network is still binary off-by-default per capability; manifest host list is checked at activation review; you approve each skill personally |
| Q24: mic in the face app | cheaper, same as prototype | the mic-live indicator and auto-mute are enforced by self-editable code | shell edits are high-attention in review (ARC-036); wake-word path still helper-owned when it arrives; push-to-talk unaffected |
| Q29: brain-only content tagging | simpler, cheaper | the anti-manipulation seatbelt depends on the brain staying unedited — a bad self-edit could mislabel outside content as safe | capability outputs the kernel runs are still tagged external by the kernel; injection red-team scenarios in the eval suite measure it |
| Q26: narrow T2 standing orders | convenience (e.g. "may email these 3 people") | irreversible/visible actions can happen without per-act approval within the narrow scope | constraints are machine-checked; tainted context still forces a per-act confirmation; every use is logged with the order id |
| Q27: features in auto-merge lane | faster self-improvement | the lane's blast radius is bigger than "maintenance only" | ≤40 lines, ≤3/day, no new permissions/hosts/deps, no high Challenger findings, post-hoc digest + one-click revert, kill switch |

## 3. Uncertainty register

Carried from SPEC §16: **U1** local model quality · **U2** self-edit reliability · **U3** sandbox strength · **U4** TCC/signing UX · **U5** OCR battery · **U6** prompt injection · **U7** review fatigue · **U8** auto-merge vs principles · **U9** Telegram control channel · **U10** wake word false accepts · **U11** filler tolerance. Unchanged; see SPEC §16 for text.

New from the detailed spec:

| ID | Uncertainty | Raised in | Mitigation / how we'd find out | Owner |
|---|---|---|---|---|
| U12 | Keychain ACLs by code signature work cleanly for a signed Swift binary, awkwardly for a Python kernel | 00 §17 | Spike in Phase 0 (WP0.x): store/read a secret from kernel and helper under the ACL; measure prompts | Adam decides signing approach |
| U13 | Can the helper/renderer capture mic while a call app holds it? affects Q15 auto-mute | 00 §17 | Spike: Zoom/Meet + wake word armed | Adam |
| U14 | Brain-only taint (Q29) is incomplete for content that enters via paths not routed through the kernel (e.g. pasted web text in a vault note) | 01 §17 | `trust` in memory frontmatter; spec in 06; red-team scenario in evals | Adam |
| U15 | Hash chain proves tamper-after-the-fact, not a compromised writer | 01 §17 | Optional external anchoring of chain head | Adam (opt-in) |
| U16 | `x-redact` marking depends on capability authors | 01 §17 | Static check warns on secret-looking arg names (08) | Adam |
| U17 | Sandbox cost on Python worker cold start (≤300 ms budget) | 00 §13 | Measure in Phase 0; warm pool for builtins if missed | Adam |
| U18 | Can 40 changed lines (Q14) express a meaningful change, or will the lane never open? | 01 §8 | Track in the first 20 workshop runs | Adam |
| U19 | Local VLM can't meet the ~7 s capture→pick budget within the 16 GB / ≤5 GB-resident envelope; `local` route is text-only today | 17 §10 | Spike P2.8a / DJM-T13; options if it fails: larger `lead_s`, smaller VLM, or S0+S1-only (no image) | Adam |
| U20 | Spotify Developer Policy forbids ingesting Spotify content into AI models; whether a local Selector reading own-library titles is covered is unresolved | 17 §7 | Q39; fallback: tags/ids only | Adam |
| U21 | Spotify desktop scripting/notification surface and Web API terms may change under us | 17 §10 | verify in spike; helper-isolated so a change touches one Zone 0 module | Adam |
| U22 | Activity→music mapping may feel arbitrary; learning loop value unproven | 17 §10 | `dj_pick` outcomes reviewed in weekly review | Adam |
| U23 | Can window metadata + task context pick the right "wow" window reliably, or does the pick need vision (S2 image → VLM)? v1 assumes metadata suffices | 18 §10 | if picks feel wrong, revisit with vision — reopens locality/tier questions | Adam |
| U24 | Discord specifics: image size limit per guild boost level, caption+file in one message — trivially verifiable on first real post | 18 §10 | first live test | Adam |
| U25 | Can local visual/audio/subtitle analysis produce useful scene features on a 16 GB Mac within acceptable time and memory? | 19 §11 | spike on generated/CC0 fixtures before any build commitment | Adam |
| U26 | Can storyline/event causal importance be estimated well enough locally, or does it require a stronger cloud model Adam may not want for personal media? | 19 §11 | compare local transcript-only vs local multimodal vs redacted-cloud pilot; measure evidence quality, not vibes | Adam |
| U27 | Are Trakt/watch-history signals predictive of scene-level taste, or only of series-level taste? | 19 §11 | calibration study against explicit pairwise scene choices | Adam |
| U28 | Is anonymous character clustering + user labeling good enough for character-based preferences? | 19 §11 | fixture/pilot test with a small number of user-labeled clusters | Adam |
| U29 | Does compressed/skipped viewing increase useful control or mainly reduce friction in a binge loop? | 19 §11 | expose time saved/attention intensity; optional protective mode; review outcomes explicitly | Adam |
| U30 | Do yabai signals cover all focus-change cases, or is AX observation needed (permission cost)? | 20 §10 | spike; fallback designed | Adam |
| U31 | Do webview panels animate smoothly at 60fps during bounds animation? | 20 §10 | HOVER-side spike; fallback fade-snap | Adam |

## 4. Contradictions or tensions with SPEC.md v0.2 found so far

SPEC.md is not edited by this directory; these are for you to rule on.

| # | Tension | Where | Suggested resolution |
|---|---|---|---|
| T1 | SPEC §4.1 lists kernel contents without a model gateway; §5.3 requires "router records which model saw what" | SPEC §4.1 vs §5.3 | Add gateway to Zone 0 list (Q20) |
| T2 | SPEC §8.5 says kernel is un-editable "by the guarded", Q7 chooses `uchg`, which a same-user process can clear | SPEC §8.5/Q7 | Q17 |
| T3 | SPEC §8.2.6 puts approval cards in the HUD (Zone 1) while §3.4 says the guard cannot be edited by the guarded | SPEC §8.2 vs §3 | Q18 |
| T4 | SPEC §11 lists "Browser panels (HOVER)" as Phase 1 T1, but HOVER's control API (`127.0.0.1:8791`) is unauthenticated | SPEC §11, Hover/AGENTS.md | `hover.browser` must add a shared-secret header in HOVER before Phase 1 ships (14) |
| T5 | SPEC §6 S3 puts wake word in Phase 5 yet §5.5 barge-in/voice loop is Phase 0 | SPEC §17 | Barge-in via push-to-talk first; wake word later (04) |
| T6 | SPEC §9 says standing order makes T1 auto; §8.2.8 says probation runs T1 as T2 — consistent, but an auto-merge-lane change to a *probation* capability is ambiguous | SPEC §8.2/§8.3 | auto-merge never applies to capabilities still in probation (08) |
| T7 | `shell.hud` is declared T1/reversible, but correct automated undo needs pre-action shell bounds/mode/visibility in the receipt and actuator outcomes are not yet written back into kernel action records | 07 §4.1 vs CAP-020 and the P0.11 bus-actuator design | either build shell-state receipts + an actuator-outcome kernel RPC before claiming full CAP conformance, or keep P0.11 explicitly transitional with approval cards saying automatic undo is absent |

## 5. How this file is maintained

- Each later doc appends its own new Q/U entries here in the same table shapes, with the doc id in "Raised in".
- A question moves to "decided" only when you say so; the decision is then written into SPEC §15 (by you) and the matrix in the README is updated.
