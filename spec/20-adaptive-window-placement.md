# 20 — Adaptive Window Placement: Mary's Windows Get Out of Your Way

Status: **Draft v0.1** · 2026-12-07 · Owner: Adam Gy. Nemes · Requirement prefix: `AWP`
SPEC trace: §6 (senses), §6.1, §9, §10 · Added after Gate 1 as a post-hoc feature spec; **not yet reviewed by Adam**

> Implementation reality (P1.3, 2026-12-10): the merged shell ships a **v1 geometry-first subset** — `shell/placement.py` as a shell-spawned child, polling the control API, free-rect solver over ALL visible windows except Stage-Manager-shelved ones (yabai `is-visible=false` + full-size frame is the shelf signal; Adam 2026-12-10, superseding focus-aware), overlap-triggered rearrange, edge-dock with 10%-opacity fade (`shell.panel` `set_opacity` is Mary's override channel), undock restore, stability-confirmed manual-placement detection, per-move decision log. NOT yet implemented from this spec: Brave-tab/focus/space **triggers** with debounce (AWP-001), content-aware mode (AWP-011), `layout.arrange` capability + layout_decision audit (AWP-050/060), tray pin/release indicators (AWP-041/042), staggered-motion polish (AWP-030). Those remain follow-up; this spec stays the target.
Depends on: [09](./09-shell-ui.md) (avatar window), [05](./05-senses.md) (S0, helper, denylist, SEN-013 lease pattern), [07](./07-capabilities.md) (manifest, undo), [01](./01-data-model.md) (policy, audit), [14](./14-migration-from-face.md) (HOVER control server hardening MIG-001).
Feeds: 09 (avatar movement), 15 (phase placement), 16 (Q51–Q54, U30–U31). HOVER repo (new control routes).

---

## 1. Purpose and scope

When your screen situation changes — you switch a Brave tab and switch app/window focus — Mary's own floating windows (the FACE avatar and the HOVER web panels) **re-arrange themselves into the best available free space**: smoothly, unhurried, moving and resizing as needed, "docking" to a screen edge when no free rectangle is large enough. A window you placed by hand is left alone for a cooling-off period. Every automatic move — and the reasoning behind it — is logged.

Origin: user feature request 2026-12-07, four decisions made same day (below). "No rush" in the request is a **motion-quality requirement** (calm, slow animation), not an implementation-priority statement.

**Decisions already made by Adam (2026-12-07):**

| # | Decision |
|---|---|
| D1 | Trigger = Brave tab switches **plus** app/window focus changes  **plus**  Space/display changes. |
| D2 | Two depths, user-switchable: geometry-only (default) and content-aware (opt-in). |
| D3 | Both window kinds dance: avatar and HOVER panels, as one coordinated layout. |
| D4 | Manual placement wins for a cooling-off period; plus hard requirement: **every change and the decision rationale is logged**. |

## 2. Responsibilities / non-responsibilities

**This system MUST:** detect trigger events live; compute free screen space from window geometry; choose target positions/sizes for Mary's windows; animate them there smoothly; respect manual placement; log inputs, candidates, choice and rationale; never move a window off-screen or below minimum size.
**MUST NOT:** move or resize any window that is not Mary's own (other apps are read-only input, never actuated); read screen content in geometry mode (not even OCR); reposition while you are dragging; fight you (no immediate correction of manual moves); run when the mode is off.

## 3. Design

### 3.1 Trigger pipeline

| Trigger | Source | Mechanism |
|---|---|---|
| Brave tab switch | Brave active-tab watcher | reuse TabRecorder's batched-AppleScript sampling approach (`Utils/TabRecorder` [FACE-LEGACY-adjacent]) as a **live feed**, not the JSONL recorder: poll active tab id+URL per Brave window at low frequency, emit on change. Incognito skipped, same as the recorder. |
| App/window focus change | helper (Zone 0) | yabai signals (`application_activated`, `window_focused`) if yabai is present; fallback: helper NSWorkspace/AX focus observation. [ASSUMPTION: yabai present on Adam's machine — it already powers TabRecorder; fallback exists for machines without it] |
| Space/display change | helper (Zone 0) | yabai signals (`space_changed`, `display_changed`) / AX fallback — **is a trigger** (D1 as amended by Adam 2026-12-07); re-placement runs on the newly active space/display |

AWP-001: triggers feed a **debounce**: rapid sequences (cmd-tabbing through five apps, or a space switch storm) collapse into one placement pass after a quiet interval [ASSUMPTION: 1.5 s quiet, max one pass per 5 s — "no rush" applies to reaction too]. Space/display-change passes only act on windows visible on the now-active space; windows correctly placed on other spaces are left untouched [ASSUMPTION].
AWP-002: the watcher only runs while auto-arrange mode is on; off = zero polling, zero events.
AWP-003: denylist (SEN-002) applies to the trigger itself: if the newly focused app/tab is denylisted, **no placement pass happens at all** and nothing about it is logged beyond a gap — same rule as senses.

### 3.2 Inputs to a placement pass

Geometry mode (default):

| Input | Source | Privacy class |
|---|---|---|
| All window frames on the focused display+space (x,y,w,h, app, minimized/hidden state) | helper read channel (`layout.snapshot`, new method) | S0-class: geometry + owning app. Window titles are **not** needed and MUST NOT be collected for this |
| Which of those windows are Mary's (avatar, panels) + their ids | helper knows own pid tree; HOVER ids via control API | internal |
| Display frames, menu bar / dock insets | helper | free |
| Active window identity (app only, for "don't cover the thing you're using" weighting) | helper `context.now` (already S0) | S0 |

AWP-010: **geometry mode never reads content** — no OCR, no screenshots, no titles. This is what makes it cheap enough to be always-on.
AWP-011: content-aware mode (opt-in switch, D2) adds one S1 OCR or S2 vision capture of the focused window per pass, under the purpose-lease mechanism (SEN-013, purpose `"layout"`), same rules as everywhere: denylist first, bitmap never persists, vision through the gateway, default local. Adding the purpose to policy is a widening (T3).
AWP-012: mode switching is a user action (tray menu + command). The active mode shows in the senses indicator — geometry vs content-aware are distinguishable states.

### 3.3 The placement solver

Deterministic first, content-aware as a scorer upgrade — no LLM in the loop for geometry mode [ASSUMPTION: keeps it fast, testable, and free; an LLM "ideal position" judgement is exactly the kind of vagueness this system avoids — sentence restored after accidental truncation in edit, confirm wording is still yours]:

1. compute free space: the display's usable frame minus all non-Mary window frames → maximal empty rectangles (largest-first)
2. weight rectangles: prefer ones that don't intersect the active window at all; prefer right/bottom edges [ASSUMPTION — habit from the legacy HUD resting place; configurable]
3. fit windows in priority order: panels need most area (keep aspect where possible, minimum size floor); the avatar is small and flexible — its default is its usual corner unless occupied
4. if no free rectangle fits a panel even at minimum size: **edge-dock** it — collapse to a slim strip at the nearest screen edge (title bar visible, content hidden), restoring when space reappears
5. content-aware mode only changes step 2: OCR/vision-derived regions of interest (video playing, dense text block) add avoidance weight

AWP-020: the solver is pure function: snapshot in → target layout out. Unit-testable with fixtures, no macOS needed.
AWP-021: hard invariants, enforced in the solver and re-checked at actuation: never off-screen; never below minimum sizes (panel 240×180 [HOVER-LEGACY], avatar floor per 09); never overlapping the active window's center region [ASSUMPTION: center 50% — covering edges of a maximized window is sometimes unavoidable]; never move while user is dragging (drag detection below).
AWP-022: if the computed layout equals the current one within tolerance, the pass ends silently — no animation, no log spam (the no-change case is one debug-level entry, not an audit row).

### 3.4 Actuation — the dance

| Target | Mechanism | Prerequisite |
|---|---|---|
| HOVER panels | **new control routes** on the hardened server: `POST /move {id,x,y,w,h,animate_ms}` and `POST /dock {id,edge}` / `POST /undock {id}` — additions to the HOVER repo itself, same rule as MIG-001: changes land as HOVER's own commits | MIG-001 token auth must exist first — driving panels without auth is exactly the hole we closed |
| FACE avatar | internal shell mechanism (main-process `setBounds`), not a capability | — |

AWP-030: motion quality is the feature: ease-in-out animation [ASSUMPTION: 700–1100 ms depending on distance], windows in one pass move **together** but slightly staggered (small delays, reads as calm rather than robotic). Resize animates with the move. No animation may start while a previous one is mid-flight for the same window — queue, don't interrupt [ASSUMPTION].
AWP-031: Electron supports animated bounds changes on macOS (`setBounds` with `animate`) [FACE-LEGACY-adjacent; verify in implementation — if per-step manual interpolation is needed for webview panels, that's a HOVER-repo implementation detail].
AWP-032: edge-docked panels strip to height ~28px title strip [ASSUMPTION]; undock restores last floating bounds.

### 3.5 Manual override (D4)

AWP-040: user drag/resize detection: a window whose bounds changed **not** through the actuation path counts as manually placed. Detection paths: HOVER windows know their own resize/move IPC; the avatar likewise in its main process; cross-check at pass time (target vs actual divergence).
AWP-041: a manually placed window is **pinned**: excluded from placement passes for the cooling-off period [ASSUMPTION: 30 minutes, config `layout.pin_minutes`], or until that window is closed/reopened, or until you explicitly release it (tray menu item "rejoin auto-arrange" per window).
AWP-042: pinned state is visible — tray menu per-window indicator. Never silent.

### 3.6 Logging — the hard requirement (D4)

AWP-050: every placement pass that changes anything writes a structured audit-adjacent record (`layout_decision` — new audit sibling / timeline event):

| Field | Content |
|---|---|
| trigger | what fired (tab switch / focus change — app or tab identity at S0 level only) |
| inputs_hash | hash of the geometry snapshot (reproducibility without storing content) |
| mode | geometry / content-aware |
| candidates | the scored rectangles considered (compact) |
| per-window | id, from-bounds, to-bounds (or docked edge), or `pinned` / `unchanged` with reason |
| rationale | solver-generated plain-language line per moved window ("moved left panel to largest free region right of active window") — generated from solver internals, **never LLM-authored** |
| timing | pass duration, animation duration |

AWP-051: manual placements are logged too (window id, new bounds, "pinned until") — the log must explain the whole dance floor, human moves included.
AWP-052: these records ride the standard retention rules (14d detailed / 90d, Q28) and are visible in `face explain` / audit views like everything else. In content-aware mode the record notes that a capture happened (lease id) — never the content.

### 3.7 Permissions and tier

AWP-060: the actuator capability `layout.arrange` is **T1, reversible** (undo = restore prior bounds; windows are Mary's own — nothing external is touched). The mode toggle `layout.auto` is a user action in the shell/tray, not a capability. First enablement per policy: standing order inside an opt-in session envelope, same pattern as DJ (17) — you turn it on, it works until you turn it off, every pass still logged.
AWP-061: content-aware mode ON is itself a consent-relevant change: enabling it the first time requires explicit approval (T3-level widening, since it adds a screenshot lease purpose).

## 4. Interfaces

- helper read: `layout.snapshot` (new), existing `context.now`
- HOVER control server: `POST /move|dock|undock` (new, token-authed)
- shell: avatar bounds actuation internal; mode toggle + pin-release in tray
- events: `layout.pass` (debug), `layout_decision` records into audit/timeline; `sense.indicator` reflects mode
- policy keys [E-candidates for 16]: `layout.auto` (bool, default false), `layout.mode` (`geometry`|`content`), `layout.pin_minutes`, `senses.s2_purposes` may include `"layout"`

## 5. State and storage

None beyond existing stores: pins live in shell/hover runtime state (survive restart via existing state.json patterns); decisions live in the audit/timeline DBs. No new databases.

## 6. Failure modes

| Failure | User sees | Logged |
|---|---|---|
| yabai absent | focus triggers fall back to helper AX; tab triggers unaffected | fallback notice once per boot |
| Brave watcher errors | tab triggers silently absent, focus triggers still work | error rate-limited |
| HOVER control unreachable | panels don't move; avatar still does; no crash | error row per pass, rate-limited |
| animation interrupted by user drag | animation cancels, window counts as manually placed (pinned) | pin record |
| solver finds nothing | windows stay put; edge-dock only if already-obstructing | rationale "no better position" |

AWP-070: worst case is always "windows stay where they are" — degradation is static, never erratic movement.

## 7. Security and privacy

Geometry mode's only new data is window rectangles — less than the S0 timeline already holds. Content mode reuses every existing protection unchanged (denylist-first, lease, no persistence, gateway routing). Actuation touches only Mary's own windows — no accessibility control over other apps is needed or wanted [ASSUMPTION: verify — if edge cases need AX on own windows only, scope the grant accordingly]. The new HOVER routes extend an attack surface that **must** be token-authed first (MIG-001 is a hard dependency).

## 8. Configuration

`[layout]` in face.toml [E-candidate]: `auto`, `mode`, `pin_minutes`, `edge_dock_min_width`, `animation_ms_max`, `prefer_edges`. All have defaults; none required.

## 9. Acceptance tests

| ID | Test |
|---|---|
| AWP-T01 | solver unit tests: fixture snapshots (cluttered, empty, single-maximized, multi-display) → invariant-preserving layouts (AWP-021 verified per case) |
| AWP-T02 | no-change pass produces no animation and no audit row |
| AWP-T03 | debounce: burst of 5 focus events → exactly one pass |
| AWP-T04 | pin: manual move → next 3 passes leave the window alone; release → rejoins |
| AWP-T05 | edge case zero-free-space → edge-dock; space reappears → undock restores prior bounds |
| AWP-T06 | denylisted focus target → no pass, no content, gap-only log |
| AWP-T07 | decision record schema-validates; rationale present for every moved window; nothing content-shaped in geometry-mode records |
| AWP-T08 | HOVER `/move` without token → rejected (MIG-001 regression) |
| AWP-T09 | animation smoothness manual check: no teleporting visible in normal operation |
| AWP-T10 | content-aware mode cannot be enabled silently (approval recorded) |

## 10. Assumptions, uncertainty, open items

| # | What | Handling |
|---|---|---|
| U30 | Whether yabai signals cover everything needed, or AX observation is required (and what that costs in permissions) | implementation spike; fallback already designed |
| U31 | Whether animated bounds + webview panels composite smoothly at 60fps — webviews can repaint expensively mid-animation | HOVER-side spike; fallback: crossfade-style snap after short fade-out |
| — | cooling-off 30 min, debounce 1.5/5 s, edge preference right/bottom, center-50% rule — all judgement defaults | tune after real use; logged decisions make the tuning evidence-based |

## 11. Decisions needed from Adam

| # | Question | Default | 
|---|---|---|
| ~~Q51~~ | **DECIDED 2026-12-07: before the other Phase-2 features** — it is pure UI, needs no cloud model, and is wanted early | — | — |
| ~~Q52~~ | **DECIDED 2026-12-10: yabai-when-present + plain-macOS fallback** | — |
| ~~Q53~~ | **DECIDED 2026-12-10: geometry v1 first; content mode specced, built only if geometry proves insufficient** | — |
| ~~Q54~~ | **DECIDED 2026-12-10: auto-undock when free space reappears** | — |
