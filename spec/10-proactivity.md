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

### 3.4 Anticipatory preparation (the JARVIS principle)

Reference scene: Iron Man 1 — JARVIS already has air traffic and weather ready before Tony finishes the sentence, because he watches what Tony is doing and prepares what will be useful. He doesn't ask, doesn't announce — the information is simply *there* when needed, in the tersest useful form.

PRO-040: **preparation is free, surfacing costs.** Anticipatory work (reading the calendar, pre-fetching context, pre-computing a summary, staging a hover panel's content) MUST NOT count against the interruption budget and MUST NOT produce visible output by itself. Only the act of *surfacing* — voice, card, panel — is a costed interruption per §3.2.
PRO-041: triggers SHOULD have a silent preparation phase: when a trigger's preconditions are forming (meeting in 30 min, test session starting, repeated activity pattern), Mary prepares the likely-needed artifacts (relevant events, notes search results, weather/traffic if in scope) and caches them with provenance. If Adam then asks, the answer is instant; if he never asks, nothing was surfaced and nothing was lost.
PRO-042: **less is sometimes more.** Surfacing uses the minimal sufficient form: one line before a paragraph, a number before a chart, silence before a line. The default answer to "should I say more?" is no — additional detail is one gesture away (ask, expand the card), never pushed. Verbosity is a failure mode, not a feature [ASSUMPTION — this is a personality default, tunable in Zone 3 config like everything else].
PRO-043: anticipatory preparation MUST be inspectable after the fact: what was prepared, why (which trigger/observation), and whether it was used — visible in the weekly review. Preparation that is consistently never used gets demoted like dismissed suggestion kinds (PRO-011) — watching without learning is noise.

Reference scene, second half: same sequence — JARVIS notices the visual field's information content is suboptimal and zooms in on the circular target, then on the kid, unprompted. The display adapts itself toward maximum information value.

PRO-044: **saliency-driven reframing is costless.** When what is currently shown or attended to has low information density relative to Adam's active task, Mary MAY autonomously reframe — zoom, highlight, focus, reorder, collapse noise — because reframing is display-only, fully reversible, and destroys nothing. Like preparation, it MUST NOT count against the interruption budget. It is not a suggestion; it is the interface doing its job.
PRO-045: **user attention outranks saliency.** If Adam is actively engaging with something (cursor, typing, sustained focus), Mary MUST NOT reframe away from it — autonomous adjustment yields to observed attention, always. Reframes around what he is *not* attending to are free; reframes against what he *is* attending to are interruptions and are forbidden.
PRO-046: the same principle applies inward, to perception: when watching the screen/world (S1/S2 layers, 05), attention should concentrate on salient regions (what changed, what's anomalous, what's task-relevant) rather than uniform sampling — zoom the analysis, not just the display [ASSUMPTION — perceptual attention is Phase 2+; the principle is fixed here so nobody builds uniform-everything by default].

### 3.5 Quiet hours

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
| PRO-T11 | preparation produces zero interruptions and zero visible output; cached artifact served instantly on subsequent user request | PRO-040, PRO-041 |
| PRO-T12 | unused-preparation stats appear in weekly review and feed demotion | PRO-043 |
| PRO-T13 | autonomous reframe produces no ledger entry; reframe against active user focus never occurs | PRO-044, PRO-045 |

## 10. Assumptions, uncertainty, open items

Assumptions: all timings/thresholds above; urgent definition.
Uncertainty: [U-7] whether 3/h is right — measure, tune; stuck-detection false positives.
Open: whether morning brief should include weather/news (needs network + external content in the morning — currently out of scope deliberately).

## 11. Decisions needed from Adam

Non-blocking: are 22:00–07:00 and 3/h right for you? Tunable any time by telling Mary — it's Zone 3 config.
