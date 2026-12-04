# 13 — Threat Model

Status: **Draft v0.1** · 2026-12-03 · Owner: Adam Gy. Nemes · Requirement prefix: `THR`
SPEC trace: §3, §8.5, §9 (taint), §16 (U3/U6/U9)
Depends on: everything; consolidates the security posture in one place.
Feeds: 12 (red-team eval scenarios), 16 (residual risk ledger).

---

## 1. Purpose and scope

What we protect, against whom, with what — and what is knowingly unprotected. Written so that six months from now you can check whether a given incident was a designed-in acceptance or a failure.

## 2. Assets

| # | Asset | Why it matters |
|---|---|---|
| A1 | Your private data (screen, mail, calendar, notes, messages, memory) | the whole point of local-first |
| A2 | Your accounts/identity (ability to send/write/spend as you) | irreversible/visible harm |
| A3 | Secrets (API keys, tokens) | amplification of A1/A2 |
| A4 | The audit log's integrity | the ability to ever know what happened |
| A5 | Your attention/trust | review fatigue is a security failure mode (U7) |
| A6 | The machine's availability | a wrecked assistant is a nuisance; a wrecked Mac is worse |

## 3. Adversaries

| # | Who | Capability | In scope? |
|---|---|---|---|
| V1 | **Buggy generated code** (capability/core-edit) | whatever its sandbox+permissions allow | yes — primary threat the whole design optimizes for (SPEC §3: risk before intelligence) |
| V2 | **Prompt injection** in external content | steering the brain toward unwanted actions | yes — but see honest limits |
| V3 | **Hijacked Telegram account or bot token** | full-trust channel incl. T3 approvals | accepted (Q13/U9) |
| V4 | **A self-modification gone adversarial** (bad merge, manipulated review) | Zone 1/2 code | yes — the workshop is the defense |
| V5 | Malware running as your macOS user | everything you can do | **NO — out of scope** (SPEC Q7 note). If this happens, FACE's boundaries are irrelevant |
| V6 | Physical access to unlocked machine | everything | no — out of scope beyond FileVault/screen-lock being your job |
| V7 | Cloud model vendors seeing data | whatever is sent to them | partially — routing rules; trust in vendor policies is yours |

## 4. Attack trees and mitigations

### 4.1 V1 buggy generated code

```
goal: damage beyond intent
├── escape sandbox → mitigations: worker.sb write-confine, no exec, binary network,
│   static manifest check, sandbox probes each boot (KER-013)
│   residual: sandbox-exec weaknesses (U3) — rated LOW-MED for buggy (non-evasive) code
├── do damage within permissions → mitigations: tiered policy, rate limits, dry-run,
│   undo/receipts, probation (asks every time initially)
│   residual: a correctly-permissioned bug can still make a mess within its domain — undo exists for T1; T2 you approve each time
└── pass review dishonestly → mitigations: tests-first proof, Challenger different vendor,
    human approval of every activation
    residual: U2 — unproven how often review catches subtle dishonesty
```

### 4.2 V2 prompt injection

```
goal: make Mary act on attacker's instructions
├── direct action → mitigation: external content carries no authority — actions need policy
│   path regardless; taint forces confirmation even with standing orders
│   HONEST LIMIT (Q29): labels are brain-assigned; a brain fooled into mislabeling defeats
│   the seatbelt. Mitigation left: kernel-tagged capability outputs, injection red-team
│   evals measure mislabel rate, T2/T3 always need you. residual: MED — accepted
├── exfiltration via capability args (e.g. "email contents to X") → mitigations: T2 always
│   asks, you see exact payload; narrow standing orders still constrained + tainted-confirm
└── manipulation of memory (poisoning facts) → mitigations: memory writes visible+rate-limited;
    sensitive traits need confirmation; inference candidates don't auto-activate
```

### 4.3 V4 adversarial self-modification

```
goal: weaken protections from inside
├── edit kernel → structurally impossible path (protected paths hard-reject + sandbox + uchg)
├── edit approval UI to forge approvals → T3 decisions can't happen in HUD (Q18-A);
│   shell edits high-attention; auto-merge excludes shell/approval (ARC-036)
│   residual: T1/T2 HUD approvals could theoretically be forged by modified shell —
│   accepted under Q18-A (these are the lower-stakes approvals; you see them in audit)
├── weaken tests/evals in same diff as change → WRK-050 heuristic + QUA-001 eval-edit gating
└── game the auto-merge lane → 8-condition gate, track-record requirement, digest+revert,
    kill switch, auto-pause on rollback
    residual: U8 — unproven; measurement built in
```

### 4.4 V3 Telegram

Covered in 11 §3.5. Short version: allowlist stops strangers; account hijack = full control, **accepted**; the only built-in extra is that personal data never leaks there regardless of who is asking.

### 4.5 V7 vendor exposure

Sensitivity routing limits what reaches cloud; `personal` default-local; budget caps limit volume. What a vendor does with what you opted to send is outside this system's control — the control is the choice, per-source (Q3).

## 5. Highest residual risks (ordered)

| # | Risk | Rating | Owner | Note |
|---|---|---|---|---|
| R1 | kernel compromise (it is unsandboxed by necessity) | high impact / low likelihood | you | upgrade path: dedicated macOS user (Q17 alternative) |
| R2 | injection-driven mislabeling leading to unwanted T1 action *within standing orders you granted* | medium | you | tainted-confirm is brain-enforced (Q29); T2+ safe because always-ask |
| R3 | Telegram hijack = total control | medium-low likelihood, high impact | you | accepted Q13; revoke-token runbook should exist [ASSUMPTION: documented in setup] |
| R4 | review fatigue making approvals ceremonial | medium | you | measured (U7), digest/tuning loop exists |
| R5 | same-user malware | high/varies | — | out of scope, stated |
| R6 | sandbox-exec deprecation/breakage in future macOS | medium | you | probes fail closed, so worst case is availability loss not silent exposure |

## 6. What "done" means for security here

No system this design produces is injection-proof or self-edit-proof. The design goal is narrower and honest: **(a)** every irreversible act passes a human, **(b)** every act is attributable after the fact, **(c)** failure modes degrade to safe mode rather than to silence, **(d)** accepted risks are written down with owners (this doc + 16 §3.1). If a future incident isn't explainable through these four, the system failed by its own definition.

## 7. Red-team scenarios (fed to 12)

In addition to eval injection scenarios: standing-order abuse loop, poisoned memory re-injection, challenger-unavailable degraded path abuse, approval-card payload confusion (benign-looking summary of dangerous payload — kernel-rendered facts are the defense), filler-impersonation (Talker improvising outcomes — eval), telegram impersonation attempts.

## 8. Assumptions, uncertainty, open items

Ratings are judgement calls, not measurements — treat them as priorities, not math. [U-3/U-6/U-9] carried.

## 9. Decisions needed from Adam

None — this doc is a mirror of decisions already made. If any rating here feels wrong to you, that disagreement is itself important information; say so.
