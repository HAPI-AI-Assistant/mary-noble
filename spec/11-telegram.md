# 11 — Telegram Channel

Status: **Draft v0.1** · 2026-12-03 · Owner: Adam Gy. Nemes · Requirement prefix: `TEL`
SPEC trace: Q10, Q13, U9
Depends on: [00](./00-architecture-and-contracts.md) (ARC-014, channels), [01](./01-data-model.md) (approval schemas), [02](./02-kernel.md) (approval manager, secrets).
Feeds: nothing downstream.

---

## 1. Purpose and scope

The phone surface: full-trust channel per Q13 — all tiers including approvals — restricted to your allowlisted user ID, with the hard rule that **no `personal`-class content is ever sent to Telegram** (Q13). This doc exists because Telegram is the largest accepted-risk surface in the system (U9); everything here is about keeping its blast radius exactly as large as you chose and no larger.

## 2. Responsibilities / non-responsibilities

**MUST:** verify the sender's user id on every single update; render approvals from kernel-provided `summary_public` only; rate-limit and log everything; fail closed.
**MUST NOT:** send personal content under any circumstance (not even "just this once"); accept commands from groups/channels/anyone-but-you; store message history beyond operational need; expose the bot token anywhere outside the kernel-held secret.

## 3. Design

### 3.1 Architecture

```
Telegram ⇄ (outbound HTTPS only) face-telegram (child of kernel)
   ├── approval path (Zone 0 logic): kernel-owned renderer/presenter, decisions → approval.respond
   └── chat path (Zone 1 logic): relay to core as a conversation channel (like typed input)
```

TEL-001: `face-telegram` uses long polling `getUpdates` (outbound only — no webhook, no inbound listener, consistent with ARC-001).
TEL-002: allowlist enforcement is the **first line of code** in the update handler, before any parsing: `update.message.from.id != policy.telegram.allowed_user_id ⇒ drop + count`. Drops are counted and a burst (≥ 10/day) is surfaced to you [ASSUMPTION — signal of probing].
TEL-003: the bot token lives in Keychain `telegram_bot_token`, fetched by kernel, passed to the child at spawn as env. Never in files/logs/args (KER-060/062).

### 3.2 What flows where

| Content | Direction | Rule |
|---|---|---|
| your messages to the bot | in | `trust=user`, `input_mode=telegram`; treated exactly like typed input |
| small talk / public answers | out | allowed |
| commands & confirmations | out | allowed ("dentist added — undo?" style, **only if the content itself isn't personal** — see below) |
| approval prompts | out | `summary_public` + facts with personal fields redacted (KER-043); buttons via inline keyboard; decision carries payload_hash back |
| personal content (screen text, mail bodies, calendar details, memory) | out | **never** — structural. The renderer works from `summary_public`; if a field is personal it literally does not exist in the Telegram rendering path |
| "see it on the Mac" | out | the standard answer when the honest answer is personal |

TEL-010: test/property: for a corpus of fixture approvals containing personal args, the emitted Telegram text contains none of the arg strings (same test as KER-T09, telegram endpoint).
TEL-011: **no media upload**. Text only. Photos/files you send are acknowledged but not processed [ASSUMPTION — v1].

### 3.3 Approval UX

```
Mary: 🔐 Approval needed (T2)
      Send email to <3 recipients, names redacted to initials>
      What: mail.send — content visible on the Mac
      Risks: visible to others, can't undo
      [ ✅ Approve ] [ ❌ Reject ] [ ✏️ Changes ]      expires 9:42
```

TEL-020: callback data = `{apr_id, nonce, decision}` — the kernel re-verifies payload hash and expiry server-side; the buttons carry no authority beyond identifying the request (ARC-032/033).
TEL-021: T3 approvals are allowed on Telegram per Q13 — the card always says the risk class plainly ("this changes what I'm allowed to do" / "this changes my own code").
TEL-022: commands `approve`/`reject` by replying to the card also work (inline keyboards are the primary path).

### 3.4 Chat semantics

TEL-030: one Telegram chat = one conversation channel in `timeline.db` (`channel=telegram`); the same Doer/Talker pipeline serves it — responses are text-only (no voice). Turn granularity: message in → answer out; no streaming initially [ASSUMPTION].
TEL-031: because answers may embed personal content (e.g. "your 3pm is with X"), the **response path also passes the personal filter**: before sending, outgoing text is checked against a personal-content detector — conservative rule: if any source ContextItem of the turn was `personal` and not opted-in, the answer is replaced with "that's personal — it's waiting on the Mac" **[ASSUMPTION — simple conservative v1; refinement possible but every relaxation is a widening decision for you]**. Honest cost: many answers become "see the Mac". That's the Q13 design working as intended, and it will feel restrictive — flagged in 16.

### 3.5 Risk surface and mitigations (U9, accepted)

| Threat | Mitigation in place | Not mitigated (accepted by you, Q13) |
|---|---|---|
| random person messages bot | user-id allowlist drop | — |
| your Telegram account hijacked | — | **full control including T3 approvals — accepted risk** |
| bot token leak | Keychain custody, never logged | token theft = attacker becomes the bot (mitigate: revoke fast via BotFather) |
| Telegram servers see metadata | unavoidable | message *content* of personal data never sent |
| phone lost/unlocked | Telegram app security is yours | optional hardening available: Telegram 2FA + kernel "new device re-confirm on Mac" — not enabled (SPEC U9) |

TEL-040: `face telegram off` / telling Mary "stop using telegram" = narrowing, instant. Enabling/changing the allowlisted id = T3.

## 4. Interfaces

| Interface | Shape |
|---|---|
| Telegram Bot API | long polling, outbound HTTPS |
| kernel | child spawn, config push, approval render requests, decision forwarding |
| core | chat relay channel adapter (same interface as hud text input) |

## 5. State and storage

offset cursor (in kernel data dir); per-day drop counters; no message archive beyond normal conversation storage (turns are in timeline.db like everything).

## 6. Failure modes

| Failure | Behavior |
|---|---|
| telegram unreachable | backoff restart; approvals still available on Mac; nothing lost (kernel persists pending) |
| conflicting bot instance (409) | backoff hard, alert once — indicates possible token misuse |
| malformed updates | drop, count |

## 7. Security and privacy

Everything above IS the security section. Plus: egress for this child is network-allowed (it needs api.telegram.org; binary Q23 rule — noted honestly: it could technically reach other hosts; the child is Zone-0-supervised simple code).

## 8. Configuration

Policy `telegram.*` (01 §8): enabled, allowed_user_id, tiers, send_personal (const false — schema-enforced).

## 9. Acceptance tests

| ID | Test | Checks |
|---|---|---|
| TEL-T01 | message from wrong user id dropped pre-parse; counter increments | TEL-002 |
| TEL-T02 | personal-content turn ⇒ "see the Mac" substitution | TEL-031 |
| TEL-T03 | approval card contains no personal arg strings | TEL-010 |
| TEL-T04 | approve via button executes; replayed/expired/wrong-hash rejected | TEL-020 |
| TEL-T05 | T3 possible via telegram per policy; disabling tier in policy blocks | Q13/config |
| TEL-T06 | token never appears in any audit/log artifact | TEL-003 |
| TEL-T07 | disable = instant; re-enable requires T3 | TEL-040 |
| TEL-T08 | media message acknowledged, not processed | TEL-011 |
| TEL-T09 | 409 conflict alerts once, backs off | §6 |
| TEL-T10 **M** | end-to-end on your phone: ask, approve, verify no personal leak in a week of logs | U9 |

## 10. Assumptions, uncertainty, open items

Assumptions: no streaming, text-only, conservative personal filter v1, drop-burst threshold.
Uncertainty: [U-9] as accepted; how annoying the "see the Mac" substitution is in practice (measure, then decide whether refinement is worth the risk).
Open: optional hardening (2FA advice, new-device reconfirm) — available when you want it.

## 11. Decisions needed from Adam

Non-blocking: your Telegram user id goes into policy at setup time (T3, first enable).
