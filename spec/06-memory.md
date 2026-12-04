# 06 — Memory

Status: **Draft v0.1** · 2026-12-03 · Owner: Adam Gy. Nemes · Requirement prefix: `MEM`
SPEC trace: §7, Q5
Depends on: [01](./01-data-model.md) (MemoryItem, provenance, DDL), [05](./05-senses.md) (timeline), [03](./03-brain.md) (retrieval consumer, Summarizer role).
Feeds: 03 (context assembly), 10 (routines), 12 (`face what-do-you-know`).

---

## 1. Purpose and scope

The four-memory model and the exact mechanics of how things get remembered, retrieved, corrected and forgotten. The vault is the source of truth for semantic memory (Q5); everything else is derived and rebuildable.

## 2. Responsibilities / non-responsibilities

**Memory system MUST:** give every stored fact a provenance chain; keep the four kinds separate; make everything visible/editable/deletable by Adam; never silently infer sensitive traits (DAT-081); rebuild indexes from sources.
**MUST NOT:** merge conversation content into semantic memory without a summarization step with provenance; treat model inference as user fact (confidence + source kinds distinguish); overwrite Adam's edits (DAT-082).

## 3. Design

### 3.1 The four kinds (SPEC §7, operationalized)

| Kind | Store | Written by | Read path | Retention |
|---|---|---|---|---|
| Working | core RAM: current turn's ContextItems + last N turns | Talker/Doer runtime | direct | dies with conversation; overflow → Summarizer |
| Episodic | `timeline.db` (conversations, activity, tasks) | ingest/voice/task runners | SQL + FTS | Q28: activity 14 d raw → summaries; convs 90 d raw → summaries |
| Semantic | vault `Life/FACE/memory/**` md+YAML | Mary (Zone 3 write, logged) or Adam | sqlite-vec + exact lookup | until rejected/deleted |
| Procedural | `capabilities/**` + vault `Life/FACE/routines/*.md` | workshop / Mary (Zone 3) | capability registry + retrieval | versioned in git |

### 3.2 Vault layout (Zone 3)

```
Life/FACE/
  persona/            # persona prompt, style (BRN-070)
  memory/
    facts/            # kind=fact        e.g. facts/dentist-dr-kovacs.md
    preferences/      # kind=preference
    people/           # kind=person
    projects/         # kind=project
    places/           # kind=place
  routines/           # kind=routine — morning-brief.md, weekly-review.md
  daily/              # end-of-day recap notes (SPEC §10)
  proposals/          # proposed_change notes when Adam's edit blocks Mary (DAT-082)
```

MEM-001: one fact per file. Filenames are slugs; `id` (mem_ ULID) lives in frontmatter and is stable across renames. The id is what provenance refs use.
MEM-002: **every memory write is a vault git commit** by core (DAT-084): message = `mem: <op> <kind>/<slug> — <one-line basis>`; provenance JSON embedded. Commit identity: `Mary Noble <mary@face.local>` **[ASSUMPTION]** so `git log` separates Mary's writes from Adam's.
MEM-003: conflict rule: before writing, Mary re-reads the file. If `updated_by = adam` and the content differs from what she last indexed, she does not overwrite — she writes `proposals/<slug>-<date>.md` and (optionally) mentions it once. Adam's word is final, silently.

### 3.3 How memories are born

| Path | Mechanism | Guardrails |
|---|---|---|
| user says it | "remember that I…", or Talker detects explicit preference statement and **confirms** before storing | confirmation turn required unless phrased as a direct command |
| summarization | Summarizer rolls activity/conversations → candidate facts | candidates are `confidence ≤ 0.7`, `source_kind=model_inference`, and **surface in the morning brief / weekly review as suggestions**, not silently active facts [ASSUMPTION — key anti-creep mechanism] |
| capability output | e.g. contact details from mail triage | provenance refs the action id |
| Adam writes the file | direct vault edit | index picks it up; `updated_by=adam` |

MEM-010: **sensitive traits** (DAT-081): if `trait_class ≠ none`, storing requires an explicit user yes in that conversation, recorded in provenance (`refs` include the turn). The schema refuses otherwise. Asking looks like: *"This touches health — want me to remember it, or just use it today?"* — the default answer to ambiguity is don't store.
MEM-011: memory writes are zone-3 direct but **rate-limited** (max 10/day autonomous writes [ASSUMPTION]) and always visible: `memory.written` bus event + cognition panel entry + git log.

### 3.4 Retrieval

```
query → embed (local model) → vec_chunk ANN (k=12) + FTS fallback
     → filter: status=active, not expired, sensitivity allowed for the route
     → rerank by: recency, confidence, kind-priority (preference > fact > activity_summary)
     → top ~5 become ContextItems (trust=own_memory, or external if frontmatter says so — U14)
```

MEM-020: retrieval results carry their provenance into the brain context; when Mary states a remembered fact aloud she can always answer "how do you know that?" from `provenance` — eval-tested (12).
MEM-021: **index is rebuildable**: `face reindex` drops `index/` and rebuilds from vault + summaries. Index corruption is never data loss.
MEM-022: embeddings model: small local (384-dim assumption in 01 §13.3, e.g. `all-MiniLM-L6-v2` or Apple NLContextualEmbedding **[ASSUMPTION — pick at build; the DDL dim is tied to this choice]**). Embedding never leaves the machine; embeddings of personal content are as sensitive as the content (they're inside the data dir regardless).

### 3.5 Summarizer operation

- Triggered: conversation ends / grows long; nightly for activity; weekly for review.
- Input windows: bounded (one conversation, one day's activity). Output: summary rows (`activity_summary`, conversation summaries) with `provenance_json` refs.
- MEM-030: the Summarizer prompt includes the **loss statement requirement**: it must list what it dropped in categories (e.g. "dropped: exact times, app-switch order") **[ASSUMPTION — implements SPEC §6 'what was removed']**. The statement is stored with the summary.
- MEM-031: summaries of `external`-heavy content (screen text) remain `trust=external`. A summary of your own typing/conversation is `own_memory`. Mixed → `external` (floor rule, 01 §2).

### 3.6 "What do you know about me?" and forgetting

- `face what-do-you-know` / asking Mary: dumps memory grouped by kind with provenance, rendered readable. Telegram gets counts only (no personal content, Q13).
- "forget X": sets `status=rejected` (tombstone prevents re-learning — `memory_tombstone` table, 01 §13.2). "delete X completely": file removed, tombstone hash kept. Both logged.
- MEM-040: retrieval must respect `rejected` tombstones **and** re-learning guards: the Summarizer checks tombstone hashes before proposing facts [ASSUMPTION — approximate matching is fuzzy; exact-hash first, fuzzy later].

## 4. Interfaces

| Interface | Shape |
|---|---|
| memory write | vault file + git commit + `memory.written` event |
| retrieval | core-internal `memory.query(text, k, filters)` |
| summarization | model gateway, role=summarizer |
| tombstones | `timeline.db.memory_tombstone` |
| dump/edit | `face` CLI (12) + vault direct |

## 5. State and storage

Vault (truth) · `timeline.db` episodic · `index/` derived. Nothing memory-related in the repo.

## 6. Failure modes

| Failure | Behavior |
|---|---|
| vault not a git repo / git missing | memory writes still happen as files; commit skipped with warning; no silent loss |
| embed model missing | FTS-only retrieval; health degraded |
| conflicting concurrent edit (Adam editing while Mary writes) | re-read rule MEM-003; worst case: proposal note |
| index out of sync | rebuilt lazily on mismatch detection (content_hash) |

## 7. Security and privacy

- memory files are personal data in the vault — the vault is already Adam's most sensitive store; FACE adds no new exposure beyond what's there, but **memory.md files are included in any vault sync Adam uses** — honest note: if the vault syncs to cloud (e.g. git remote), semantic memory travels with it [ASSUMPTION — flagged, your call in 16].
- sensitive-trait items never enter Telegram/proactive `summary_public` paths.

## 8. Configuration

`face.toml`: retrieval k, kind priorities, autonomous-write rate limit, embed model id. Vault structure is fixed by this spec, not configurable.

## 9. Acceptance tests

| ID | Test | Checks |
|---|---|---|
| MEM-T01 | "remember that I prefer morning meetings" ⇒ confirm flow, file exists, provenance refs the turn | §3.3 |
| MEM-T02 | sensitive trait without explicit yes ⇒ not stored; with yes ⇒ stored with user_confirmed | MEM-010 |
| MEM-T03 | Adam edits a fact file ⇒ Mary writes proposal, not overwrite | MEM-003 |
| MEM-T04 | "forget the dentist thing" ⇒ rejected; Summarizer doesn't re-propose it next cycle | MEM-040 |
| MEM-T05 | `face reindex` from scratch reproduces query results (±order) | MEM-021 |
| MEM-T06 | "how do you know that?" ⇒ answer cites source kind + when | MEM-020 |
| MEM-T07 | memory write emits event + git commit with provenance | MEM-002/011 |
| MEM-T08 | summary stores loss statement | MEM-030 |
| MEM-T09 | inference candidates never become active facts without surfacing | §3.3 |
| MEM-T10 | rate limit: 11th autonomous write in a day is deferred | MEM-011 |

## 10. Assumptions, uncertainty, open items

Assumptions: vault path `Life/FACE/`; commit identity; rate limits; surfacing mechanism for inferred facts; embedding model choice pending.
Uncertainty: fuzzy dedup quality; retrieval quality of 384-dim local embeddings on personal text (measure in evals); whether mixed-trust floor is too conservative in practice.
Open: vault-sync exposure note (§7) — your call whether memory should have a `nosync` marker convention.

## 11. Decisions needed from Adam

Non-blocking: is `Life/FACE/` the right vault location, or do you want it elsewhere (e.g. under the project or a dedicated `Mary/` tree)?
