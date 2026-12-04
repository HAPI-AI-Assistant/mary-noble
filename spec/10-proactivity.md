# 10 — Proactivity: Helpful, Not Annoying

Status: **Draft v0.1** · 2026-12-03 · Owner: Adam Gy. Nemes · Requirement prefix: `PRO`
SPEC trace: §10, U7
Depends on: [01](./01-data-model.md) (Suggestion, interruption ledger), [05](./05-senses.md) (triggers data), [06](./06-memory.md) (routines, dismissal learning), [04](./04-voice-loop.md) (callbacks).
Feeds: 09 (inbox), 11 (Telegram mirrors).

---

## 1. Purpose and scope

When Mary speaks up uninvited, what it costs, when she stays silent, and the three rhythm artifacts (morning brief, end-of-day recap, weekly review). Default everywhere: **suggest, don't act** (SPEC §10).

## 2. Responsibilities / non-responsibilities

**MUST:** only interrupt within budget and suppression rules; always give a reason with provenance refs; learn from dismissals; write rhythm artifacts to the vault where you can edit them.
**MUST NOT:** act on a suggestion without acceptance; interrupt during DND/fullscreen/meetings unless urgent; repeat a dismissed suggestion in the same shape; inflate urgency to jump the budget.

## 3. Design

### 3.1 Trigger catalogue

| Trigger | Source | Example | Default cost |
|---|---|---|---|
| event soon | calendar read (S0 layer / EventKit) | "dentist in 10 minutes" | 1 |
| calendar conflict | same | two events overlap tomorrow | 1 |
| deadline in vault | notes scan (dates in `Life/` tasks) | "the tax thing is due Friday" | 1 |
| stuck pattern | activity timeline: same error visible / same app+doc loop ≥ N min [ASSUMPTION: 25 min] | "you've been on this error a while — want me to look?" | 1 |
| VIP mail | mail triage (Phase 3) | important unread | 1 |
| task callback | Doer completion (VOI-030) | "that summary is done" | 1 |
| capability gap | repeated failures/requests | "you've asked 3 times about trains — I could learn that" | 0 (inbox only) |
| self-edit proposal | workshop | "I can fix the thing that keeps failing" | 0 (inbox only) |
| rhythm | clock | morning brief etc. | 0 (scheduled, expected) |

PRO-001: cost 0 items never interrupt — they are inbox-only. Cost ≥ 1 items may interrupt (voice/card) only within budget.
PRO-002: `urgent` can exceed suppression only for: events starting ≤ 10 min with travel implications, or explicit user-configured VIP rules [ASSUMPTION]. Urgency is defined in policy, not by the model — the model proposes, the rule decides.

### 3.2 Interruption budget and suppression

```
budget: max 3 interruptions/hour (rolling), max 8/day [ASSUMPTION, SPEC said 3/h]
suppress when: DND on OR frontmost app fullscreen OR in-meeting (calendar says so / call app frontmost)
suppressed → inbox card with suppressed_reason in interruption_ledger
```

PRO-010: the ledger (01 §13.2) records every interruption and every suppression — data for U7 tuning and weekly review ("I interrupted you 11 times this week, you dismissed 8 — I'll quiet down").
PRO-011: dismissal learning: dismissals with reason update a per-kind score in `kv_meta`; kinds with dismissal rate > 60% over 2 weeks get demoted to inbox-only automatically, and the weekly review says so plainly [ASSUMPTION — mechanism simple on purpose].

### 3.3 Rhythm artifacts

| Artifact | When | Content | Where |
|---|---|---|---|
| morning brief | first interaction after 6am or 8:00 if awake [ASSUMPTION] | today's calendar, due reminders, what you left unfinished yesterday (from activity+tasks), one-line weather-ish? no — out of scope | spoken summary + card; vault `daily/` note optional |
| end-of-day recap | 21:30 or at shutdown [ASSUMPTION] | what happened today: activity rollup, tasks done, decisions made (from audit) | vault `daily/YYYY-MM-DD.md` — you can edit; Mary's write is a normal Zone 3 commit |
| weekly review | Sunday evening or Monday morning [ASSUMPTION] | done vs slipped, interruptions stats, memory candidates surfaced (MEM §3.3), one suggested change | vault + spoken offer |

PRO-020: all three are **routines** — markdown files in `Life/FACE/routines/` (Zone 3) that define content/structure in plain language. You can rewrite them; Mary executes them. A routine edit is not a code change.
PRO-021: recap/review generation uses the Summarizer with provenance; they cite audit ids for anything actionable ("event created, act_…"), so nothing in them is unverifiable.

### 3.4 Quiet hours

PRO-030: default quiet 22:00–07:00 [ASSUMPTION] except urgent. Configurable in `face.toml` (Zone 3 — convenience setting, not policy).

## 4. Interfaces

suggestions CRUD in `timeline.db`; bus events `suggestion.*`, `proactive.speak`; triggers consume senses/calendar/mail reads (T0); routines are vault files.

## 5. State and storage

`interruption_ledger`, `suggestion` tables; per-kind dismissal scores in `kv_meta`; rhythm artifacts in vault.

## 6. Failure modes

| Failure | Behavior |
|---|---|
| trigger storm (flapping calendar) | per-kind dedupe: same suggestion kind+ref within 4 h ⇒ suppressed silently [ASSUMPTION] |
| budget exhausted | everything inbox-only; no queue-jumping |
| clock skew/standby | rhythm artifacts fire on next wake, marked late |

## 7. Security and privacy

Suggestion content is often personal — Telegram gets only existence/count unless the item is public-rated (ARC-014). Stuck-detection reads your screen context — it is a derived use of S1, so S1 off ⇒ trigger inert (honest degradation).

## 8. Configuration

`face.toml`: quiet hours, budget numbers, stuck threshold, rhythm times. Policy: nothing (proactivity is behavior, not permission — but the *triggers'* data access is governed by senses/domain policy as usual).

## 9. Acceptance tests

| ID | Test | Checks |
|---|---|---|
| PRO-T01 | 4th interruption in an hour is suppressed with ledger entry | PRO-010 |
| PRO-T02 | fullscreen app frontmost ⇒ no voice interruption | §3.2 |
| PRO-T03 | dismiss same kind 3× ⇒ demoted, weekly review mentions it | PRO-011 |
| PRO-T04 | morning brief content matches fixtures: calendar+due+unfinished | §3.3 |
| PRO-T05 | EOD recap written to vault with audit refs | PRO-021 |
| PRO-T06 | urgent event overrides suppression; non-urgent does not | PRO-002 |
| PRO-T07 | no repeated identical suggestion within 4 h | §6 |
| PRO-T08 | routine file edit changes brief content without code change | PRO-020 |
| PRO-T09 | capability-gap suggestion appears after N repetitions, inbox-only | §3.1 |
| PRO-T10 | quiet hours honored | PRO-030 |

## 10. Assumptions, uncertainty, open items

Assumptions: all timings/thresholds above; urgent definition.
Uncertainty: [U-7] whether 3/h is right — measure, tune; stuck-detection false positives.
Open: whether morning brief should include weather/news (needs network + external content in the morning — currently out of scope deliberately).

## 11. Decisions needed from Adam

Non-blocking: are 22:00–07:00 and 3/h right for you? Tunable any time by telling Mary — it's Zone 3 config.
