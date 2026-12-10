# 14 — Migration from the Legacy Face/HOVER Code

Status: **Draft v0.1** · 2026-12-03 · Owner: Adam Gy. Nemes · Requirement prefix: `MIG`
SPEC trace: §14, background.md (prior art)
Depends on: legacy repos read directly. Nothing here changes the legacy code — it stays read-only reference.

---

## 1. Purpose and scope

The file-by-file port map from `AI/Assistant/Face` and `AI/Assistant/Hover` into the new architecture, the lessons that must survive the port, and what gets deliberately dropped. Rule: **port behavior, redesign nothing visual** (SHL-001) — but every piece lands behind the kernel contract.

## 2. Port map: legacy server (`Face/server/`)

| File | Contents | Destination | How |
|---|---|---|---|
| `main.py` (212 ln) | FastAPI app, shared STATE, WS broadcast, warmup, static serving | `core/` | **rewrite onto bus**: shared-conversation broadcast concept keeps (ARC-027); STATE_LOCK turn handling becomes Talker/Doer pipeline; warmup + `HF_HUB_OFFLINE` trick ports verbatim (ARC-015); NoCacheStatic ports verbatim; `/pages` mounting moves to core static with CSP added |
| `llm.py` (230 ln) | system prompt, REPLY_SCHEMA, parse/normalize, ollama+openrouter calls, fallback | `core/roles` + `kernel/gateway` | **split**: parse/validate/alias logic ports to core output validation (BRN-060/061, plus `extract_json_object`); provider call mechanics port into kernel gateway (KER-070); the JSON-in-every-reply contract replaced by TurnOutput+tools (DAT/BRN-032); bookmarks_digest injection → retrieval instead (03/06) |
| `hud.py` (189 ln) | HUD command validation/canonicalization | `capabilities/builtin/shell/hud/` | port near-verbatim as the capability's input validation — it is battle-tested alias/bounds logic |
| `browser.py` (250 ln) | HOVER command validation, youtube scrape, page publishing, execution | `capabilities/builtin/shell.panel/` — **implemented P1.3 under the shell.panel name** (naming deviation: panels are shell-native after the merge, not a hover plugin) | canonicalizer ported near-verbatim (open/navigate/close/focus/set_mode/list + q/html/url inputs); execution is core→shell actuation over the bus, not a worker host call; token auth (16-T4) closed in the merged control server; `pages.publish` split still open |
| `tts.py` (166 ln) | Kokoro synth, sentence split, word timings, device resolution/fallback | `voice/tts` | port near-verbatim — including the mps/cpu lessons and `_force_cpu` recovery |
| `stt.py` (63 ln) | faster-whisper, av decode, limits | `voice/stt` | port verbatim; becomes voice-service method |
| `resources.py` (357 ln) | macOS process resource sampler | `capabilities/builtin/system/resources/` | port as T0 capability (dashboard data) |
| `config.py` (20 ln) | env config | — | **dropped**: becomes `face.toml` + policy + Keychain (ARC-045/046) |
| `bookmarks_digest.txt` | taste profile | vault memory | converted into memory facts with provenance `vault_note` during migration (one-shot script) |

## 3. Port map: legacy shell (`Face/desktop/`, `Face/web/`)

| File | Destination | How |
|---|---|---|
| `desktop/main.js` (486 ln) | `shell/main.js` | port with changes: supervision moves OUT (launchd+kernel own processes now — shell stops spawning uvicorn/ollama, or keeps it as dev-mode fallback [ASSUMPTION]); add bus-token + KUI bridge; keep every window-mechanics behavior |
| `desktop/hudControl.js` + test | `shell/` | port verbatim incl. its test — it is the renderer-side validation |
| `desktop/shellPreload.js` | `shell/` | extend with `getBusToken`, approval bridge methods |
| `desktop/state.js` | `shell/` | verbatim |
| `desktop/offline.html`, tray assets, colorpicker | `shell/` | verbatim |
| `web/index.html`, `web/app.js` (723 ln) | `shell/renderer/` | port: avatar, gaze (both modes), lighting, HUD chrome, cognition panel — rewired from legacy WS message shapes to event topics (00 §7); resource dashboard now via `system.resources` capability instead of `/api/resources` |
| `web/gallery.*` | `shell/renderer/` | verbatim |

## 4. Port map: HOVER — SUPERSEDED 2026-12-10 (merge, not coexistence)

The original decision here was "HOVER stays a separate app (it's useful independently)". Adam reversed it on 2026-12-10: **HOVER is merged into the Mary shell** — one Electron process, one tray icon, no duplicated window mechanics. Panels are Mary's interface to the user, so they live inside her shell, driven by the `shell.panel` capability through the kernel gate (spec/09 §3.7). The standalone `AI/Assistant/Hover` folder is archived (deprecation note in its AGENTS.md), not deleted.

What the merge carried over, satisfying the old rows:

| Change | How it landed |
|---|---|
| control API authentication (16-T4) | bearer token in userData 0600 already existed in late HOVER; the merged shell's control server keeps it — closed |
| window mechanics lessons (L8 etc.) | deduped into `shell/windowKit.js`, shared by HUD avatar and panels |
| panel state | one-time import of the standalone HOVER `state.json` on first merged launch |

MIG-001: closed — there is no longer a separate HOVER project to change; the merge commit is this project's own.

## 5. Lessons that must survive (from legacy AGENTS.md files)

| # | Lesson | Lands in |
|---|---|---|
| L1 | one window/one renderer/one avatar; never a second TalkingHead | 09 SHL-001 |
| L2 | `visibleOnFullScreen` ordering + `app.dock.show()` + assertSpaceFlags re-assertion | shell port checklist |
| L3 | `el.onkeydown` boolean trap — use braces | shell code review note |
| L4 | `ELECTRON_RUN_AS_NODE` guard | shell run scripts |
| L5 | `HF_HUB_OFFLINE=1` once cached; warmup in background | voice service |
| L6 | mps slower than cpu for Kokoro despite microbenchmarks | voice config default |
| L7 | static `Cache-Control: no-cache` or UI fixes don't land | core static |
| L8 | `<webview>` not WebContentsView; frameless resize via cursor polling; ghost escape hatches; spaces stickiness | HOVER (unchanged) + any future panel work |
| L9 | small local models hallucinate deep urls — prefer authored html / search | hover.browser prompt guidance |
| L10 | hide/quit deferred until speech completes | shell command execution |
| L11 | never kill processes you didn't spawn | shell supervision remnants |

## 6. Deliberately dropped

| What | Why |
|---|---|
| `hud`/`browser` JSON fields embedded in every LLM reply | replaced by capability calls (SPEC §14) |
| `.env` secret config | Keychain (ARC-045/046) |
| module-level shared STATE dict | bus + timeline.db |
| brain toggle `local|cloud` as user-facing either/or | router decides by sensitivity; manual override remains as config |
| `pages/` legacy sample files | regenerated on demand |
| TheAgent (`AI/Assistant/TheAgent`) | educational ReAct loop; ideas (memory, thinking) already absorbed; no code ported |
| AISecretary gmail pipeline | mined for mail capability design (Q30); oauth/token.pickle patterns NOT copied (secrets go to Keychain) |

## 7. Migration steps when implementation starts

1. read-only copy reference: legacy stays untouched at `AI/Assistant/Face` (it's not a git repo — no history to preserve; this spec + the files themselves are the record)
2. port order follows 15 (roadmap): voice/shell first (Phase 0 needs them), capabilities as their phase arrives
3. bookmarks digest → memory conversion one-shot script, result reviewed by you before activation (it's the first real memory content)
4. HOVER token hardening as a prerequisite of `hover.browser` activation

## 8. Acceptance tests

| ID | Test |
|---|---|
| MIG-T01 | ported `hudControl.test.js` passes unmodified in new shell |
| MIG-T02 | legacy hud.py validation cases pass against new capability input validation |
| MIG-T03 | TTS output byte-compatible given same text/voice/device for fixture sentences |
| MIG-T04 | gaze/hud behaviors parity-checklist (L1–L11) signed off manually |
| MIG-T05 | HOVER rejects unauthenticated control call after hardening |

## 9. Decisions needed from Adam

None blocking.
