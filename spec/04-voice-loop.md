# 04 — Voice Loop: Never Dead Air

Status: **Draft v0.1** · 2026-12-03 · Owner: Adam Gy. Nemes · Requirement prefix: `VOI`
SPEC trace: §5.5, §12 (latency budgets), Q8, Q15, U10, U11, U13
Depends on: [03](./03-brain.md) (roles), [00](./00-architecture-and-contracts.md) (bus events, component table), 02 (supervision).
Feeds: 09 (shell playback, mic UI), 05 (helper mic path for wake word).

---

## 1. Purpose and scope

The exact mechanics of how a spoken/typed turn flows without dead air: pregenerated acks, Talker⇄Doer async handoff, nudges, barge-in, cancel, callbacks. Plus STT/TTS pipelines and the wake word. Written against the decisions: mic lives in the shell (Q24), wake word "Hey Mary" on-device (Q15), auto-mute on call apps (Q15).

## 2. Responsibilities / non-responsibilities

**voice system MUST:** produce first sound ≤ ~300 ms of input end in the common case; never speak unconfirmed outcomes; make the current conversation state visible (status + mic indicator); honor cancel/barge-in deterministically.
**MUST NOT:** improvise filler content about task specifics; speak raw errors; hold the floor when the user talks; send mic audio anywhere off-device (STT is local faster-whisper — VOI-001: no network in the voice path, enforced by core sandbox anyway).

## 3. Design

### 3.1 The turn timeline (normative state machine)

```
idle ──user input──► ack ──► waiting ──► relaying ──► idle
  │                   │         │            │
  │                   │         ├──nudge─────┘ (loop while task runs)
  │                   │         └──long_task──► backgrounded ──callback──► idle
  └──barge-in/cancel can preempt any state except idle
```

States and who owns them: the **Talker** owns the timeline; the voice service is a player/transcriber on its orders. States map to bus events (00 §7.2) so the shell can render them.

| State | Entry | Exit | Sound |
|---|---|---|---|
| `ack` | input committed (text sent / speech end) | Doer handoff done or fast-path answer ready | pregenerated ack WAV, ≤ 300 ms |
| `waiting` | handoff created | `task.completed/failed` or nudge timer | silence or nudge fillers |
| `relaying` | result available | playback done | TTS of result |
| `backgrounded` | estimate > 30 s or user walked away | callback when done | "this will take a bit…" line |
| `failed` | error anywhere | after speaking plain `user_message` | plain failure line |

### 3.2 Ack library (the ≤ 300 ms trick)

VOI-010: acks/nudges are **pregenerated**: a fixed library of phrases, synthesized once by Kokoro into WAVs, stored in `FACE/voice/ack/` with `manifest.json`:

```json
{ "version": 1, "voice": "af_heart", "phrases": [
  {"id": "ack_check_1", "kind": "ack", "text": "hm, let me check that…", "mood": "neutral", "wav": "ack_check_1.wav", "ms": 900}
]}
```

VOI-011: kinds: `ack` (first response), `nudge` (waiting), `done_notify` (callbacks), `error_soft` (generic failure preambles), `cancel` (explicit cancellation acknowledgement). Target library size: ≥ 12 acks, ≥ 10 nudges, ≥ 6 each others **[ASSUMPTION — tune per U11]**. Selection: random without replacement within a kind; the last 4 played per kind are excluded (no tape-loop effect, U11).
VOI-012: nudges are **generic honest** ("still on it", "that's taking a moment") and may be personalized with the coarse `status_line` ("the calendar is being slow") only if a template slot exists — never model-generated mid-wait. First nudge at ~4 s, then every ~8 s, max 3 before `backgrounded` offer [ASSUMPTION].
VOI-013: the ack plays before any model call returns. If the fast path (pure chit-chat) answers before the ack finishes, the ack is cut off — interruption is always allowed (VOI-020).
VOI-014: when the voice set changes (persona voice edit, Zone 3), the library is regenerated in background; until ready, acks are synthesized on the fly (slower) and the state is visible in the health panel.

### 3.3 Interruption and cancellation

VOI-020: **barge-in**: mic input detected while TTS playing ⇒ duck/stop playback within 150 ms [ASSUMPTION], state back to listening. In PTT mode, pressing the key is the barge-in. Implementation: shell-side playback controller + `user.barge_in` event; core stops sending audio chunks.
VOI-021: **self-interrupt**: a `task.completed` arriving mid-nudge pre-empts the nudge; a new user message pre-empts everything.
VOI-022: **"actually, never mind"** (or cancel hotkey/button): `user.cancel` → core asks kernel to cancel the in-flight worker (SIGTERM; capabilities declare cancellation support; if not supported the worker finishes but its result is **logged and not spoken**, per SPEC §5.5) → task state `cancelled` → ack "okay, dropped it" (library line).
VOI-023: ordering guarantee: results of a cancelled/superseded task never play after a newer user turn starts — every playback carries `turn` id; the shell discards stale audio [FACE-LEGACY lesson: race conditions in audio queueing were a real bug source].

### 3.4 Callbacks (long tasks)

VOI-030: `task.notify_on_complete` ⇒ on completion the Talker gets a `proactive.speak` with `interrupt_cost = 1` (counts in the proactivity budget, 10) and speaks a callback line. If DND/fullscreen/meeting suppression is active, it becomes a suggestion-inbox card instead (no sound).
VOI-031: callback text is produced by the Talker from the Doer's `result_summary` — never verbatim raw output; personal content stays off Telegram (ARC-014).

### 3.5 STT path

- Mic capture: shell renderer (Q24 — as today [FACE-LEGACY: browser-recorded webm/opus over WS]). Chunks → core → voice service → faster-whisper (CPU int8, beam 2, vad filter [FACE-LEGACY config]).
- VOI-040: limits stay: 30 s max audio, 8 MiB max payload [FACE-LEGACY]; excess ⇒ error event, never silent truncation.
- VOI-041: transcripts are `trust=user` **only if** push-to-talk or wake-word-confirmed; ambient transcription (wake mode) is `trust=user` but tagged `input_mode=voice` so the audit shows how it arrived. **[ASSUMPTION]** Honest note: a bystander's voice is indistinguishable — accepted in Q15/U10.
- VOI-042: partial transcripts are not used for action — only final. (No half-heard "delete" executing.)

### 3.6 TTS path

- Kokoro-82M, sentence-split streaming with word timestamps (port of legacy `tts.py` nearly verbatim [FACE-LEGACY]). Word timings drive TalkingHead lip sync.
- VOI-050: per-sentence streaming: first sentence plays while later ones synthesize. Speech generation runs in `face-voice` process; playback in shell.
- VOI-051: spoken text is sanitized: no URLs spelled out fully unless asked, no traceback content ever (ARC-041), numbers/dates rendered speakably ("3 pm" not "15:00") — a small `speakable()` transform with its own tests [ASSUMPTION].

### 3.7 Wake word ("Hey Mary", Phase 5 per SPEC but architecture fixed now)

- VOI-060: detection runs on-device only. Default engine: openWakeWord or Apple Speech framework keyword spotting in the helper **[ASSUMPTION — pick at build time after a spike; U10]**. Because Q24 puts the mic in the shell, the audio path is: shell capture → ring buffer → detector (in voice service). The wake-word path therefore *is* in Zone 1 — recorded consequence of Q24 (16 §3.1). The alternative helper-based capture remains possible if U13 forces it.
- VOI-061: in wake mode, audio is dropped unless the detector fires; nothing is transcribed or stored pre-fire. A rolling 1.5 s pre-buffer is kept in memory only so the command itself isn't clipped [ASSUMPTION].
- VOI-062: auto-mute: when a `call_apps_mute` bundle id is frontmost (S0), wake detection pauses and mic shows `muted` (Q15). Manual mute hotkey overrides everything and is visible.
- VOI-063: false-accept handling: after wake, first 2 s of speech is treated as the command; if it's noise/non-speech, return to armed silently. Metrics (wakes/day, cancels after wake) logged for U10 tuning.

### 3.8 Moods and the face

VOI-070: each playback carries a `mood` (from TurnOutput or the ack manifest); waiting = `neutral/thinking` variant **[TalkingHead set is fixed — "thinking" maps to neutral with gaze behavior, ASSUMPTION]**; failure lines use `sad`-mapped-to-neutral per the positive-character contract [FACE-LEGACY: negative moods remapped].

## 4. Interfaces

| Interface | Shape |
|---|---|
| shell → core | `user.audio` chunks / `user.text` / `user.barge_in` / `user.cancel` (bus commands) |
| core → shell | `voice.tts.audio` chunks + word timings; `voice.ack`; `voice.mic` state |
| core ⇄ voice service | framed socketpair: `synthesize(text)→wav+timings`, `transcribe(pcm)→text`, `wake_detect(pcm)→bool` |
| Talker ⇄ Doer | handoff/task events (03, 01 §11.3) |
| ack library | `FACE/voice/ack/manifest.json` + wavs |

## 5. State and storage

- ack library: regenerable cache; manifest versioned in vault? No — generated artifact, not Zone 3 [ASSUMPTION].
- audio: **nothing stored** — transcripts only, in `timeline.db` turns. (SPEC: privacy by default; there is no voice recording archive. Non-goal unless you ask.)
- voice metrics: counters in timeline `kv_meta` for U10/U11 tuning.

## 6. Failure modes

| Failure | Behavior |
|---|---|
| Kokoro model missing/crash | text-only mode; Talker says so once; health panel shows degraded |
| whisper slow (> 5 s for 5 s audio) | "transcribing" state visible; timeout 15 s ⇒ soft error line |
| ack cache missing | synth on the fly (slower ack), regenerate in background |
| barge-in storm (noise) | playback is interrupted; if 3+ false barge-ins in 30 s, require PTT confirmation for 5 min [ASSUMPTION] |
| wake detector false-fire loop | same suppression logic; metrics recorded |

## 7. Security and privacy

- No network in voice path (VOI-001) — verified by core sandbox denying non-loopback anyway.
- Mic indicator: shell UI shows `voice.mic` state at all times (09); because Q24 places this in Zone 1, the accepted risk is ledgered in 16 §3.1.
- Wake mode pre-buffer is memory-only, never written.

## 8. Configuration

`face.toml`: voice id (`KOKORO_VOICE`), device, whisper model/beam/threads, ack library path, nudge timings, ptt hotkey. Policy `senses`: mic mode (`off|ptt|wake`), wake word, call-app list.

## 9. Acceptance tests

| ID | Test | Checks |
|---|---|---|
| VOI-T01 | typed input → first sound ≤ 300 ms p95 on Adam's Mac (measured, 20 runs) | SPEC §12 |
| VOI-T02 | task taking 10 s ⇒ exactly one nudge pattern, no invented content | VOI-012 |
| VOI-T03 | barge-in during playback stops audio ≤ 150 ms; stale chunks discarded | VOI-020/023 |
| VOI-T04 | cancel mid-task ⇒ worker killed or result unspoken; either way logged | VOI-022 |
| VOI-T05 | long task ⇒ backgrounded line + callback arrives once, respects DND suppression | VOI-030 |
| VOI-T06 | error path speaks `user_message`, never traceback text | ARC-041/VOI-051 |
| VOI-T07 | no repeated ack within 4 plays of same kind | VOI-011 |
| VOI-T08 | no audio files written to disk (except ack cache) | §5 |
| VOI-T09 | word timings present and monotonic for lip sync | VOI-050 |
| VOI-T10 **M** | wake word fires for Adam, auto-mutes when Zoom frontmost | VOI-060/062 (Phase 5) |

## 10. Assumptions, uncertainty, open items

Assumptions: library sizes, nudge timings, 150 ms barge-in target, speakable() transform, noise-suppression rules.
Uncertainty: [U-10] wake word false accepts, [U-11] filler tolerance, [U-13] mic/call-app contention.
Open: wake-word engine choice (spike in Phase 5); whether `thinking` should be a real custom TalkingHead mood (avatar asset work, later).

## 11. Decisions needed from Adam

None blocking. U11 note: if the filler library ever starts annoying you, that's a tuning complaint — tell Mary, it's a Zone 3 config change, not a code change.
