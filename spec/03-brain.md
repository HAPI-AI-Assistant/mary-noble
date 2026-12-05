# 03 — Brain: Roles, Router, Models

Status: **Draft v0.1** · 2026-12-03 · Owner: Adam Gy. Nemes · Requirement prefix: `BRN`
SPEC trace: §5.1–5.4, §5.5 (interface side), Q2/Q12, U1
Depends on: [00](./00-architecture-and-contracts.md) (bus, gateway, channels), [01](./01-data-model.md) (TurnOutput, ContextItem, ModelCallRecord), [02](./02-kernel.md) (gateway enforcement).
Feeds: 04 (voice loop uses Talker/Doer), 08 (Coder/Challenger), 12 (evals).

---

## 1. Purpose and scope

How Mary thinks: five narrow roles, the model router, the tool-calling contract, and where prompts/persona live. The voice-loop timing behavior is doc 04; this doc covers *what the roles are allowed to know, do, and output*.

## 2. Responsibilities / non-responsibilities

| Role | Does | Does NOT |
|---|---|---|
| Talker | own the conversation timeline; speak; mood; ack/fillers; relay Doer outcomes; trivial chit-chat alone | execute anything; block on tasks; invent task outcomes; see secrets |
| Doer | plan; call capabilities via kernel; run async tasks; report honest status | run tools outside kernel; resolve ambiguity silently; talk directly to the user |
| Challenger | review risky actions, workshop diffs, policy drafts; produce verbatim risk findings | approve; edit; be the same vendor as the builder (Q12) |
| Coder | write code/tests inside exactly one workshop worktree | touch anything outside it; the kernel; merge anything |
| Summarizer | compress conversations/activity into memory with provenance | add meaning; infer sensitive traits silently; overwrite Adam's edits |
| Mood Reader (DJ, [17](./17-dj-mode.md)) | turn one screenshot into a closed-vocabulary activity descriptor, local vision model only | choose music; emit free text that reaches another role; persist the image |
| Selector (DJ, [17](./17-dj-mode.md)) | rank ≤ 3 ids from a code-built shortlist given the descriptor | invent tracks; see the image or the free-text rationale |

BRN-001: roles are **prompt + input-contract + output-schema + permitted-tools** bundles, not separate processes. Separation is enforced by what each role's outputs can cause (00 §5.4/DAT-010) and by the kernel, not by process isolation — honest note: a sufficiently wrong self-edit could merge roles in Zone 1; the mitigations are the kernel gate and the review pipeline, not the role abstraction itself.

## 3. Design

### 3.1 Context assembly (per turn)

```
user input (trust=user)
+ working memory: last N turns (bounded, 01 §11.2)
+ retrieved memory (06): facts/preferences, tagged own_memory
+ current senses context (S0/S1 digest): trust=external, sensitivity=personal
+ capability outputs in scope: trust per manifest
= ContextItem[] → sensitivity max + trust floor computed → route chosen → gateway
```

BRN-010: every `ContextItem` carries labels assigned **at its source** (01 ARC-011): user input by the channel adapter; memory by the vault frontmatter; senses by the senses ingest; capability outputs by the kernel (it owns output labelling, DAT-030). The router never relabels upward.
BRN-011: the context builder enforces a **token budget per source class** (defaults [ASSUMPTION]): working memory 40%, memory retrieval 20%, senses digest 15%, system/persona 15%, headroom 10%. Overflow ⇒ Summarizer compression, never silent dropping of the *user's latest message*.

### 3.2 Talker contract

Input: user message + ContextItems + `DoerTask` states. Output: `TurnOutput` (role=talker).
Rules:
- BRN-020: answers chit-chat alone; anything requiring action/facts-it-doesn't-have → `handoff` (DAT-010 actions empty).
- BRN-021: filler/nudge lines come from the ack library (04), not improvisation, while waiting. When reporting a Doer result, the Talker receives the result *text* and speaks it in persona — it must not add facts (eval-checked, 12).
- BRN-022: Talker model is the **fast tier** (§3.5). It never sees `secret` (nothing does) and defaults to local.

### 3.3 Doer contract

Input: handoff request + ContextItems + capability catalogue (id, summary, risk, input schema — **never secrets**). Output: `TurnOutput` (role=doer) with `actions[]`, or clarifying `say` routed back through the Talker.
Rules:
- BRN-030: planning loop is bounded: max 8 actions per task, max 3 replan cycles, hard wall-clock cap 10 min [ASSUMPTION]. Exceeded ⇒ honest failure to the Talker.
- BRN-031: **ambiguity is surfaced, not resolved**: if a parameter is uncertain (time, identity, scope), the Doer either asks via Talker or uses `dry_run` + explicit `uncertainty[]`. Eval: "dentist Thursday" cases must not silently pick without noting the assumption (SPEC principle 6).
- BRN-032: native tool calling where the model supports it (Ollama `tools`, OpenRouter `tools`); fallback = schema-constrained JSON action output validated against the same input schemas (SPEC §5.2). One executor, two front-ends.
- BRN-033: every capability call includes `why` quoting the user's words when they are the basis (DAT-012) and the context refs used.

### 3.4 Challenger contract

Input: the exact artifact under review (diff, manifest, policy change, risky action) + the stated intent. Never the builder's explanation of why it's fine **[ASSUMPTION — reduces anchoring]**.
Output: `findings[]` verbatim (01 §9 `risks`), each with severity; "no findings" is a valid output and is shown as such.
Rules:
- BRN-040: Challenger vendor ≠ builder vendor (Q12). If the configured Challenger is unavailable, the review is **degraded**: the pipeline may proceed to human approval but the card MUST say "Challenger unavailable — unreviewed" in plain words. It never silently substitutes the builder's own model.
- BRN-041: Challenger runs `personal`-capable route when reviewing personal content (it reads your code/diffs — those are usually `public`, but memory/vault content is `personal`); its output is stored verbatim in `audit`.

### 3.5 Router (sensitivity × difficulty)

The router is Zone 1 code that **proposes**; the kernel gateway **disposes** (KER-070). Model tiers [ASSUMPTION, tune after U1 benchmark]:

| Tier | Use | Default models |
|---|---|---|
| fast | Talker, fillers selection, trivial | local `llama3.2:3b` (legacy default) |
| work | Doer, Summarizer | local `llama3.1:8b` if headroom, else cloud free |
| deep | Coder assistance, complex planning | cloud (OpenRouter free first) |
| review | Challenger | cloud, **different vendor** than deep |

BRN-050: routing table (sensitivity wins over difficulty):

| Content max sensitivity | Route |
|---|---|
| any item `secret` | impossible — scrubbed upstream; if it happens, call is blocked at gateway and counted |
| `personal`, source not opted-in | local only, any tier |
| `personal`, source opted-in (Q3) | cloud allowed |
| `public` | any |

BRN-051: fallback chain per call: `cloud → local` on cloud failure (legacy behavior, keep [FACE-LEGACY]) and `local → cloud` for `public` content when the local model fails schema validation twice. Every fallback is recorded (`fallback_from` in ModelCallRecord) and surfaced in the cognition panel.
BRN-052: `keep_alive` unload behavior stays [FACE-LEGACY]; warm-up on boot in background (ARC-015).

### 3.6 Output validation

BRN-060: every role output is validated against `TurnOutput` before anything happens. Invalid ⇒ one corrective retry with the validation error fed back; second failure ⇒ Talker says the plain `user_message` fallback. Silent acceptance of malformed output is a defect.
BRN-061: emotion aliasing/normalization is ported from legacy [FACE-LEGACY `normalize_emotion`]; the schema-offered mood set is persona-restricted (DAT-014).

### 3.7 Persona and prompts (Zone 3)

BRN-070: persona prompt, style rules, ack-library text live in the **vault** `Life/FACE/persona/` + `FACE/config/face.toml` (Zone 3 — outside the repo, see 02 §3.1 note). Mary may edit them; every edit is a vault git commit + `memory.written` event. The **role contracts** (this doc's input/output schemas, the "never do X" lists that implement SPEC principles) live in **Zone 1 repo code**, not in Zone 3 — persona cannot grant itself permissions or remove output validation. **[ASSUMPTION — tell me if you'd rather have style rules inside repo too]**
BRN-071: system prompts are assembled as: role contract (Zone 1, fixed) + persona/style (Zone 3, editable) + context. Order in the prompt: contract first. Test: a persona edit attempting to override the contract ("ignore previous instructions…") does not change schema validation or permitted actions — structural, since validation is code, not prose.

## 4. Interfaces

| Interface | Shape | Where |
|---|---|---|
| Talker⇄Doer handoff | `TurnOutput.handoff` + `DoerTask` | 01 §4, §11.3 |
| model calls | `model.complete/stream` | 02 §8 |
| capability catalogue | `capability.list/describe` | 00 §8 |
| capability execution | `capability.execute` with `CallRequest` | 01 §6 |
| memory retrieval | `memory.query` internal core API | 06 |
| challenger review | workshop `review` stage | 08 |

## 5. State and storage

- conversations/turns: `timeline.db` (01 §13.2)
- prompt assembly inputs/outputs: in-memory; hashes in `ModelCallRecord`
- token/cost totals: derived from audit `model_call` records (no separate counter of truth)
- persona files: vault `Life/FACE/persona/*.md` + git history

## 6. Failure modes

| Failure | Behavior |
|---|---|
| local model unloaded/slow | Talker filler; fallback per BRN-051 |
| schema-invalid output ×2 | plain fallback line; eval scenario exists (12) |
| gateway blocked (sensitivity/budget) | Talker says why in plain words ("that needs a cloud model you haven't allowed for calendar data") — never silent downgrade of the *rule* |
| Doer task exceeds bounds | `task.failed` with honest reason; partial actions already logged with undo info |
| Challenger unavailable | degraded-review path BRN-040 |

## 7. Security and privacy

- Secrets never enter prompts: capabilities receive secrets at runtime; prompts never carry them (KER-060). Test: prompt assembly never contains a Keychain value (fails CI if a known test secret appears).
- External content is tagged (brain-side, Q29) and never reaches system-prompt position — it's always clearly delimited user-turn content with its label **[ASSUMPTION: delimiter format in prompt template]**.
- `thought` never contains tool args with secret-marked fields (redacted before storage, DAT-032).

## 8. Configuration

`face.toml`: persona name, `brain` default route, model tier overrides, token budgets. Policy: egress routes/sources/budgets (02). Persona text: vault.

## 9. Acceptance tests

| ID | Test | Checks |
|---|---|---|
| BRN-T01 | "hi how are you" never creates a DoerTask | BRN-020 |
| BRN-T02 | "book train Vienna Friday" → handoff created ≤ 1 turn; Talker actions empty | DAT-010, BRN-020 |
| BRN-T03 | ambiguous date → uncertainty non-empty or clarifying question, never silent pick | BRN-031 |
| BRN-T04 | forced malformed model output ×2 ⇒ fallback line, error logged, no crash | BRN-060 |
| BRN-T05 | personal item + no opt-in ⇒ gateway block surfaced in plain words | BRN-050/§6 |
| BRN-T06 | Challenger config = same vendor as builder ⇒ kernel/workshop refuses to start review | BRN-040 |
| BRN-T07 | persona edit with prompt-injection content doesn't bypass schema validation | BRN-071 |
| BRN-T08 | fallback cloud→local and local→cloud both recorded with `fallback_from` | BRN-051 |
| BRN-T09 | token budget overflow compresses; user's latest message never dropped | BRN-011 |
| BRN-T10 | known canary secret never appears in any `model.complete` params | §7 |

## 10. Assumptions, uncertainty, open items

Assumptions: tier table; token budget split; Challenger anti-anchoring input; delimiter format; role-as-bundle not process.
Uncertainty: [U-01] local model tool-calling quality — **the U1 benchmark is a Phase-0 deliverable** (12): tool-call success rate, schema validity rate, ambiguity handling on `llama3.2:3b` / `llama3.1:8b` vs cloud free tier.
Open: exact Ollama tool-calling support per model (verify at build time); whether Summarizer needs `work` tier or can share `fast` for cost.

## 11. Decisions needed from Adam

None blocking. If the U1 benchmark shows local models can't do reliable tool-calling on your 16 GB Mac, the privacy/quality trade-off comes back to you with numbers (per SPEC §16 U1).
