# 02 — Kernel (Zone 0)

Status: **Draft v0.1** · 2026-12-03 · Owner: Adam Gy. Nemes · Requirement prefix: `KER`
SPEC trace: §3.2–3.4, §4.1–4.2, §5.3 (enforcement), §8.4, §8.5, §9, §13
Depends on: [00](./00-architecture-and-contracts.md) (channels, RPC, enforcement matrix), [01](./01-data-model.md) (policy, standing orders, approvals, action records, DDL).
Feeds: every other doc. Kernel decisions here are the law of the system.

---

## 1. Purpose and scope

The kernel is the **single door** through which anything real happens: capability execution, model calls, approvals, policy, audit, secrets, process supervision, the workshop. It is Zone 0: human-edit-only, small, boring, and reviewable by Adam in one sitting (target ≤ ~4k LOC excluding tests **[ASSUMPTION]**).

## 2. Responsibilities / non-responsibilities

**The kernel MUST:**
1. Evaluate every capability call against policy and either execute, ask, or deny — never delegate this judgement to the core.
2. Write the append-only, hash-chained audit log; it is the only writer.
3. Hold all secrets; issue per-capability, per-call access (never ambient).
4. Enforce model-call sensitivity rules and budget caps at its own boundary (gateway, decided Q20).
5. Spawn, sandbox, time-out and reap capability workers and the coder.
6. Supervise core/voice/helper/telegram; health-check; restart; roll back.
7. Run the workshop pipeline machinery (worktrees, verify, merge, tags) — the *content* is produced by roles in Zone 1/2, the *gates* are here.
8. Serve the approver/CLI UI socket; persist and re-present pending approvals.
9. Generate sandbox profiles from policy and install them at spawn time.

**The kernel MUST NOT:**
1. Contain model logic, conversation logic, persona, planning, summarizing. Those are core.
2. Render anything beyond plain-text facts for approvals. It has no UI of its own.
3. Parse or evaluate natural language. Policies and standing orders are machine structures.
4. Auto-update itself. Ever. (ARC-003/005)
5. Trust content of any payload for decisions — decisions use structure (tier, labels, constraints, hashes), not meaning.

## 3. Design: process anatomy

Python 3.12 (Q19), single process, asyncio. Internal modules are separate files with narrow contracts; no module reaches into another's internals (enforced by import-linter in CI **[ASSUMPTION]**).

```
face-kernel
├── rpc/          framed JSON-RPC server: K-CORE (socketpair), KUI (UDS), spawn-pass helpers
├── policy.py     TOML→model, validation, last-good fallback, glob/constraint matchers
├── gate.py       decision procedure (01 §7.1), rate limiter, probation logic
├── approvals.py  create/render/persist/expire/consume decisions; channel matrix
├── audit.py      chain writer, verify, views, purge procedure
├── secrets.py    Keychain broker client (helper) + CLI management path
├── gateway/      model gateway: local (Ollama), cloud (OpenRouter), records, budget
├── workers.py    spawn/sandbox/timeout/reap; output caps; token protocol
├── supervise.py  child table, heartbeats, restart policy, crash-loop, safe mode
├── workshop/     pipeline gates (spec in 08); kernel owns worktrees/tags/merge
└── cli/          `face` commands served over KUI
```

KER-001: the kernel never imports from `core/`. Shared schemas live in a small `face_schemas` package (generated from 01) owned by the kernel and vendored read-only into core builds **[ASSUMPTION]**.

### 3.1 Sandbox profiles (decided Q17)

Profiles are generated at kernel start (or on policy change) from templates in the **installed** kernel tree, written to `FACE-Kernel/run/*.sb`, and passed to `sandbox-exec -f`. Template fragments are data, not string concatenation of user input.

<!-- sb:core -->
```scheme
;; core.sb — generated; do not hand-edit
(version 1)
(deny default)
(import "system.sb")

;; read-only system + interpreter
(allow file-read* (subpath "/System") (subpath "/usr") (subpath "/Library/Frameworks")
       (subpath "/opt/homebrew") (subpath "/bin") (subpath "/sbin"))
;; realpath() needs metadata on ancestor dirs of the interpreter (measured: without
;; this the interpreter cannot even start — spec-conflict #1, decided 2026-12-07)
(allow file-read-metadata (literal "/opt") (literal "/opt/homebrew"))
;; the interpreter itself, wherever it lives: injected at generation time from the
;; resolved sys.executable/sys.base_prefix (uv, Homebrew, framework builds all differ —
;; measured 2026-12-07: a verbatim fixed-path profile blocks the uv interpreter's own
;; dylib). Same mechanism as worker.sb's ;;@EXEC/;;@READ. ;;@INTERP expands to file-read* subpaths of the prefix and exe dir, plus exec literals.
;;@INTERP
;; read-only repo (Zone 1/2 source). kernel/ helpers/macos/ *.sb are EXCLUDED below.
(allow file-read* (subpath "<REPO>"))
(deny file-read* (subpath "<REPO>/kernel") (subpath "<REPO>/helpers/macos"))
(deny file-read* (regex #"<REPO>/.*\.sb$"))

;; Zone 3 + runtime reads/writes. NOTE: core has NO write access to the repo at all —
(allow file-read* (subpath "<FACE_DATA>") (subpath "<VAULT>/Life/FACE") (subpath "<VAULT>/.git"))

;; capabilities and core code change only via the workshop (kernel-owned).
;; Zone 3 data (persona prompt, preferences, routines, memory notes) lives in
;; the vault and FACE data dir, not the repo [ASSUMPTION - confirmed in 03/06].
(allow file-write* (subpath "<FACE_DATA>") (subpath "<VAULT>/Life/FACE") (subpath "<VAULT>/.git")
       (literal "/dev/null") (subpath "/tmp") (subpath "/private/tmp"))

;; the kernel tree: nothing — no read, no write, no flags (Q17)
(deny file-read* file-write* file-write-flags (subpath "<FACE_KERNEL>"))

;; process: posix spawn of known interpreters/tools only; NEVER sandbox-exec/chflags/security
(deny process-exec (literal "/usr/bin/sandbox-exec") (literal "/usr/bin/chflags")
      (literal "/usr/bin/security"))
;; exec allowlist: interpreter + git (vault memory commits, DAT-084) + true.
;; Honest limit: anything python itself can do in-process is not bound by this list;
;; the real boundaries are the file/network rules above.
(allow process-exec (literal "/usr/bin/env") (regex #"python3?(\.[0-9]+)?$")
      (regex #"^/usr/(local/)?bin/git$") (regex #"^/opt/homebrew/bin/git$") (literal "/usr/bin/true"))
;; fork/spawn itself must be allowed or the exec allowlist is dead letter (deny default
;; denies process-fork — spec-conflict #3, decided 2026-12-07). The allowlist above still
;; constrains WHAT may execute; this only permits the act of spawning.
(allow process-fork)

;; network: "localhost" only. MEASURED 2026-12-07 (macOS 27, Adam's Mac): SBPL accepts only
;; "*" or "localhost" as hosts — literal IPs are rejected — and "localhost" matches ALL local
;; interface addresses (loopback + LAN), verified empirically. Strict loopback-only is not
;; expressible in SBPL. Accepted residual: core can reach LAN hosts, not the internet.
;; [DECIDED 2026-12-08 by Adam: cloud egress moves OUT of the kernel core into a
;; network-enabled gateway worker (binary network, Q23). Core never touches the internet.
;; KER-070/071/072 semantics unchanged — the gateway remains the single choke point and
;; audit writer; only its dispatch mechanism changes: kernel spawns a sandboxed worker
;; carrying the request, worker does the TLS call, response returns over the worker pipe.]
;; everything else stays denied by (deny default)
(allow network-outbound (remote ip "localhost:*"))
;; SBPL operation for listen() is network-inbound, not network-bind (measured 2026-12-08).
;; As above, "localhost" is the only useful host token SBPL accepts here and includes LAN interfaces.
(allow network-inbound (local ip "localhost:*"))
```

KER-010: `<REPO>`, `<FACE_DATA>`, `<FACE_KERNEL>`, `<VAULT>` are substituted at generation time. Substitution MUST use fully resolved real paths (e.g. `/private/tmp/...`, never a symlinked `/tmp/...`): sandbox rules match real paths, so an unresolved symlinked substitution silently disables the deny it was meant to express — measured 2026-12-07 (writes and chflags into the kernel tree were ALLOWED with an unresolved substitution). `system.sb` import is best-effort (path varies by macOS version); generation fails closed if missing **[U-03]**.
KER-011: `file-write-flags` is denied for the whole `<FACE_KERNEL>` tree **and** `chflags`/`security`/`sandbox-exec` exec is denied — the two halves of the Q17 protection. If either can't be expressed, kernel start fails.
KER-012: `worker.sb` additionally: no `process-exec` at all except the worker entrypoint; network = deny-all, or allow-outbound-all if manifest `network` non-empty (Q23: binary). Write = worker temp + declared `fs.write` paths. `coder.sb` = write only its worktree + temp; network outbound allowed (Devin CLI needs its vendor); no read of `<FACE_KERNEL>` or Keychain.
KER-013: the kernel validates its generated profiles at start with a **probe suite** (spawns a trivial probe process under each profile attempting: write to kernel tree, exec chflags, connect kernel-ui.sock, outbound network, spawn another process — each must fail). Probe failure ⇒ safe mode + notify Adam. This is the empirical check of [U-03] on every boot.

### 3.2 Startup self-test (implements ARC-008)

1. Verify installed tree: `bin/manifest.json` (file → sha256 list) matches actual files; `uchg` flag present on `bin/` and `run/*.sb` parent policy files.
2. Verify `audit.db` chain head (§3.5).
3. Validate `policy.toml` against `PolicyFile` schema; on failure load newest valid from `policy.history/`; if none, deny-all built-in policy and enter safe mode.
4. Run sandbox probe suite (KER-013).
5. Only then spawn helper/core/voice/telegram.

### 3.3 Child supervision

| Child | Restart policy | Health input | Crash-loop rule |
|---|---|---|---|
| helper | immediate, unlimited | rpc ping 5 s | after 5 fails/10 min: continue without senses (degraded), notify |
| core | immediate | `health.report` 5 s + watchdog health-check after restart | > 3 restarts/5 min ⇒ rollback to `known-good`; if still looping: hold down, safe mode, mute self-edits (ARC-016) |
| voice | immediate | rpc ping | degrade to text-only after 3 fails |
| telegram | exponential backoff 5–300 s | self-reported | outbound-only; failures only logged |
| worker | none (per-call) | timeout kill | counts into capability error stats (used by probation/graduation) |

KER-020: on core restart the kernel sends it the list of its in-flight tasks (from audit `started`-without-completion) so the core can reconcile: re-ask, resume, or mark interrupted.

## 4. Policy engine

### 4.1 Loading

KER-030: pipeline = read TOML → convert → validate against `PolicyFile` schema (01 §8) → cross-checks:
- every `domain.capabilities` glob matches at least one *existing or planned* capability id pattern (warn, not fail — planned domains exist);
- `egress.default_route` names an existing route;
- `auto_merge.excluded_paths` ⊇ mandatory set (DAT-055) — **kernel-enforced even if the file omits them**;
- `senses.denylist_apps` non-empty (warn if empty);
- no two domains overlap on the same concrete capability id (fail).

KER-031: policy is immutable-in-memory; a change creates a new `pol_` version, written to `policy.history/<version>.toml` **before** activation, plus an audit record `policy_version` with the diff hash and approval ref (T3) or `narrow` provenance.

### 4.2 Matchers (the policy-critical pure functions)

- `glob("calendar.*", "calendar.create_event")` ⇒ true. Only `*` (rest-of-string suffix) supported: pattern must end with `.*` or be exact. Anything fancier is rejected at validation.
- Constraint eval (01 §7): JSON Pointer into `args`; ops: `eq` (deep equality), `in` (value ∈ list), `absent` (pointer missing), `empty` (missing, null, `""`, `[]`), `max_len` (string length ≤ value), `prefix` (string starts with value). Unknown/missing pointer for `eq`/`in`/`max_len`/`prefix` = constraint **fails** (deny-by-default).

KER-032: matchers are a standalone pure module with ≥ 95% branch coverage required. Policy bugs here are security bugs.

### 4.3 Rate limiting

Token bucket per key (`capability:<id>` from manifest/policy; `so:<id>` for standing orders), in-memory, not persisted across kernel restart **[ASSUMPTION — acceptable loss for single user]**. Denied calls produce `policy.rate_limited` and an audit record; repeated rate-limit hits (≥ 5 in 10 min) raise a `suggestion` to slow down / review, surfaced to Adam.

### 4.4 Probation

State per generated capability: `capabilities/<id>/.state.json` = `{uses_remaining, graduated_at?}` (kernel-owned file). `uses_remaining` decrements on each **executed** (not denied/dry-run) call. At zero: `graduated_at` set, effective tier reverts to manifest, audit record written. During probation: always ask (effective tier +1 capped at T2) **and standing orders never apply** (01 §7.1 note).

## 5. Approval manager

### 5.1 Lifecycle

```
create (subject: action/policy/activation/selfedit/standing_order)
  → render facts (kernel-side) → persist approval_request (audit) → notify channels
  → one of: decision (single-use) | expiry sweep (approval_expired) | kernel restart (re-notify)
```

KER-040: `payload_hash = sha256(jcs(canonical_payload))` where canonical payload per kind:
- `action`: `{capability, version, args(redacted per x-redact), why, effective_risk, dry_run}`
- `policy_change`: the **validated new policy object** (post-schema), not the draft text
- `capability_activation`/`selfedit_merge`: `{proposal_id, diff_hash, manifest_hash?}`

KER-041: respond verifies: exists, not expired, nonce match, **payload_hash match**, single-use consume — then executes the subject atomically with the decision record write. Order: write decision record → execute → write action/activation record. If execution fails after approval, the failure is recorded; approval is not reusable.

### 5.2 Channel matrix (Q18 = option A)

| Kind × tier | HUD card | Approver panel (Zone 0) | Telegram | CLI |
|---|---|---|---|---|
| action T1 | ✓ | ✓ | ✓ | ✓ |
| action T2 | ✓ | ✓ | ✓ | ✓ |
| standing_order create (T3) | — | ✓ | ✓ | ✓ |
| policy_change (T3) | — | ✓ | ✓ | ✓ |
| capability_activation (T3) | — | ✓ | ✓ | ✓ |
| selfedit_merge (T3) | — | ✓ | ✓ | ✓ |

KER-042: HUD cards are display mirrors only. Their buttons route through KUI (`approval.respond`) exactly like the CLI — the kernel cannot tell a HUD click from a CLI command, which is acceptable for T1/T2 under option A but is exactly why T3 is excluded from HUD. This trade-off is explicit.

### 5.3 Fact rendering (kernel-side, no model)

Templates per kind (examples):

```
action:      "{summary} — capability {id} v{ver}"
facts:       what: "{verb} {object summary}", touches: "{domains}",
             permission: "{permissions or 'none new'}", network: "{hosts or 'none'}",
             undo: "{undo_hint or 'not undoable — this is why it asks'}"
policy:      "Policy change: {N} lines changed" + per-domain widen/narrow bullets
             computed by structural diff (never the draft prose)
selfedit:    "{files} files, +{a}/−{r} lines in {paths}; change kind: {cls}"
             + risk findings verbatim + diff_ref (path to full diff file)
```

KER-043: `summary_public` derivation: re-rendered from facts with personal fields replaced by `"<personal: see it on the Mac>"`. The fields considered personal are: `args` values, file contents, event/mail titles, any `personal`-labelled context. The renderer is conservative: when unsure, redact. Test: a prompt whose `summary_public` contains any arg string fails (KER-T09).

### 5.4 Expiry & re-present

Sweep every 30 s: expired ⇒ `approval_expired` record + notify. Kernel restart: `approval_pending` view (01 §13.1) re-notifies all still-valid requests.

## 6. Audit writer

KER-050: single-writer append queue. Each record: validate against its 01 schema → serialize canonical JSON → compute chain hash → insert in one transaction. A schema-invalid record is a **kernel bug**: it is written under `record_kind = 'system'` with `error` payload rather than dropped (the log must never silently lose an event; ARC-042).

KER-051: `audit.verify`: recompute chain from genesis (or last checkpoint) streaming; run at start, nightly (launchd calendar timer wakes kernel task), and on `audit.verify` RPC. Broken ⇒ `audit.integrity`: refuse T1+ execution, safe mode for writes, notify (00 §14) **[ASSUMPTION: reads still allowed]**.

KER-052: purge implements 01 §14.2 exactly: CLI-only, requires `--archive <path>`, writes checkpoint first, single transaction, re-checks chain after. Purge of rows younger than 30 days refused **[ASSUMPTION]**.

## 7. Secrets

KER-060: storage = macOS Keychain, service `ai.face.secrets.<name>` (confirmed 2026-12-07, aligning with 00 §12), `kSecAttrAccessibleAfterFirstUnlock`, ACL bound to helper/kernel where supported. Access paths:
- kernel itself needs: `openrouter_api_key` (gateway), `telegram_bot_token` (telegram child config).
- a capability declares `secrets = ["x"]` ⇒ the kernel fetches `x` and injects it into that worker's environment for that one call. Workers never see other secrets. Audit records the fact `secret x used`, never the value.

KER-061: broker = the Swift helper exposes `secret.get/set/delete/list` on **K-HELPER-ACT** only (Zone 0 channel). Until the U12 spike decides final Keychain ACL mechanics, fallback: kernel uses `security` CLI directly (itself exempted from its own sandbox — kernel is not sandboxed by choice; see §9 honesty note). `face secret set` reads value from stdin, never argv **[ASSUMPTION]**.
KER-062: audit/log scrubbing: a defensive regex pass over all log lines replaces any 20+ char token-looking string that matches a known secret value with `[secret]`. The kernel keeps the set of known secret values in memory only for this scrubbing.

## 8. Model gateway (decided Q20)

KER-070: `model.complete(params)` / `model.stream(params)` where params = `{role, route, model?, messages: [{role, content, trust, sensitivity, source_kind, ref}], max_tokens, temperature, schema_hint?, budget_class}`. Responses include `usage` and a `ModelCallRecord` is written for every call including blocked ones.

Enforcement order (first failure wins):
1. route exists in policy, model ∈ route.models (or route default).
2. **sensitivity**: `max(item.sensitivity for item in messages)` vs `route.max_sensitivity`; `personal` allowed on a cloud route only if **all** personal items' `source_kind` ∈ `egress.personal_cloud_sources`. → `model.sensitivity_blocked`
3. **budget**: monthly sum of `cost_usd` (from `model_call` records this calendar month) + estimate for this call > `monthly_budget_usd` → `model.sensitivity_blocked` variant `model.budget_exceeded`. Cost table per model lives in policy `egress.route[].cost_per_mtok` **[ASSUMPTION: added field, schema addition needed — noted in 16 as spec edit]**; free models cost 0.
4. dispatch: `local` → Ollama HTTP (`127.0.0.1:11434`) with `format` = schema hint where supported; `cloud` → OpenRouter chat completions with `Authorization` from secrets. Response normalized to `{content, usage}`.
5. streaming: JSON-RPC notifications `model.chunk {stream_id, delta}`; end marker carries usage.

KER-071: the gateway does not retry across vendors (that's core's router policy, 03) but does implement one same-route retry on transient 5xx/timeout.
KER-072: `prompt_hash = sha256` of canonical messages array; prompt text itself is **not stored**. `item_refs` = the `ref` fields of items that had them.

## 9. Honesty note on kernel self-protection

The kernel itself is **not** sandboxed (it must spawn sandboxed children and manage the system). Its protection is: `uchg` on its files, children confined, minimal listening surface (one UDS + loopback nothing), human-only edits. A compromised kernel is total compromise — this is stated in 13 as the top residual risk, with the dedicated-user upgrade path (Q17 alternative) as the planned mitigation if you ever want it.

## 10. Failure modes

| Failure | Behavior |
|---|---|
| policy.toml invalid at boot | last-good; none ⇒ deny-all + safe mode (KER-030) |
| sandbox probe fails | safe mode, no core start, notify (KER-013) |
| audit chain broken | reads allowed, T1+ refused (KER-051) |
| worker timeout | kill, `cap.timeout`, record; no retry by kernel (core decides) |
| worker output > 1 MiB | truncate, flag in record **[ASSUMPTION]** |
| approval decision arrives after execution already cancelled | rejected `approval.already_decided`; no execution |
| Keychain read fails | call fails `kernel.unavailable`-class `cap.failed` with reason; never falls back to plaintext |
| model gateway down mid-stream | error chunk, record `error` |

## 11. Configuration

All in `policy.toml` + `face.toml` (non-security). Kernel has exactly three env/CLI inputs: `--data-dir` (default `~/Library/Application Support/FACE-Kernel`), `--repo` path, `--dev` (relaxes uchg checks for dev installs, prints loud warning, refused if production plist present).

## 12. Acceptance tests

| ID | Test | Checks |
|---|---|---|
| KER-T01 | probe suite passes on Adam's machine post-install | KER-013 |
| KER-T02 | 200-case matcher unit corpus (globs, constraints incl. missing pointers) | KER-032 |
| KER-T03 | execute T1 without standing order ⇒ pending approval; approve ⇒ runs; second identical call with standing order matching ⇒ auto | 01 §7.1 |
| KER-T04 | tainted context + standing order present ⇒ still asks | step 7 |
| KER-T05 | T2 standing order without constraints rejected at creation; narrow one executes auto; probation capability never uses orders | DAT-040, §4.4 |
| KER-T06 | forged decision (wrong hash/nonce/reuse/late) ⇒ rejected, audited | KER-041 |
| KER-T07 | restart kernel with pending approval ⇒ re-presented; expire sweep works | §5.4 |
| KER-T08 | tamper one audit row ⇒ verify fails, T1+ refused, reads work | KER-051 |
| KER-T09 | approval with personal args ⇒ `summary_public` contains none of the arg strings | KER-043 |
| KER-T10 | cloud model call with personal item, no opt-in ⇒ blocked + record; with opt-in source ⇒ passes | KER-070 |
| KER-T11 | budget cap: simulate month sum ⇒ 101st call blocked | KER-070.3 |
| KER-T12 | worker with `network=[]` cannot reach internet; with hosts can reach out (binary, Q23 documented behavior) | KER-012 |
| KER-T13 | worker timeout + output cap enforced | §10 |
| KER-T14 | secret injected only into declaring worker; audit never contains value | KER-060/062 |
| KER-T15 | purge refuses < 30 days, writes checkpoint, chain verifies after | KER-052 |
| KER-T16 | crash core 4× in 5 min ⇒ known-good held, self-edits muted, notify | §3.3 |
| KER-T17 | kernel refuses start if `uchg` missing or manifest hash mismatch (production mode) | §3.2 |

## 13. Assumptions, uncertainty, open items

Assumptions: rate limiter not persisted; worker output cap 1 MiB; purge min age 30 d; import-linter for module boundaries; `schema_hint` passed to Ollama `format`.
Uncertainty: [U-03] sandbox strength (probed each boot but a probe is not a proof); [U-12] Keychain broker mechanics.
Open: exact `cost_per_mtok` schema addition (needs small 01 schema edit — flagged to Adam in 16); Ollama tool-calling support matrix (03).

## 14. Decisions needed from Adam

None new beyond what's recorded; [U-12] spike result will come back to you in Phase 0 with a recommendation.
