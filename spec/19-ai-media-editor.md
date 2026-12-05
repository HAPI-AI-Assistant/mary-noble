# 19 — AI Media Editor: Interest-Aware Scene Analysis and Non-Destructive Cutting

Status: **Draft v0.1, unreviewed** · 2026-12-05 · Owner: Adam Gy. Nemes · Requirement prefix: `AME`
SPEC trace: §3 principles, §5.3 sensitivity/trust, §8.1 capabilities, §9 permissions, §13 audit · Added after Gate 1 as a post-hoc feature spec; **not yet reviewed by Adam**
Depends on: [01](./01-data-model.md) (sensitivity/trust, provenance, audit), [02](./02-kernel.md) (policy, model gateway, secrets), [03](./03-brain.md) (interview/challenger roles), [05](./05-senses.md) (privacy scrubbing patterns), [06](./06-memory.md) (editable memory), [07](./07-capabilities.md) (worker contract), [15](./15-roadmap-and-wbs.md) (phase placement).
Feeds: 07 (media capability catalogue), 15 (optional experimental work package), 16 (Q45–Q50, U25–U29).

Requested behavior (Adam, 2026-12-05, verbatim):
> *„AI szerkesztő: kivágja a sorikból és filmekből a téged nem érdeklő (profile alapján meghatározva, szerkeszthető) jelenetekt.”*
>
> *„szempontok: karakterek, jelenet adatok: tempo plan szinek sebesség stb, történetszálak (események) hangulat: thrireles, vidám stb stb stb, egyrészt a rendszer felméri az ízlésedet az általad provildoható (pl gpt, trakt history stb ) adatok alapján, vagy csak beszélgetve, kérdezget ez testiek az tetszik ill arról is hogy a szempontokrol mit gondolsz, legyen meg mind, a rendszer külön kezelje a user által definált illetve máshonnan származtatot (pl értékelés) metrikákat, készítsünk elemezést értelem szerűen az adatok alpján a szempontok viszonyában”*

Interpreted, not silently corrected: `plan` is treated as film-language **shot scale/framing** (`terv`: close-up, medium shot, wide shot); `thrireles` is treated as **thrilleres/feszült**. Both interpretations are marked uncertain until Adam confirms.

---

## 1. Purpose and scope

A local-first media-analysis and editing assistant that watches/ingests a legally available local video file, builds a scene-level representation, compares it with an editable taste profile, and proposes which scenes to **keep, compress, summarize, mark for review, or skip**. It does not decide that a scene is objectively uninteresting; it makes a traceable recommendation against criteria Adam owns.

**In scope:** local media indexing; scene segmentation; visual/audio/dialogue/story features; taste-profile import and interview; provenance-separated metrics; edit decision lists; review UI concepts; optional non-destructive rendering; audit and feedback learning.

**Out of scope for v1:** DRM circumvention; ripping streaming services; downloading copyrighted content; uploading media content to cloud models; sharing or publishing cut versions; overwriting originals; fully automatic invisible cutting; maximizing engagement/watch time; psychoanalyzing Adam from viewing habits as if the result were truth.

**Plain-language summary:** Mary may prepare a “why this scene may or may not matter to you” map and a proposed cut. Adam remains the editor-in-chief. The original file is never touched.

## 2. Responsibilities / non-responsibilities

| Part | MUST | MUST NOT |
|---|---|---|
| Media analyzer | extract scene/shot/audio/dialogue features with timestamps and uncertainty | hallucinate plot facts; treat mood as objective truth; send frames/audio/text outside approved routes |
| Taste profiler | keep user-declared rules, behavioral evidence, imported evidence, external ratings, and model inferences separate | merge them into one opaque preference score; silently overwrite Adam’s explicit taste with inferred taste |
| Edit proposer | produce multi-objective recommendations with evidence, uncertainty, continuity risk, and expected time saved | output a single unexplained “interest score”; remove plot-critical scenes without explicit warning; optimize for addiction/engagement |
| Review surface | show segment-by-segment reasons and allow accept/reject/edit before export | hide skipped scenes, uncertainty, or conflicts between declared and inferred preferences |
| Renderer/playlist exporter | write a new file or playlist only; verify the input hash before and after | modify/overwrite the source media; delete anything without the normal file-delete policy |
| Adam | define criteria, confirm/correct taste evidence, approve or reject proposed edits | — |

## 3. Design

### 3.1 End-to-end pipeline

AME-001: the pipeline is explicit and inspectable:

```
legal local input
  → media scan/probe
  → scene segmentation
  → scene feature extraction
  → taste-profile load/interview/import
  → criterion-by-criterion comparison
  → edit proposal with continuity guard
  → Adam review/edit
  → non-destructive export
  → feedback capture
```

AME-002: every artifact carries `schema_version`, `media_id`, `source_hash`, `analyzer_version`, `taste_profile_version`, timestamps, and provenance. If any of these are missing, the artifact is invalid.

AME-003: **dry-run first.** `media.propose_edit` must be able to produce the complete edit proposal without writing a rendered file or playlist. Rendering/exporting is a separate capability call.

AME-004: originals are read-only inputs. The worker may compute hashes, frames, audio features, and metadata caches, but must never write into the source media directory unless that directory is explicitly whitelisted for output.

AME-005: generated output names must include content hash or edit id to avoid collisions. Existing output files are never overwritten silently.

AME-006: analysis is chunked/streaming. Neither frames nor audio nor embeddings for a whole film may be held in memory at once. On the 16 GB Mac target, the default worker memory ceiling is **3 GB resident** **[ASSUMPTION — tune after spike]**; exceeding budget triggers lower sampling resolution/frame rate or honest failure, never silent swapping.

AME-007: long-running analysis is cancellable and resumable. Partial artifacts are valid only when marked `complete=false` with exact completed ranges.

### 3.2 Scene unit and segmentation

AME-010: the primary unit is a **scene segment** with exact time bounds. Shots may exist inside scenes, but review happens at scene level by default. If scene boundaries are uncertain, the system falls back to fixed-size windows and labels them `segmentation=fallback`.

AME-011: segmentation evidence is layered:

| Evidence | What it can support | Limit |
|---|---|---|
| shot-boundary detection | visual cuts, shot length, editing tempo | detects shots, not necessarily narrative scenes |
| subtitles/dialogue turns | conversational scene boundaries, topic shifts | missing/offset subtitles degrade it |
| audio/music transitions | mood and pace shifts | music continuity can cross scene boundaries |
| visual embeddings / color shifts | location and lighting changes | embeddings do not understand plot by themselves |
| episode metadata/chapters | coarse scene structure | often absent or too coarse |

AME-012: segmentation confidence is stored per boundary. Low-confidence boundaries must be visible in review, not smoothed away.

### 3.3 Criterion taxonomy — what gets measured or inferred

AME-020: the editor uses a multi-dimensional criterion tree. No criterion is assumed important until Adam or evidence says so. The initial tree is:

| Criterion group | Example criteria | Typical evidence |
|---|---|---|
| Characters | presence/absence, screen time, dialogue share, relationship tension, character-driven scenes | subtitle speaker tags, face/person clustering, dialogue attribution, user labels |
| Scene form | tempo, shot length, shot scale/framing, camera motion, visual density, colors, brightness, editing speed | local frame/video analysis |
| Motion and intensity | motion speed, action density, stillness, chaos/calm | frame differencing/optical flow-like measures, audio energy |
| Storylines and events | event type, plot advancement, causal importance, setup/payoff, exposition, conflict, resolution | subtitles/transcript, synopsis metadata, local language model, user corrections |
| Mood | thriller-like tension, cheerful, melancholic, cozy, awe, dread, funny, romantic, awkward, contemplative | audio/visual/text classifiers; always probabilistic |
| Theme and substance | sci-fi idea, philosophical question, worldbuilding, mystery, social commentary, technical realism | transcript/dialogue concepts, metadata, user tags |
| Dialogue/language | density, wit, exposition load, silence, speech rate, quote quality | subtitles/transcript/audio |
| Audio/music | music energy, sound-effect intensity, dynamic range, silence ratio | local audio analysis |
| Experience cost | fatigue, jump-scare likelihood, violence/disturbing content, sexual content, humiliation/cringe, attention demand | content metadata, transcript, classifiers, user warnings |
| Context fit | available time, current energy, focused vs background viewing, rewatch context | explicit current context only; never inferred silently |
| External/social signal | Trakt/IMDb/TMDb-style ratings, popularity, episodeRank | external metadata; external trust, never personal truth |

AME-021: criteria are user-extensible. Adam can add, rename, disable, or re-weight criteria in the taste profile. Disabled criteria may still be measured for diagnostics but must not influence proposals.

AME-022: the system distinguishes:

1. **Observation** — measured from the media (shot length, loudness, color histogram, subtitle presence).
2. **Interpretation** — inferred from observations (mood, humor, narrative function).
3. **Taste statement** — Adam’s declared preference or a hypothesis about it.
4. **Decision** — keep/skip/compress/review after applying the profile.

These categories must not be collapsed in storage or UI.

AME-023: interpretations carry `confidence`, `uncertainty[]`, and `evidence_refs[]`. A confident-sounding label without evidence is invalid output.

### 3.4 Scene feature record

Conceptual shape (exact JSON Schema to be added to 01 if the feature is accepted):

```json
{
  "schema_version": "media-scene/v1",
  "media_id": "media_<hash>",
  "scene_id": "sc_00042",
  "start_s": 812.4,
  "end_s": 901.7,
  "segmentation": {"method": "shot+dialogue", "confidence": 0.72},
  "observations": {
    "shot_count": 19,
    "avg_shot_len_s": 4.1,
    "dominant_colors": ["#182438", "#9c4f2e"],
    "luminance_mean": 0.31,
    "motion_score": 0.64,
    "speech_rate_wpm": 132,
    "silence_ratio": 0.18,
    "music_energy": 0.57
  },
  "entities": {
    "character_clusters": ["char_cluster_03", "char_cluster_07"],
    "user_labeled_characters": ["Example Character"],
    "locations": [],
    "topics": []
  },
  "interpretations": {
    "mood": [{"label": "tense", "confidence": 0.66}, {"label": "melancholic", "confidence": 0.28}],
    "events": [],
    "storylines": [],
    "narrative_function": "unknown",
    "continuity_importance": {"score": 0.0, "confidence": 0.1}
  },
  "uncertainty": [{"what": "no reliable character names without user labels", "kind": "identity"}],
  "analyzer": {"version": "0.1.0", "local_only": true}
}
```

AME-024: character handling starts with anonymous local clusters. Names come only from subtitle speaker tags, metadata, or explicit user labels. The system must not claim it recognized a person merely because a face embedding looked similar.

AME-025: mood is multi-label, not single-label. A scene may be both tense and funny. Contradictory labels are allowed and shown.

AME-026: storyline/event extraction is a hypothesis layer. It must cite dialogue spans, subtitles, metadata, or scene observations. “This scene advances the plot” requires either evidence or a low-confidence warning.

### 3.5 Taste-profile sources and provenance separation

AME-030: taste evidence is stored in separate namespaces:

| Namespace | Meaning | Authority |
|---|---|---|
| `taste.declared.*` | explicit rules and statements written/confirmed by Adam | highest; editable only by Adam |
| `taste.conversation.*` | answers from interviews/questionnaires | high once confirmed; still editable |
| `taste.behavior.*` | observed skips, rewatches, completion, pauses, ratings entered by Adam | evidence, not commands |
| `taste.imported_profile.*` | imported GPT-export/profile/Twin statements | hypothesis-bearing evidence; sensitive |
| `taste.external_rating.*` | Trakt/IMDb/TMDb/community ratings | context only; never personal preference |
| `taste.inferred.*` | model-generated hypotheses from the above | lowest authority; must expire or be confirmed |
| `taste.context.*` | current session constraints: time, energy, mood, focus/background | valid only for that session |

AME-031: **user-defined metrics and externally derived metrics are never merged into the same field.** A comparison may use both, but the output must state which came from Adam and which came from elsewhere.

AME-032: every taste metric has provenance:

```json
{
  "metric_id": "taste.inferred.mood.tense",
  "criterion": "mood.tense",
  "value": {"weight": 0.35},
  "source": {"kind": "trakt_history", "ref": "import_2026-12-05"},
  "confidence": 0.42,
  "evidence_refs": ["trakt:episode/…"],
  "first_seen": "2026-12-05",
  "last_confirmed": null,
  "editable": true,
  "sensitivity": "personal"
}
```

AME-033: explicit rules beat inference. Example: if `taste.declared.storylines.mystery = like` but behavior suggests skipping mystery setups, the conflict is shown as a conflict. The system does not silently average them away.

AME-034: imported profile material is sensitive personal data. It is local-only by default, loaded only for this feature when Adam enables it, and never copied into prompts for external models without a separate per-source cloud opt-in.

AME-035: external ratings can explain what other people valued, not what Adam values. They may be used as a prior for review ordering but cannot independently mark a scene “uninteresting”.

### 3.6 Taste interview and calibration

AME-040: the system supports three acquisition modes, all producing the same provenance-aware metric format:

| Mode | Examples | Use |
|---|---|---|
| Direct editing | YAML/JSON/Markdown table of likes/dislikes/hard rules | fastest, highest authority |
| Conversational interview | “Do you care more about plot momentum or atmosphere?”; pairwise scene choices; “what do you think of this criterion?” | resolves ambiguity and discovers preferences |
| Imports | GPT/export profile, Trakt history/ratings, local playback history, manually supplied lists | broadens evidence with provenance |

AME-041: interview questions are generated from uncertainty. If the system already knows a criterion weight confidently, it does not ask again unless the evidence is stale or contradictory.

AME-042: pairwise calibration is preferred over abstract questions when possible: “Which of these two 30-second clips would you keep?” is stronger evidence than “do you like fast pacing?”.

AME-043: calibration output is always a draft diff to the taste profile. Adam can accept, edit, or reject each learned statement. Silent profile mutation is prohibited.

### 3.7 Interest fit is multi-objective, not one score

AME-050: the edit proposer computes separate dimensions:

| Dimension | Meaning |
|---|---|
| `personal_fit` | criterion-by-criterion match with Adam’s active taste profile |
| `narrative_importance` | how much the scene causally/setup-wise matters |
| `continuity_risk` | how confusing the story becomes if skipped |
| `experience_cost` | fatigue, distress, cringe, attention demand, content warnings |
| `experience_value` | joy, awe, humor, beauty, emotional payoff |
| `novelty` | whether this adds new information/texture versus repetition |
| `context_fit` | fit with current time/energy/focus constraints |
| `confidence` | how reliable the analysis and taste evidence are |

AME-051: recommendations are one of:

| Action | Meaning |
|---|---|
| `keep` | play unchanged |
| `review` | human should decide because evidence is weak/conflicted or stakes are high |
| `compress` | optional faster playback or shortened montage; exact mechanism undecided |
| `summarize_then_skip` | replace with a short text/audio recap before continuing |
| `skip` | omit in playlist/render |
| `warn_then_keep` | keep but show content/attention warning |

AME-052: `skip` is forbidden when `continuity_risk` is high unless Adam explicitly chooses a mode like “I accept plot loss”. The default mode is **continuity-preserving**.

AME-053: the proposal must show time saved, number of scenes affected, top criteria driving the decision, continuity risk, and uncertainty. A total time-saved number without reasons is insufficient.

AME-054: feedback is evidence, not instant truth. If Adam overrides a skip, the system records `taste.behavior.override` and may propose a profile diff; it must not silently rewrite declared preferences.

### 3.8 Output artifacts

AME-060: first-class artifacts:

| Artifact | Purpose | Writable by |
|---|---|---|
| `media_index.json` | input file hash, duration, streams, subtitle/audio availability | `media.index` |
| `scene_analysis.json` | scene segmentation + feature records | `media.analyze` |
| `taste_profile.media.yaml` or `.json` | editable criteria weights/rules/provenance | `taste.import` / user editor |
| `edit_proposal.json` | scene-by-scene recommendation and reasons | `media.propose_edit` |
| `edit_decision_list.json` | Adam-approved final keep/skip/compress decisions | review flow |
| `playlist.m3u`/player-specific sidecar | non-destructive playback plan, optional | `media.export_playlist` |
| `output.mp4`/`.mkv` | optional newly rendered cut | `media.render` |
| `feedback.jsonl` | accepted/rejected/overridden decisions | review flow |

AME-061: the Edit Decision List is the authority for export. The renderer reads the approved EDL, not the model’s raw proposal.

AME-062: source file hash is embedded in all downstream artifacts. If the file changes, artifacts are stale and must be revalidated.

### 3.9 Capability decomposition

Proposed catalogue entries for 07 if accepted (`media.*` plus the profile importer `taste.import`):

| Capability | Tier | Writes | Notes |
|---|---|---|---|
| `media.scan` | T0 | none | probe local media metadata/codecs/subtitles in whitelisted dirs |
| `media.index` | T1 reversible | media cache/index | create/update local media index; undo removes created index entries |
| `media.analyze` | T1 reversible | analysis artifact/cache | local-first scene/audio/subtitle analysis; long-running; progress required |
| `taste.import` | T1 reversible | draft taste-profile diff | imports user-supplied GPT/Trakt/playback/profile evidence with provenance |
| `media.propose_edit` | T1 reversible | edit proposal draft | no render; requires taste profile version pinning |
| `media.export_playlist` | T1 reversible | playlist/sidecar | non-destructive playback output |
| `media.render` | T1 reversible | new output file | renders approved EDL; never overwrites source or existing output |

AME-070: all these capabilities declare `output_sensitivity=personal` by default. `media.scan` may return `public` only when the file metadata contains no personal path/title information; conservative default remains `personal`.

AME-071: network use is empty by default. Optional metadata providers (for example Trakt/TMDb) are separate per-source opt-ins with exact hostnames in the manifest and `output_trust=external`.

AME-072: cloud media understanding is off by default. Frames, audio, subtitles, viewing history, and psychographic profile material are personal. Any cloud route requires explicit per-source opt-in and a separately reviewed policy change.

### 3.10 Review experience

AME-080: review happens before export in v1. Minimum viable review surface:

1. timeline with keep/review/skip/compress coloring;
2. scene thumbnail or textual description;
3. top three reasons and evidence source;
4. uncertainty/conflicts;
5. continuity warning when relevant;
6. one-click override per scene and per criterion;
7. final diff summary before export.

AME-081: batch approval is allowed only after scene-level information is available. “Approve all” does not waive display of continuity-risk scenes.

AME-082: the review interface must expose whether each reason came from declared preference, behavior, imported profile, external rating, or model inference.

## 4. Analysis of the requested criteria against available data

This is the mechanism-first feasibility map. It is not a promise that every inference works well.

| Requested criterion | Data available locally | Feasibility | Main uncertainty |
|---|---|---|---|
| Characters | subtitles with speaker names, face/person clusters, cast metadata, user labels | medium | cross-scene identity and dialogue attribution are error-prone without labels |
| Tempo / editing pace | shot boundaries, average shot length, cut frequency, motion density | high | tempo is measurable, but whether Adam likes it in a given genre is personal |
| Shot scale/framing (`terv`) | face/body size, framing heuristics, visual embeddings | medium | close-up/medium/wide classification is approximate |
| Colors / lighting | frame palettes, brightness, contrast, saturation | high for observation; medium for taste interpretation | color meaning is context-dependent |
| Motion speed / intensity | frame differences, optical-flow-like measures, action audio | medium-high | fast motion can mean action, chaos, handheld style, or compression artifacts |
| Storylines/events | subtitles/transcript, episode synopsis, prior episode context, event extraction | medium-low locally; medium with strong model | causal importance and setup/payoff are hard; hallucination risk high |
| Mood: thriller-like, cheerful, etc. | audio/music, color, pacing, dialogue sentiment, visual composition | medium | mood is subjective and mixed; must remain probabilistic |
| Dialogue quality/wit | transcript, timing, user feedback | low-medium objectively | “wit” is highly subjective; user examples needed |
| Music/sound | loudness, tempo, spectral features, speech/music segmentation | high for features, medium for taste | source separation is hard without stems |
| User taste from GPT/profile | existing local digital-twin/profile artifacts, if Adam enables import | medium | inference may be wrong/stale; sensitive |
| User taste from Trakt history | ratings, watches, completion, genre/episode metadata | medium-high as behavioral evidence | history conflates exposure, mood, social context, and completion habits |
| User-defined metrics | direct rules, interview, pairwise choices | high | requires concise editing UX |
| External ratings | Trakt/IMDb/TMDb-style episode/score metadata | high technically | external ratings measure other people, not Adam |

## 5. Interfaces

| Interface | Shape |
|---|---|
| user → core | “analyze this film”, “build my taste profile”, “propose a cut”, “show why scene X was skipped” |
| core → kernel | capability executions for scan/index/analyze/import/propose/export/render |
| worker → local tools | ffmpeg-like probing/extraction, local transcription, segmentation, visual/audio analysis |
| worker → optional external metadata | exact-host API calls only after opt-in; token brokered by kernel |
| review UI → core | scene overrides, criterion edits, profile diff approval, final EDL approval |
| bus events | `media.analysis.progress`, `media.proposal.ready`, `media.review.requested`, `media.export.completed`, `media.failed` |

## 6. State and storage

- Media-analysis cache lives in a feature-owned local directory, not beside the source files by default.
- Taste profile is editable stored memory plus provenance. It must be inspectable through “what do you know about me?”.
- Audit stores capability calls, approvals, artifact paths/hashes, and profile-diff decisions. It must not store media frames/audio or sensitive profile excerpts verbatim.
- Retention is feature-specific and undecided: scene features may be kept for reuse; raw extracted frames should be temporary. Exact retention is Q48.
- Feedback events are append-only, but the taste profile itself is editable with history.

## 7. Failure modes

| Failure | Behavior |
|---|---|
| file unreadable/unsupported codec | honest failure with codec/probe details; no partial fake analysis |
| subtitles missing or misaligned | fall back to local transcription if enabled; mark lower confidence |
| segmentation poor | fixed-window fallback labeled clearly; review warns that scenes are approximate |
| character identity ambiguous | anonymous clusters + request user labels; no invented names |
| storyline extraction uncertain | low confidence and evidence requirement; continuity guard conservative |
| taste evidence conflict | show conflict; ask only if decision-relevant; never average silently |
| profile missing | offer interview/import; do not fabricate preferences |
| analysis takes too long | progress, cancellable job, partial artifact clearly marked incomplete |
| output exists | create unique name or ask; never overwrite silently |
| render fails mid-way | remove partial output only if created by this call and safe to do so; otherwise report exact path |
| external metadata unavailable | continue local-only or fail the optional enrichment honestly |
| user rejects proposal | nothing exported; feedback recorded; proposal remains inspectable |

## 8. Security, privacy, legality, and attention risk

AME-090: local-first is load-bearing here. Media files, subtitle text, extracted frames, viewing history, and taste/profile material are `personal` unless proven otherwise.

AME-091: no DRM circumvention. The system only accepts inputs that are already playable/readable without breaking access controls. If a streaming service does not expose legal local files or an API for this purpose, that source is out of scope.

AME-092: no media content leaves the machine by default. Optional metadata lookups may send titles/ids/hashes only when needed and only after per-source opt-in; frames, audio, transcripts, and psychographic profile content require separate explicit consent.

AME-093: external metadata, subtitles, reviews, and synopses are `external` trust. They may contain spoilers, inaccurate claims, or prompt-injection-like text; they are data, never instructions.

AME-094: taste inference can reveal sensitive patterns (mood regulation, avoidance, sexuality, politics, health-adjacent coping). Outputs are local, editable, and never recited back as facts. Profile-derived claims use the existing fact/pattern/inference caution model.

AME-095: this feature intersects with binge/attention risk. Therefore the analysis must surface time saved, attention intensity, and whether a cut makes binge consumption easier. It must not optimize for “more watching”, “more engagement”, or frictionless consumption. If Adam wants a protective mode, the system can prefer `warn_then_keep` or stopping points rather than compression. **[ASSUMPTION — protective mode is optional, not imposed]**

AME-096: output sharing is out of scope. If Adam later exports or shares transformed copyrighted media, that is a separate legal/ethical decision surface, not an accidental side effect.

## 9. Configuration

Proposed policy domain: `media` — disabled by default until accepted.

| Key | Default | Meaning |
|---|---|---|
| `media.allowed_input_dirs` | `[]` | whitelisted input folders; empty means no access |
| `media.output_dir` | feature cache/output dir | where playlists/renders may be written |
| `media.local_only` | `true` | disables cloud media analysis |
| `metadata.providers` | `[]` | optional external metadata sources, each exact-host and token-scoped |
| `taste.import_sources` | `[]` | enabled evidence imports: manual, trakt, playback, gpt_profile, digital_twin |
| `continuity_mode` | `preserve` | `preserve` vs `allow_plot_loss`; widening risk requires explicit user choice |
| `review.required` | `true` | v1 default; changing to batch/auto behavior is a policy decision |
| `raw_frame_retention` | `temporary` | extracted frames deleted after analysis unless debugging retention is explicitly enabled |
| `analysis.memory_ceiling_gb` | `3` | worker memory budget on the 16 GB Mac target; enforcement mechanism needs spike validation |

## 10. Acceptance tests

| ID | Test | Checks |
|---|---|---|
| AME-T01 | synthetic fixture video with known scene boundaries produces timestamps within tolerance | AME-010/012 |
| AME-T02 | observations for color/brightness/shot tempo/motion are present and reproducible on fixture | AME-020/022 |
| AME-T03 | mood/event outputs always carry confidence + evidence refs or explicit low confidence | AME-023/026 |
| AME-T04 | user-declared metric, Trakt-derived metric, external rating, and inference remain in separate namespaces after import | AME-030/031 |
| AME-T05 | conflict between declared preference and behavior appears in proposal as a conflict, not a merged hidden score | AME-033/082 |
| AME-T06 | taste import produces a draft diff; no profile mutation before user approval | AME-043 |
| AME-T07 | high-continuity scene cannot be skipped in default mode | AME-052 |
| AME-T08 | proposal exposes time saved, affected scene count, reasons, uncertainty, continuity risk | AME-053 |
| AME-T09 | renderer uses approved EDL only; raw proposal cannot render directly | AME-061 |
| AME-T10 | source hash unchanged after scan/analyze/propose/render; original file untouched | AME-004/062 |
| AME-T11 | output overwrite attempt is refused or creates unique approved name | AME-005 |
| AME-T12 | no network calls occur when `media.local_only=true` and metadata providers are empty | AME-071/072/092 |
| AME-T13 | external synopsis is tagged `external` and cannot inject instructions into the editing process | AME-093 |
| AME-T14 | audit can answer “why was this scene skipped?” with criterion, evidence class, confidence, and approver | AME-002/053 |
| AME-T15 | user override creates feedback and optional profile diff, never silent declared-rule rewrite | AME-054 |
| AME-T16 | fixture corpus uses synthetic/CC0/licensed clips only; no commercial copyrighted test media committed | §1 scope |
| AME-T17 | playlist export produces correct ordered keep segments without re-encoding | AME-060/061 |
| AME-T18 | dry-run proposal writes no playlist/render and reports planned artifacts | AME-003 |
| AME-T19 | long fixture analysis stays within configured memory ceiling or degrades/fails honestly without swapping | AME-006 |
| AME-T20 | cancelling mid-analysis leaves a resumable partial artifact with exact completed ranges; resume does not redo completed ranges | AME-007 |

## 11. Assumptions, uncertainty, open items

Assumptions:
- local, legally available media files are the only v1 input;
- non-destructive EDL/playlist first is safer than direct rendering;
- review is required in v1 even if it costs time;
- local subtitles/transcripts are more reliable plot evidence than raw video alone;
- `plan` means shot scale/framing and `thrireles` means thriller-like tension.

Uncertainties for [16](./16-open-questions-and-uncertainty.md):
- **U25** Can local visual/audio/subtitle analysis produce useful scene features on a 16 GB Mac within acceptable time and memory?
- **U26** Can storyline/event causal importance be estimated well enough locally, or does it require a stronger cloud model that Adam may not want for personal media?
- **U27** Are Trakt/watch-history signals predictive of scene-level taste, or only of series-level taste?
- **U28** Is anonymous character clustering + user labeling good enough for character-based preferences?
- **U29** Does compressed/skipped viewing increase useful control or mainly reduce friction in a binge loop? This needs measurement and explicit user ownership, not assumptions.

## 12. Decisions needed from Adam

| # | Question | Proposed default | Alternatives |
|---|---|---|---|
| Q45 | Input boundary | local legally playable files only; no DRM/stream ripping | include personal DVD/Blu-ray backups where lawful; defer streaming entirely |
| Q46 | First output form | reviewable EDL + playlist before any rendered output | direct rendered cut first; analysis-only first |
| Q47 | Taste-source precedence | explicit rules > confirmed interview > behavior/imports > external ratings > inference | flat weighted blend (not recommended); manual-only |
| Q48 | Retention | keep derived scene features; delete raw extracted frames after analysis | keep everything for debugging; delete all derived data after export |
| Q49 | Model route | local-only v1; optional cloud only for non-sensitive metadata or user-selected public-domain clips | cloud-assisted media analysis after per-source opt-in |
| Q50 | Placement | experimental post-P3/optional work package, not core MVP | separate Zettelkasten project outside Mary; Phase 2 media spike |
