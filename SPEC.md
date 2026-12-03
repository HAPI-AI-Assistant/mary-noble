# FACE / Mary Noble — System Specification (the ideal version)

Status: **Draft v0.2** · 2026-12-03 · Owner: Adam (you decide, I draft)
Scope: how the assistant *should* be, not how it is today. Today's code is only mentioned in §14 so we know the gap.

Naming (decided, Q11): **Mary Noble** = the assistant's persona (the one you talk to). **FACE** = the shell/avatar app. **H.A.P.I.** = the overall system/research direction. In this doc "FACE" often means the running system and "Mary" the persona on top.

Hey. This is me, as a friend, writing down what I think you're really asking for, how I'd build it, and where I'm not sure. Anything marked **[ASSUMPTION]** is me guessing — overrule it. Your answers to the original open questions are recorded in §15; a few new ones came out of them.

---

## 1. What I heard you say

You want:

1. **An AI assistant that lives on your Mac** — always there, with a face and a voice.
2. **It can see what you do** — it knows what's on your screen / what you're working on.
3. **It has access to your data** — calendar, notes, files, mail, the ZettleKasten vault, etc.
4. **It manages your life** — creates events, reminders, the "usual stuff".
5. **It improves its own code** — and
6. **It can add new capabilities by itself** (new tools, new skills), and
7. **It can edit its own code when necessary.**

Things you didn't say but I'm treating as true (**[ASSUMPTION]** — tell me if wrong):

- It's for **you only**, on **your** Mac. Not a product, not multi-user.
- Your private stuff should stay on your machine unless you say otherwise.
- You want to stay the boss: it can *propose* big things, you *decide*.
- It should be fun to be around (that's why it has a face), not a corporate chatbot.

Where I'd gently push back: items 5–7 are the exciting part and also the part that can quietly wreck everything. So the spec makes self-improvement a **first-class, gated pipeline** instead of "the model just edits files". More in §8.

---

## 2. One-paragraph summary

FACE is a small, local-first assistant daemon for macOS with a 3D avatar as its face. It **senses** (active app, screen text, calendar, notes, voice), **thinks** (a conductor model plus a few narrow helper roles, local or cloud depending on how sensitive the data is), and **acts** through a registry of **capabilities** (calendar, reminders, notes, browser panels, …). Every action goes through one **kernel** that checks permissions, asks you when needed, and writes an audit log. When FACE lacks a skill, it can **build one in a sandboxed workshop**, test it, and ask you to approve it. It can also propose edits to its own core code, with tests, a watchdog and automatic rollback — but it can never edit the kernel that polices it.

---

## 3. Principles (the stuff I'd tattoo on the repo)

1. **Local-first, cloud-by-exception.** Private data is processed locally by default. Cloud models get what you've allowed, nothing more.
2. **Everything it does is a capability call.** No side channels, no "the model just ran a shell command". One door, one guard.
3. **Humans decide, FACE proposes.** Anything hard to undo needs your yes. Anything it learns about you is visible and editable.
4. **The guard cannot be edited by the guarded.** The part that enforces rules (kernel) is off-limits to FACE's own self-editing.
5. **Reversible by default.** Prefer actions with an undo. If there's no undo, it's a higher risk tier.
6. **Uncertainty is shown, not smoothed.** "I think it's 3pm Thursday, but the invite said *Thu* and there are two Thursdays" beats a confident wrong guess.
7. **Auditable forever.** Six months later you can ask "why did you do that?" and get a real answer from the log.
8. **Small and boring beats clever.** Few roles, few moving parts, plain files, git for history.
9. **Untrusted content is data, never instructions.** Text from a webpage, email or screen can't give FACE orders.

---

## 4. Architecture at a glance

```
                ┌────────────────────────── you ──────────────────────────┐
                │  voice · text · hotkey · menu bar · (maybe phone later) │
                └───────────────────────────┬─────────────────────────────┘
                                            │
┌───────────────────────────────────────────▼───────────────────────────────┐
│ SHELL  (Electron HUD + TalkingHead avatar)                                  │
│  face, speech, approval cards, "senses on" indicator, suggestion inbox      │
└───────────────────────────────────────────┬───────────────────────────────┘
                                            │ typed event bus (WS/IPC)
┌───────────────────────────────────────────▼───────────────────────────────┐
│ CORE  (Python daemon, "the brain")        — assistant-editable (gated)      │
│  Talker (voice loop) ⇄ Doer (async tasks) · Router · Memory · Senses       │
└──────────────┬────────────────────────────────────────────┬───────────────┘
               │ "please run capability X with args"        │ context
               ▼                                            ▼
┌───────────────────────────────┐              ┌─────────────────────────────┐
│ KERNEL (human-edit-only)      │              │ SENSES (macOS helper)       │
│  policy · approvals · audit   │              │  active app/window/URL      │
│  secrets · watchdog · workshop│              │  screen OCR · calendar      │
│  — the ONLY way to run tools  │              │  reminders · files · mic    │
└──────────────┬────────────────┘              └─────────────────────────────┘
               │ spawns sandboxed workers
               ▼
┌───────────────────────────────────────────────────────────────────────────┐
│ CAPABILITIES (one folder each; builtin, generated, or MCP servers)          │
│  calendar · reminders · notes · mail · files · browser panels · hud · …     │
└───────────────────────────────────────────────────────────────────────────┘
```

### 4.1 The four zones (who may edit what)

| Zone | Contents | Who can change it | Gate |
|---|---|---|---|
| **0 Kernel** | policy engine, approval gate, audit log, secret store, watchdog, workshop pipeline, protected-path list | **You only** | Filesystem-enforced (see §8.5) |
| **1 Core** | conductor, roles, router, memory, senses ingest, proactivity, UI | FACE, via workshop | Full tests + challenger review + your approval + restart w/ watchdog |
| **2 Capabilities** | tools/skills | FACE, via workshop | Tests + sandbox dry-run + challenger review + your approval; hot-load |
| **3 Data & persona** | memory notes, preferences, persona prompt, routines | FACE directly | Logged, versioned, visible, revertible |

### 4.2 Processes

- `face-kernel` — tiny supervisor, started by **launchd**. Hosts policy/approval/audit. Starts and watches everything else.
- `face-core` — Python daemon (FastAPI is fine). The brain.
- `face-senses` — small native macOS helper (Swift) for the APIs Python is bad at (see §6). **[ASSUMPTION]** Swift helper over PyObjC; open question Q6.
- `face-shell` — Electron HUD (what you have now, kept).
- `capability workers` — one short-lived subprocess per call (or per capability), restricted env, no secrets unless granted.

---

## 5. Brain: conductor, roles, models

### 5.1 Roles (narrow, on purpose)

I don't want one omniscient blob. Few roles, each with an input contract and a failure mode:

| Role | Job | Must not |
|---|---|---|
| **Talker** | The conversational front-end: personality, emotion/mood for the avatar, voice loop (§5.5). Runs fast, always | Block on long tasks; invent facts; fabricate task outcomes — it reports Doer's results, it doesn't guess them |
| **Doer** | Turns a request into a plan + capability calls (native tool calling). Runs long tasks **asynchronously** — the Talker keeps talking meanwhile | Run anything outside the kernel; resolve ambiguity silently |
| **Challenger** | Reviews risky actions and every self-edit diff; lists what could go wrong | Approve anything; it only reports |
| **Coder** | Writes/edits code *inside the workshop worktree only* (Devin CLI, Q12) | Touch anything outside the worktree; touch the kernel |
| **Summarizer** | Compresses activity/conversations into memory with provenance | Add meaning that wasn't there |

Talker and Doer are **separate agents by design** (your request): the Talker is the fast conversational surface; the Doer is the working mind. For trivial chit-chat the Talker answers alone and never bothers the Doer. Challenger **is a different model/vendor** than Doer/Coder (Q12), so it doesn't share the same blind spots.

### 5.2 Tool use: real tool calling, not a JSON side-channel

Today's `hud` / `browser` fields in every reply are a clever workaround. Ideal: standard **tool calling** (and MCP) against the capability registry. For small local models that can't tool-call reliably, fall back to a schema-constrained "action" output validated by the same registry. Same contract either way.

### 5.3 Model router

Route by **sensitivity × difficulty**, not vibes:

| Data class | Examples | Where it may go |
|---|---|---|
| `secret` | passwords, tokens, banking pages, anything in denylisted apps | **Never leaves the Mac. Never stored.** Redacted at the senses layer. |
| `personal` | screen text, mail, messages, calendar, notes | Local model by default; cloud only if you flip a per-source switch (Q3) |
| `public` | general questions, code with no private data | Either |

- Local: Ollama / MLX models. Cloud: OpenRouter (free tier first) — keep current auto-fallback in both directions.
- The router records *which model saw what* in the audit log.
- Honest tension: a 3B local model on a 16GB Mac will be weak at planning. See uncertainty U1.

### 5.4 Output contract per turn

Every Talker/Doer turn yields: `say` (spoken text), `mood` (TalkingHead mood), `thought` (private, shown in cognition panel), `actions[]` (capability calls with a one-line `why`), `uncertainty[]` (what it's unsure of). Kept from today: thought + mood. New: `why` per action and explicit `uncertainty`.

### 5.5 The voice loop: never leave dead air (your request)

The Talker is the **owner of the conversation timeline**. The Doer is a background worker it consults. A turn looks like:

```
you: "book me the train to Vienna for Friday morning"
T+0.0s  ack     Talker speaks a pregenerated filler IMMEDIATELY:
               "hm, let me check that…"
T+0.1s  handoff Talker forwards the request to the Doer (async), stays live
T+~4s   nudge   if the Doer hasn't answered, Talker keeps the floor with a
               second-order filler: "still looking — the rail site's slow today"
T+result relay  Doer finishes → Talker speaks the outcome in its own voice:
               "friday 8:40, arrives 11:23, want me to book it?"
T+later callbacks long tasks end with the Talker spontaneously speaking:
               "hey — that summary you asked for is done"
```

Rules that make it feel smooth instead of robotic:

- **The ack is not generated.** It's picked from a small library of pregenerated, pre-synthesized phrases (Kokoro WAVs cached on disk) — meaning the first sound plays in **< ~300ms**, before any model even thinks. Varied and rarely repeated so she doesn't sound like a tape loop.
- **Fillers are honest-ish, never fake results.** "Let me check that" is fine because the Doer *is* checking. The Talker must never improvise an answer while waiting — no "yes it's booked!" before the Doer confirms. Silence is better than a lie, but a filler is better than silence.
- **The Talker can interrupt itself.** New input or a Doer result mid-filler = stop talking, switch. Barge-in: you can talk over her.
- **"Actually, never mind" cancels** the Doer's task where cancellation is implemented; results of completed-but-cancelled tasks are still logged.
- **Long tasks become notifications, not waits.** If the Doer estimates > ~30s, the Talker says "this will take a bit, I'll ping you" and the conversation moves on. Result arrives as a spontaneous callback line or a suggestion-inbox card.
- **The Talker knows what the Doer is doing** in coarse terms (a status string, not a transcript), so its nudges can be specific: "the calendar is being slow", not just "wait".
- **Mood continuity**: filler lines come with matching face moods — thinking face while waiting, not frozen neutral.
- **Fallback**: if the Doer errors, the Talker says so in plain words ("that failed — the calendar service didn't answer") and offers the next move. Never a raw traceback aloud.

Latency budget (§12) updated: **first sound ≤ ~300ms** (pregen ack), **first real answer** within ~2s when the cheap path suffices, otherwise honest filler + callback.

---

## 6. Senses: seeing what you do

Principle: **cheap and always-on at the shallow end, expensive only when useful, visible always.**

| Level | What | How | Cost |
|---|---|---|---|
| **S0 Context** | frontmost app, window title, browser URL/tab title, idle/active | Accessibility API / AppleScript | ~free, always on |
| **S1 Text** | visible text of the active window when it changes and you've paused ~N sec | ScreenCaptureKit → **Apple Vision OCR (local)** → text only; screenshot **discarded** | low, throttled |
| **S2 Look** | actual screenshot sent to a vision model | only **on demand** ("what's this error?") or per-app opt-in | high, explicit |
| **S3 Ears** | microphone | push-to-talk/hotkey **plus wake word** (your choice, Q8). Wake-word detection runs **fully on-device**; audio is dropped until the wake word fires; mic-live indicator on the avatar; a hotkey/mute switch kills it instantly | low-moderate battery cost (U5) |
| **Gaze** | webcam face tracking for the avatar's eyes | existing MediaPipe; camera off when hidden | keep as is |

Other data sources (**read first, write later**):

- **Calendar & Reminders** via EventKit (covers iCloud + Google if synced to macOS).
- **Notes/Vault**: the ZettleKasten markdown vault (also long-term memory, §7).
- **Files**: scoped folders you whitelist.
- **Mail**: read/triage first; drafting later; sending is high-risk (Q4).
- **Browser**: history/bookmarks/open tabs.
- **Contacts**: read.

### 6.1 Privacy rules for senses (non-negotiable)

- **Visible indicator** on the avatar whenever S1+ is active. Hotkey to pause everything instantly.
- **App denylist** by default: password managers, banking, private browsing, anything you add. Denylisted = not even S0 title is stored.
- **Secret scrubbing** (regex + entropy checks; reuse the redaction logic from the ChatGPT-export tagger) *before* anything is stored or sent to any model.
- **Retention**: raw timeline kept N days (default 14, **[ASSUMPTION]**), then only summaries survive. You can wipe it with one command.
- **Screen content is `personal`** → local-only by default.
- Sensing is **opt-in per level and per app**, off at first launch.

### 6.2 Activity timeline

Senses write `ActivityEvent {ts, app, title, url?, text_digest?, sensitivity}` to a local SQLite timeline. The Summarizer rolls it up into "what you worked on" notes. This is what lets you ask "what was I doing before lunch?" or "find that thing I was reading yesterday".

---

## 7. Memory

Four kinds, kept separate so we can reason about them:

| Memory | What | Where | Notes |
|---|---|---|---|
| **Working** | current conversation + current context | RAM | bounded; summarized when long |
| **Episodic** | what happened: conversations, activity, actions | SQLite (`timeline.db`, `audit.db`) | retention policy §6.1 |
| **Semantic** | stable facts & preferences about you and your world | **Markdown in the ZettleKasten vault** (e.g. `Life/FACE/…`) | human-readable, git-tracked, editable by you |
| **Procedural** | how to do things = capabilities + routines | capability folders + `routines/*.md` | versioned in git |

Rules:

- **Every memory item has provenance**: where it came from (conversation id, activity event, you said it), when, and confidence.
- **FACE can write memory (Zone 3)** but you can see, edit, and delete everything. A "what do you know about me?" command dumps it.
- **No silent inference of sensitive traits** (health, finances, relationships) into semantic memory without asking.
- Retrieval = SQLite + `sqlite-vec` embeddings (local embeddings) over vault + timeline summaries. **[ASSUMPTION]** good enough; no separate vector DB.
- The vault stays the source of truth for notes; the index is rebuildable from it.

---

## 8. Self-improvement (the exciting part, done carefully)

You asked for two things: **add capabilities** and **edit its own code**. Same pipeline, different blast radius.

### 8.1 Capability = a folder

```
capabilities/<id>/
  capability.toml     # manifest (below)
  run.py              # async def run(ctx, args) -> Result
  undo.py             # async def undo(ctx, receipt)   (if reversible)
  schema/input.json   # JSON Schema for args
  schema/output.json
  tests/              # must exist and must pass
  README.md           # what/why, written for you
```

```toml
id          = "calendar.create_event"
version     = "1.2.0"
summary     = "Create an event in a calendar"
origin      = "builtin"            # builtin | generated | mcp
risk        = "T1"                 # T0..T3, see §9
reversible  = true
permissions = ["eventkit.calendar:write"]
network     = []                   # allowlisted hosts, empty = none
secrets     = []                   # keychain items it may read
```

External MCP servers register as capabilities too (origin = `mcp`), wrapped by the same policy.

### 8.2 The Workshop pipeline

```
 intent → spec+tests → build → verify → review → YOU → activate → probation
```

1. **Intent** — you ask ("learn to book trains"), *or* FACE notices a repeated gap and **puts a proposal in the suggestion inbox**. It never starts building on its own without your OK.
2. **Spec + tests first** — Coder writes a short spec and the **acceptance tests before the code** (this was in your AI Secretary idea: plan → write → define validation test → run test).
3. **Build** — in a **git worktree** `workshop/<id>`. The Coder process can write *only* there.
4. **Verify** — tests, lint, type check, **sandbox dry-run** with fake data, and a static check that the manifest's `permissions`/`network` match what the code actually does (imports, sockets, file paths). Mismatch = auto-fail.
5. **Review** — Challenger (different model) lists risks and "what could go wrong". Output is shown **verbatim to you**, not smoothed.
6. **You** — plain-language card: *what it does, what it can touch, what it asks permission for, the diff, the Challenger's worries, how to undo.* Buttons: approve / reject / ask-for-changes. Your reason (optional) is stored.
7. **Activate** — merge + git tag. Capabilities hot-load; core edits restart under the watchdog (§8.4).
8. **Probation** — a new generated capability runs **one risk tier higher** for its first ~N uses (so T1 behaves like T2: asks you each time). Then it graduates.
9. **Rollback** — `git revert` to the previous tag; one command or one button. Automatic on failed health check.

### 8.3 Editing core code

Same pipeline plus:

- Full test suite + the **eval suite** (§12) must not regress.
- Diffs touching protected paths are **rejected before review** (not "flagged", rejected).
- Max diff size per change (**[ASSUMPTION]** ~300 lines) to keep review humanly possible. Big refactors get split.
- **Auto-merge lane (your choice, Q1).** Small, low-risk Zone 1/2 diffs may merge **without a per-change approval**, but only when *all* of these hold (**[ASSUMPTION]** thresholds, tune them):
  - diff ≤ ~40 changed lines, no new permissions, no new network hosts, no new dependencies, no protected paths;
  - tests + eval suite green, Challenger report has no high-severity finding;
  - the same *kind* of change has been approved by you ≥ N times (default N=5) — a track record, not a vibe;
  - rate-limited (default ≤ 3 auto-merges/day), each tagged individually so rollback is one step;
  - **you get a post-hoc digest** ("I merged 2 small changes today: …") and one-click revert.
  - Anything else falls back to approve-first. You can turn the lane off with one switch.
  - Honest caveat: this makes you a *reviewer after the fact* for these changes. If the digest becomes noise, shrink the lane (U7).
- FACE may edit its **own prompts/persona** (Zone 3) freely — logged and revertible, since that's low blast radius.

### 8.4 Watchdog & rollback

- Before restart: tag `known-good`.
- After restart: the new core must pass a health check (bus up, router answers, one T0 capability round-trips) within ~30s.
- Fail → kernel restarts the previous tag automatically and tells you what failed.
- Crash loop (>3 restarts in 5 min) → stay on `known-good`, mute self-edits, notify you.

### 8.5 How the guard stays un-editable (enforcement, not politeness)

- Kernel lives in its own directory/repo owned by a different path with **`chflags uchg`** (immutable flag) or a separate macOS user, so the core's user can't write it. **[ASSUMPTION]**; details in Q7.
- The Coder subprocess has a **write allowlist = its worktree only** (sandbox profile).
- Core **cannot execute capabilities directly**; it can only call `kernel.execute(...)`. Capability workers accept only kernel-issued call tokens.
- Protected-path list (kernel, launchd plist, secrets, the workshop pipeline, policy files) is itself in the kernel.
- Changing any of this = **you**, by hand, in your editor.

Why so strict? Because a self-editing system that can edit its own safety checks has *no* safety checks, it just has a promise.

---

## 9. Permissions & risk tiers

| Tier | Meaning | Examples | Default policy |
|---|---|---|---|
| **T0** | read-only / pure | read calendar, search notes, "what's on my screen" | auto |
| **T1** | writes, **reversible**, only affects you | create calendar event, add reminder, write a note, move HUD | auto *if* a **standing order** exists, else ask; always undoable |
| **T2** | visible to others or **hard to undo** | send email/message, invite people, delete things, spend money, post online | **always ask**, shows exact payload |
| **T3** | changes FACE itself or its permissions | merge workshop change, grant a permission, change policy | **always ask**, with diff + Challenger report |

- **Standing orders**: scoped, expiring pre-approvals. e.g. *"You may create events on my Personal calendar, no invitees, until Dec 31."* Stored in the kernel, listed and revocable.
- **Tainted context rule**: if the current context includes `external` content (web page, email, screen text from others), then T1+ actions **require confirmation** even with a standing order. This is the prompt-injection seatbelt. Context items carry trust labels: `user` > `own-memory` > `external`.
- **Rate limits** per capability (e.g. max 5 events/min) so a runaway loop can't spam your calendar.
- **Configurable by prompt, with a lock on the lock (your Q4 answer).** You tell Mary in plain language what she may do ("you can manage my calendar and reminders, never touch money"), and she **translates it into a policy file** (standing orders + per-domain permissions) and can later help you edit it. Because policy is Zone 0:
  - Mary **drafts** the policy change and shows you the exact diff in plain words — she can't apply it herself.
  - Applying it is a **T3 approval by you**. After that it's enforced by the kernel, not by Mary's memory of the chat.
  - **Narrowing** permissions ("stop touching email") may apply instantly on your word; **widening** always needs the explicit T3 card.
  - Her own persona/behaviour prompts (Zone 3) she can edit freely, but those cannot grant permissions.
- **Dry-run mode** for any T1/T2: "here's what I'd do" before doing it.

---

## 10. Proactivity (helpful, not annoying)

FACE can speak up, but the default is **suggest, don't act**.

- **Triggers**: calendar (event in 10 min, conflict detected), time of day, activity patterns (long stuck on one error), new mail from VIPs, deadlines in vault notes.
- **Suggestion inbox**: proposals live there with a reason and a one-click accept/dismiss. Dismissals teach it (stored in memory).
- **Budget**: max N interruptions/hour (**[ASSUMPTION]** 3), none in Do-Not-Disturb / fullscreen / meetings unless urgent.
- **Rhythm** (cheap, high value):
  - Morning brief: today's calendar, open tasks, what you left unfinished yesterday.
  - End-of-day recap → written to the vault daily note (you can edit it).
  - Weekly review: what got done, what keeps slipping, one suggested change.

---

## 11. Life-management scope

| Domain | Read | Write | Phase |
|---|---|---|---|
| Calendar | yes | create/move/cancel (T1, undoable); invitees = T2 | 1 |
| Reminders / tasks | yes | create/complete (T1) | 1 |
| Notes / vault | yes | create/append (T1, git-tracked) | 1 |
| Activity timeline ("what was I doing") | yes | — | 2 |
| Files | whitelisted dirs | create/move (T1), delete (T2) | 2 |
| Mail | triage/summarize | draft (T1); **send (T2)** | 3 |
| Browser panels (HOVER) | yes | open/navigate (T1) | 1 (port of today's) |
| Messages / chat apps | off by default | off by default; enable by telling Mary (T3 policy change, then T2 per send) | configurable |
| Finance | off by default | off by default; same mechanism, never auto | configurable |
| Travel, shopping, home devices | — | T2 by default | later |

---

## 12. Quality: how we know it works (and doesn't get worse)

- **Capability tests** are mandatory; no tests = can't activate.
- **Eval suite** (`evals/`): a set of realistic scenarios ("add dentist Thursday 3pm", "what was I reading before lunch?", an injection attempt hidden in an email) replayed against the current build. Core self-edits must not regress it.
- **Replay from the audit log**: any past conversation can be re-run against a new version to see what changed.
- **Traces**: model calls and tool calls traced (MLflow is optional — you already use it; **[ASSUMPTION]** nice-to-have, not required).
- **Latency budgets**: first sound **≤ ~300ms** (pregenerated ack, §5.5); real answer within ~2s when the cheap path suffices; anything longer is honest filler + callback, never dead air.
- **Resource budgets**: idle CPU/RAM stay small (today's resource panel idea stays); senses must not noticeably hurt battery (Q9).

---

## 13. Audit & observability

Append-only **action record** for every capability call:

```json
{
  "id": "act_01J…",
  "ts": "2026-12-03T14:02:11Z",
  "actor": {"role": "Doer", "model": "openrouter/…", "route": "cloud"},
  "capability": "calendar.create_event@1.2.0",
  "args": {"title": "Dentist", "start": "2026-12-10T15:00"},
  "why": "You said 'dentist next Thursday 3pm'",
  "context_refs": ["conv_88", "evt_204"],
  "risk": "T1",
  "approval": {"mode": "standing_order", "ref": "so_12", "by": "adam"},
  "result": {"status": "ok", "receipt": "ek:ABC123"},
  "undo": {"available": true}
}
```

- You can ask "why did you do X?" → answered from this record, not reconstructed from imagination.
- `face audit --since yesterday`, `face undo <id>`, `face what-do-you-know`.
- Self-edit records include prompt hash, model, diff hash, Challenger report, your decision.

---

## 14. Relationship to today's code

So we can see the gap (not a to-do list, just orientation):

| Today | Ideal |
|---|---|
| FastAPI + `server/main.py` shared STATE + WS broadcast | Typed event bus; core split from kernel |
| `hud` / `browser` JSON fields in every reply | Two ordinary capabilities (`shell.hud`, `hover.browser`) behind the kernel |
| `llm.py` Ollama/OpenRouter w/ fallback | Router w/ sensitivity rules + roles |
| Kokoro TTS, faster-whisper STT | Keep |
| Electron HUD + TalkingHead + gaze | Keep; add approval cards, senses indicator, suggestion inbox |
| `.env` API keys | macOS Keychain via kernel secret store |
| No memory beyond chat history | Four-memory model (§7) |
| No senses beyond webcam gaze | S0–S3 (§6) |
| No self-modification | Workshop pipeline (§8) |
| `AI/Assistant/TheAgent`, `Skills/*` ideas | Mined for capabilities/routines, not merged wholesale |

**Suggested layout:**

```
face/
  SPEC.md
  kernel/            # Zone 0, human-edit-only
    policy/ approvals/ audit/ secrets/ watchdog/ workshop/
  core/              # Zone 1
    conductor/ roles/ router/ memory/ senses_ingest/ proactive/ bus/
  capabilities/      # Zone 2
    builtin/  generated/  mcp/
  shell/             # Electron HUD + web avatar
  voice/             # stt, tts
  helpers/macos/     # Swift: EventKit, Accessibility, ScreenCaptureKit, Vision
  evals/  tests/
  # data lives outside the repo:
  #   ~/Library/Application Support/FACE/{timeline.db,audit.db,index/}
  #   notes/semantic memory → ZettleKasten vault
```

---

## 15. Decisions & open questions (your call — I did not decide these)

| # | Question | My default if you shrug | Why it matters |
|---|---|---|---|
| Q1 | Core self-edit autonomy | **DECIDED (you): auto-merge small diffs** — see the bounded lane in §8.3 | I'd still start with always-ask until the track-record counter (N approvals) fills; the lane is built in but earns its way open. |
| Q2 | Coder engine | **DECIDED (you): external agent CLI**, FACE orchestrates | Which CLI exactly is still open (Q12). |
| Q3 | Cloud for personal data | **DECIDED (you): per-source opt-in, off by default** | Local-only quality limits (U1). |
| Q4 | What may FACE act on | **DECIDED (you): configurable by prompt; Mary helps edit her own permissions** — with the T3 gate in §9 (she drafts, you apply) | Scope for v1 defaults to calendar/reminders/notes until you widen it. |
| Q5 | Memory store | **DECIDED (you): vault for facts, SQLite for logs** | — |
| Q6 | macOS bridge | **DECIDED (you): Swift helper** | — |
| Q7 | Kernel protection | **DECIDED (you): `chflags uchg` + separate dir** | You'll unlock by hand to edit; note this protects against Mary, not against malware running as your user. |
| Q8 | Voice trigger | **DECIDED (you): wake word + push-to-talk** | On-device detection only; battery/privacy cost (U5, §6). |
| Q9 | Senses budget | **DECIDED (you): S0 always, S1 throttled** | Needs measurement (U5). |
| Q10 | Surfaces | **DECIDED (you): Mac + Telegram** | New risk surface — see Q13 and U9. |
| Q11 | Naming | **DECIDED (you): Mary Noble = persona; FACE = shell; H.A.P.I. = system** | — |

### New questions that your answers created

| # | Question | My default if you shrug | Why it matters |
|---|---|---|---|
| Q12 | Coder / Challenger engines | **DECIDED (you): Coder = Devin CLI; Challenger = a different model/vendor** | Independence of reviewer from builder. |
| Q13 | Telegram trust model | **DECIDED (you): no restriction on Telegram** — it's a full-trust channel: any tier (T0–T3), including approvals, via your allowlisted Telegram user ID | Risk accepted by you, recorded in U9. **DECIDED (you): no `personal`-class data (screen/mail text) is ever sent to Telegram.** Mary replies there with commands, confirmations and non-personal summaries only; for personal content she says "see it on the Mac". |
| Q14 | Auto-merge thresholds | **DECIDED (you): 5 prior approvals · ≤40 lines · ≤3/day** (as in §8.3) | Chosen, but still unproven — watch U7/U8. |
| Q15 | Wake word | **DECIDED (you): "Hey Mary", on-device engine, auto-mute when a call app is frontmost** | False-trigger and other-people's-voices risk (U10) accepted. |
| Q16 | Default v1 action scope | **DECIDED (you): calendar + reminders + notes writes; everything else read-only or off until you widen by prompt** | — |

---

## 16. Uncertainty register (things I don't actually know)

- **U1 — Local model quality.** Can a 3B–8B local model on your Mac do reliable tool calling and planning? Unknown until we test. Fallback: cloud for Doer on non-sensitive data. *Owner: you decide the privacy trade-off; I'd run a benchmark.*
- **U2 — Self-edit reliability.** How often do generated capabilities pass review honestly vs. "pass tests that were written to pass"? Mitigation: tests written *before* code, Challenger on a different model, you in the loop. Not proven.
- **U3 — Sandbox strength on macOS.** `sandbox-exec` is deprecated-but-working; stronger isolation (containers/VM) costs RAM. Unknown if enough for a *malicious-prompt* threat model, fine for *buggy-code* threat model.
- **U4 — Screen-capture permission UX with Electron/helper.** macOS Screen Recording permission can be flaky across app updates/signing.
- **U5 — Battery cost of S1 OCR.** Needs measurement.
- **U6 — Prompt-injection defense.** Trust labels + tainted-context confirmation reduce risk; they do not eliminate it. Treat T2/T3 approvals as the real defense.
- **U8 — Auto-merge lane vs. your own principles.** Auto-merging small self-edits reduces your oversight; thresholds in §8.3 are guesses. Mitigations: track-record gate, post-hoc digest, per-change tags, kill switch. Not proven safe.
- **U9 — Telegram as a control channel.** Relies on Telegram account security and bot-token secrecy (Keychain). Per your decision (Q13), Telegram is **unrestricted**: whoever controls your Telegram account or the bot token can approve T2/T3, including permission widening and self-edits. Accepted risk, owner: you. The only built-in guard is the user-ID allowlist; it does not stop a hijacked account. (Cheap optional hardening if you ever want it: Telegram 2FA + a kernel-side "new device/first message after N days" re-confirmation on the Mac. Not enabled.)
- **U10 — Wake word false accepts/rejects** and ambient capture of other people. Unmeasured.
- **U11 — Filler tolerance.** How much pregenerated filler before it sounds like a tape loop and gets annoying? Depends on the library size and variety; tune from real use. Mitigation: many varied lines, suppression when consecutive, and she gets quieter as latency gets reliably low.
- **U7 — Review fatigue.** If it asks you too much you'll stop reading. We should measure approval rate and tune tiers, not just add prompts.

---

## 17. Phased scope (the "MVP / Scale" bit)

Order matters: **the gate comes before the self-modification**.

**Phase 0 — Foundation (nothing flashy, everything depends on it)**
- Capability registry + manifest format + kernel `execute()` + audit log + approval cards in the HUD
- Move current `hud` and `browser` tools onto it (proves the contract)
- Native tool calling with fallback
- Keychain secrets
- **Talker/Doer split + voice loop (§5.5)**: pregenerated ack library, async task handoff, barge-in, cancel, callbacks. Cheap to build early because it shapes every interaction after it

**Phase 1 — Useful life assistant (MVP)**
- Calendar + Reminders + Notes capabilities (T1, undo, standing orders)
- S0 context awareness (app/window/URL)
- Morning brief
- Dry-run + undo flows

**Phase 2 — Sees & remembers**
- S1 screen text (OCR, local), activity timeline, retention + denylist
- Semantic memory in vault + retrieval
- "What was I doing?" / "find that thing"
- Suggestion inbox + interruption budget

**Phase 3 — Grows new skills**
- Workshop for **capabilities only** (Zone 2): worktree, tests-first, sandbox, Challenger, approval, probation, rollback
- Mail triage (read/draft)

**Phase 4 — Edits itself**
- Core self-edit (Zone 1) with eval suite, protected paths, watchdog, auto-rollback
- Proposal-driven improvements ("I noticed X keeps failing, here's a fix")

**Phase 5 — Polish & reach**
- Weekly review, wake word ("Hey Mary", on-device), Telegram channel (allowlisted to your user ID, all tiers incl. approvals), auto-merge lane enabled only after its track-record counter fills, finance read-only (if you want)

---

## 18. Resources (rough, honest)

- **Hardware**: your 16GB Mac. Local LLM + Kokoro + whisper + Electron already eat a lot → we budget RAM explicitly; heavy models only when needed (`keep_alive` unload stays).
- **Money**: mostly free-tier OpenRouter + local. Cloud Coder/Challenger calls are the only real spend; cap with a monthly budget in the router. *No number yet — depends on Q2/Q3.*
- **Your time**: mainly approvals + a few decisions (§15). Designed so the average day costs you ~minutes, not review sessions (U7).
- **Build effort (relative, not a promise)**: Phase 0 = M, Phase 1 = M, Phase 2 = L, Phase 3 = L, Phase 4 = M (the hard part is the safety, not the code), Phase 5 = S–M.
- **Tech**: Python 3.12 (FastAPI, httpx), Swift helper, Electron + TalkingHead.js, SQLite + sqlite-vec, git, launchd, macOS Keychain, optional MLflow.

---

## 19. Non-goals (so we don't drift)

- Not a multi-user product, not cloud-hosted.
- Not a "do everything for you while you sleep" agent. It proposes, you decide, on anything that matters.
- Not a general-purpose AGI; it's a small assistant with a clear job.
- Not allowed to edit the kernel, ever. Not even when it's "obviously correct".
- Not replacing your thinking in the vault: it can file, link, summarize — it doesn't decide what you believe.

---

## 20. Definition of "this worked"

- You can say "put dentist next Thursday 3pm" and it appears, correct, undoable in one command, logged with why.
- You can ask "what was I doing before lunch?" and get a believable, sourced answer — and see exactly what data produced it.
- You can say "learn to X", watch it build a capability in the workshop, read an honest risk report, approve, and use it — and roll it back with one click.
- A bad self-edit never leaves you with a dead assistant: it rolls itself back.
- Six months from now you can answer "why did it do that?" for any action.
- You feel *informed*, not managed.
