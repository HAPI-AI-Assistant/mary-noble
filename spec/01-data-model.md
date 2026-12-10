# 01 — Data Model

Status: **Draft v0.1 — awaiting Gate 1** · 2026-12-03 · Owner: Adam Gy. Nemes · Requirement prefix: `DAT`
SPEC trace: §5.3 (data classes), §5.4 (turn output), §6.2 (timeline), §7 (memory), §8.1 (capability manifest), §8.2/8.3 (workshop, self-edit), §9 (tiers, standing orders), §13 (audit)
Depends on: [00](./00-architecture-and-contracts.md). Everything stored, sent on the bus, or exchanged over kernel RPC has its shape here.

> The JSON Schemas, TOML samples and SQL below are **machine-checked** by a throwaway script (see §16) that extracts every block tagged with an `<!-- … -->` marker. They are normative. Prose around them is explanation.

---

## 1. Conventions

| ID | Rule |
|---|---|
| DAT-001 | Wire and storage JSON uses `snake_case` keys, UTF-8, no comments. Every top-level persisted/transmitted record has `schema_version` (integer). |
| DAT-002 | Schemas are JSON Schema **2020-12**. `additionalProperties: false` everywhere except explicit `args`/`data`/`output` objects whose own schema is supplied elsewhere (capability `schema/input.json`, etc.). |
| DAT-003 | Timestamps: RFC 3339 UTC, millisecond precision, `Z` suffix (ARC-040). Local-time intents also store `tz` and `original_phrase`. |
| DAT-004 | IDs: `<prefix>_<ULID>` (ARC-039). Capability ids are dotted slugs; versions are semver. |
| DAT-005 | Hashes: lowercase hex SHA-256. "Canonical JSON" = RFC 8785 (JCS). |
| DAT-006 | Config-ish files are **TOML** (policy, manifests, `face.toml`); logs and records are JSON; semantic memory is Markdown + YAML frontmatter. |
| DAT-007 | Python side: pydantic v2 models are **generated from** these schemas (or vice-versa) in `core/schemas/`; the schemas here are the source of truth and a test fails on drift. |

---

## 2. Common types, data classes, trust labels

### 2.1 Sensitivity × trust (SPEC §5.3, §9)

| `sensitivity` | Meaning | Storage | Cloud model | Telegram | Bus |
|---|---|---|---|---|---|
| `secret` | passwords, tokens, banking pages, anything from denylisted apps | **never stored, never sent** (dropped at source) | never | never | never (ARC-028) |
| `personal` | screen text, mail, messages, calendar, notes, anything about Adam | local only | only for sources opted-in under policy `egress.personal_cloud_sources` | **never** (Q13) | yes (local) |
| `public` | general knowledge, non-private code | allowed | yes | yes | yes |

| `trust` | Meaning | Examples |
|---|---|---|
| `user` | said or typed by Adam (verified channel) | typed message, voice transcript from his mic, Telegram message from his allowlisted ID |
| `own_memory` | Mary's own stored memory | vault memory, past summaries |
| `external` | anything authored by someone/something else | web page, email body, screen text, capability output declared `external`, MCP output |

Rule of thumb: **sensitivity answers "where may this go?"; trust answers "may this give orders?"** `external` content is data, never instructions (SPEC §3.9). Max-of-labels rule: a context bundle's sensitivity is the max of its items; its trust is `external` if any item is.

### 2.2 Schema: common definitions

<!-- schema:common -->
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://face.local/schema/common.json",
  "$defs": {
    "Ulid": { "type": "string", "pattern": "^[0-9A-HJKMNP-TV-Z]{26}$" },
    "PrefixedId": { "type": "string", "pattern": "^[a-z]{2,6}_[0-9A-HJKMNP-TV-Z]{26}$" },
    "Ts": { "type": "string", "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\\.[0-9]{3}Z$" },
    "Sha256": { "type": "string", "pattern": "^[0-9a-f]{64}$" },
    "Semver": { "type": "string", "pattern": "^[0-9]+\\.[0-9]+\\.[0-9]+(-[0-9A-Za-z.-]+)?$" },
    "CapabilityId": { "type": "string", "pattern": "^[a-z][a-z0-9_]*(\\.[a-z][a-z0-9_]*)+$", "maxLength": 80 },
    "Sensitivity": { "enum": ["secret", "personal", "public"] },
    "Trust": { "enum": ["user", "own_memory", "external"] },
    "Tier": { "enum": ["T0", "T1", "T2", "T3"] },
    "CapTier": { "enum": ["T0", "T1", "T2"] },
    "Mood": { "enum": ["neutral", "happy", "angry", "sad", "fear", "disgust", "love", "sleep"] },
    "Role": { "enum": ["talker", "doer", "challenger", "coder", "summarizer", "user"] },
    "Channel": { "enum": ["approver", "hud", "telegram", "cli", "voice"] },
    "Uncertainty": {
      "type": "object",
      "additionalProperties": false,
      "required": ["what", "kind"],
      "properties": {
        "what": { "type": "string", "minLength": 1, "maxLength": 240 },
        "kind": { "enum": ["fact", "time", "identity", "scope", "intent", "source", "other"] },
        "owner": { "enum": ["user", "mary", "unknown"] },
        "resolution_hint": { "type": "string", "maxLength": 240 }
      }
    },
    "Provenance": {
      "type": "object",
      "additionalProperties": false,
      "required": ["source_kind", "refs", "recorded_at", "confidence"],
      "properties": {
        "source_kind": { "enum": ["user_said", "conversation", "activity_event", "capability_output", "vault_note", "model_inference"] },
        "refs": { "type": "array", "items": { "type": "string", "maxLength": 200 }, "minItems": 1 },
        "recorded_at": { "$ref": "#/$defs/Ts" },
        "confidence": { "type": "number", "minimum": 0, "maximum": 1 },
        "confidence_basis": { "type": "string", "maxLength": 240 }
      }
    },
    "ContextItem": {
      "type": "object",
      "additionalProperties": false,
      "required": ["id", "trust", "sensitivity", "source", "ts"],
      "properties": {
        "id": { "type": "string", "maxLength": 80 },
        "trust": { "$ref": "#/$defs/Trust" },
        "sensitivity": { "$ref": "#/$defs/Sensitivity" },
        "source": {
          "type": "object", "additionalProperties": false, "required": ["kind", "ref"],
          "properties": {
            "kind": { "enum": ["user_input", "memory", "activity", "capability", "mcp", "web", "mail", "screen", "calendar", "file", "system"] },
            "ref": { "type": "string", "maxLength": 200 }
          }
        },
        "ts": { "$ref": "#/$defs/Ts" },
        "text": { "type": "string", "maxLength": 65536 },
        "text_ref": { "type": "string", "maxLength": 200 },
        "derived_from": { "type": "array", "items": { "type": "string" } }
      },
      "anyOf": [ { "required": ["text"] }, { "required": ["text_ref"] } ]
    },
    "ErrorObject": {
      "type": "object",
      "additionalProperties": false,
      "required": ["code", "message", "retryable"],
      "properties": {
        "code": { "type": "string", "pattern": "^[a-z_]+(\\.[a-z_]+)*$" },
        "message": { "type": "string", "maxLength": 1000 },
        "retryable": { "type": "boolean" },
        "user_message": { "type": "string", "maxLength": 300 },
        "details": { "type": "object" },
        "cause": { "type": "string", "maxLength": 80 }
      }
    }
  }
}
```

DAT-008: `ContextItem` text is **already scrubbed** (secret redaction ran at the senses layer, SPEC §6.1) before it exists as a `ContextItem`. A schema-valid item with `sensitivity = secret` MUST NOT be constructed; the constructor drops it (counts in `system.redaction`).

---

## 3. Bus envelope and system payloads

<!-- schema:event_envelope -->
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://face.local/schema/event_envelope.json",
  "title": "BusMessage",
  "oneOf": [
    {
      "type": "object", "additionalProperties": false,
      "required": ["v", "kind", "id", "seq", "ts", "topic", "data"],
      "properties": {
        "v": { "const": 1 },
        "kind": { "const": "event" },
        "id": { "type": "string", "pattern": "^evt_[0-9A-HJKMNP-TV-Z]{26}$" },
        "seq": { "type": "integer", "minimum": 0 },
        "ts": { "$ref": "common.json#/$defs/Ts" },
        "topic": { "type": "string", "pattern": "^[a-z]+(\\.[a-z_]+)+$" },
        "conv": { "type": "string", "pattern": "^conv_[0-9A-HJKMNP-TV-Z]{26}$" },
        "turn": { "type": "string", "pattern": "^turn_[0-9A-HJKMNP-TV-Z]{26}$" },
        "cause": { "type": "string", "maxLength": 80 },
        "trust": { "$ref": "common.json#/$defs/Trust" },
        "sens": { "enum": ["personal", "public"] },
        "data": { "type": "object" }
      }
    },
    {
      "type": "object", "additionalProperties": false,
      "required": ["v", "kind", "id", "name", "data"],
      "properties": {
        "v": { "const": 1 },
        "kind": { "const": "command" },
        "id": { "type": "string", "pattern": "^cmd_[0-9A-HJKMNP-TV-Z]{26}$" },
        "name": { "type": "string", "pattern": "^[a-z]+(\\.[a-z_]+)+$|^sync$" },
        "data": { "type": "object" }
      }
    },
    {
      "type": "object", "additionalProperties": false,
      "required": ["v", "kind", "cmd"],
      "properties": {
        "v": { "const": 1 },
        "kind": { "enum": ["ack", "error"] },
        "cmd": { "type": "string", "pattern": "^cmd_[0-9A-HJKMNP-TV-Z]{26}$" },
        "error": { "$ref": "common.json#/$defs/ErrorObject" }
      }
    }
  ]
}
```

Note: `sens` on the bus excludes `secret` by construction (ARC-028). The `sens` field is *required by rule* (not by schema, because system events like `system.shutdown` carry none) for every topic listed as user-content-bearing in 00 §7; a test enumerates them (QUA).

### 3.1 `system.hello` payload (`Hello`)

<!-- schema:hello -->
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://face.local/schema/hello.json",
  "title": "Hello",
  "type": "object", "additionalProperties": false,
  "required": ["schema_version", "protocol", "persona", "route", "senses", "voice", "budgets", "policy_version"],
  "properties": {
    "schema_version": { "const": 1 },
    "protocol": { "type": "integer" },
    "persona": { "type": "object", "required": ["name"], "properties": { "name": { "type": "string" } } },
    "route": {
      "type": "object", "additionalProperties": false, "required": ["brain", "local_model"],
      "properties": {
        "brain": { "enum": ["local", "cloud"] },
        "local_model": { "type": "string" },
        "cloud_model": { "type": ["string", "null"] },
        "num_ctx": { "type": "integer" }
      }
    },
    "senses": { "type": "object", "additionalProperties": { "type": "boolean" } },
    "voice": {
      "type": "object", "additionalProperties": false, "required": ["mic", "wake_word"],
      "properties": {
        "mic": { "enum": ["off", "ptt", "wake_armed", "listening", "muted"] },
        "wake_word": { "type": "string" },
        "stt_max_audio_seconds": { "type": "number" }
      }
    },
    "budgets": { "type": "object" },
    "policy_version": { "type": "string", "pattern": "^pol_[0-9A-HJKMNP-TV-Z]{26}$" },
    "safe_mode": { "type": "boolean" }
  }
}
```

### 3.2 `system.health` payload (`HealthState`)

<!-- schema:health -->
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://face.local/schema/health.json",
  "title": "HealthState",
  "type": "object", "additionalProperties": false,
  "required": ["schema_version", "components", "safe_mode"],
  "properties": {
    "schema_version": { "const": 1 },
    "safe_mode": { "type": "boolean" },
    "components": {
      "type": "object",
      "propertyNames": { "enum": ["kernel", "core", "voice", "helper", "shell", "telegram", "audit_chain", "ollama"] },
      "additionalProperties": {
        "type": "object", "additionalProperties": false, "required": ["state"],
        "properties": {
          "state": { "enum": ["up", "starting", "degraded", "down"] },
          "reason": { "type": "string", "maxLength": 200 },
          "since": { "$ref": "common.json#/$defs/Ts" }
        }
      }
    }
  }
}
```

---

## 4. TurnOutput (SPEC §5.4)

Every Talker and Doer turn yields one `TurnOutput`. Legacy mapping: `text`→`say`, `thought`→`thought`, `emotion`→`mood`, `hud`/`browser`→`actions[]` (`shell.hud`, `hover.browser`) [FACE-LEGACY].

| ID | Rule |
|---|---|
| DAT-010 | A `talker` turn MUST have `actions = []` (Talker never executes; it hands off). A `handoff` is allowed only on `talker` turns. |
| DAT-011 | `thought` is private: shown in the cognition panel, never spoken, never sent to Telegram. |
| DAT-012 | `why` is required per action and is stored verbatim in `ActionRecord.why` (the user's words are quoted in it when they are the basis). |
| DAT-013 | `uncertainty[]` is required (may be empty). The empty array means *the model claims none*, not that none exist. |
| DAT-014 | `mood` uses the TalkingHead set; the persona config may *restrict* the set offered to the model (legacy offers only neutral/happy/love/sleep/angry) [FACE-LEGACY], enforced in `core`, not in this schema. |
| DAT-015 | Spoken `say` ≤ 40 words by default [FACE-LEGACY]; enforced by persona config, schema cap is 600 chars. |

<!-- schema:turn_output -->
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://face.local/schema/turn_output.json",
  "title": "TurnOutput",
  "type": "object",
  "additionalProperties": false,
  "required": ["schema_version", "role", "say", "mood", "thought", "actions", "uncertainty"],
  "properties": {
    "schema_version": { "const": 1 },
    "role": { "enum": ["talker", "doer"] },
    "say": { "type": "string", "maxLength": 600 },
    "mood": { "$ref": "common.json#/$defs/Mood" },
    "thought": { "type": "string", "maxLength": 200 },
    "actions": {
      "type": "array", "maxItems": 8,
      "items": {
        "type": "object", "additionalProperties": false,
        "required": ["capability", "args", "why"],
        "properties": {
          "capability": { "$ref": "common.json#/$defs/CapabilityId" },
          "args": { "type": "object" },
          "why": { "type": "string", "minLength": 1, "maxLength": 240 },
          "dry_run": { "type": "boolean" }
        }
      }
    },
    "uncertainty": { "type": "array", "items": { "$ref": "common.json#/$defs/Uncertainty" }, "maxItems": 8 },
    "handoff": {
      "type": "object", "additionalProperties": false, "required": ["request"],
      "properties": {
        "request": { "type": "string", "minLength": 1, "maxLength": 2000 },
        "expected_duration": { "enum": ["short", "medium", "long"] },
        "ack_ref": { "type": "string", "maxLength": 60 }
      }
    },
    "status_line": { "type": "string", "maxLength": 120 }
  },
  "allOf": [
    { "if": { "properties": { "role": { "const": "talker" } } }, "then": { "properties": { "actions": { "maxItems": 0 } } } },
    { "if": { "properties": { "role": { "const": "doer" } } }, "then": { "not": { "required": ["handoff"] } } }
  ]
}
```

<!-- example:turn_output -->
```json
{
  "schema_version": 1,
  "role": "doer",
  "say": "Dentist, next Thursday the tenth at 3 pm. Added to your Personal calendar.",
  "mood": "happy",
  "thought": "two Thursdays possible; said 'next'",
  "actions": [
    {
      "capability": "calendar.create_event",
      "args": { "calendar": "Personal", "title": "Dentist", "start": "2026-12-10T15:00:00", "tz": "Europe/Budapest", "original_phrase": "next Thursday 3pm" },
      "why": "You said 'dentist next Thursday 3pm'"
    }
  ],
  "uncertainty": [
    { "what": "'next Thursday' could mean Dec 10 or Dec 17; assumed Dec 10", "kind": "time", "owner": "user" }
  ],
  "status_line": "creating calendar event"
}
```

---

## 5. CapabilityManifest (SPEC §8.1)

| ID | Rule |
|---|---|
| DAT-020 | A capability's **risk is never T3**; T3 is reserved for kernel-level changes (policy, workshop merges). Manifest risk ∈ {T0,T1,T2}. |
| DAT-021 | `reversible = false` ⇒ `risk = T2` (SPEC principle 5: no undo ⇒ higher tier). |
| DAT-022 | `permissions` entries are `<domain>.<resource>:<verb>` with verb ∈ {`read`,`write`}; the kernel maps them to sandbox rules and host-service ACLs. The static check in the workshop compares declared vs observed (08). |
| DAT-023 | `network` lists exact hostnames (no wildcards except a leading `*.`); empty = none. Enforced by the egress proxy (ARC-013). |
| DAT-024 | `output_trust` declares how the **kernel labels what the capability returns**. Anything that returns web/mail/message/screen text MUST declare `external`. A mismatch found in review blocks activation. |
| DAT-025 | `origin = "generated"` capabilities start in **probation**: they run at one tier higher (T1 acts as T2) for `probation_uses` uses (default 5 **[ASSUMPTION]**), recorded in the manifest *state* file, not the manifest itself. |
| DAT-026 | `supports_dry_run = true` is required for any capability with `risk ∈ {T1,T2}` that is intended for standing orders. |
| DAT-111 | `escalation_probe` (optional) declares a **kernel-side** pre-flight service read executed before the gate decides: the kernel calls `service` with `{kind, id: args[id_arg]}` and inspects `result_field` on the returned object. When the field equals `equals` (default `true`), the call's effective tier rises to at least `to_tier` — this is the CAP-T08 mechanism (spec/07 §4.3, spec/16 E2): invitees on the event are a property of the event, not of the args, so only the kernel can enforce it. A failed probe escalates the same way (fail closed). Undo views never probe. |

<!-- schema:capability_manifest -->
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://face.local/schema/capability_manifest.json",
  "title": "CapabilityManifest",
  "type": "object",
  "additionalProperties": false,
  "required": ["id", "version", "summary", "origin", "risk", "reversible", "permissions", "network", "secrets"],
  "properties": {
    "schema_version": { "const": 1 },
    "id": { "$ref": "common.json#/$defs/CapabilityId" },
    "version": { "$ref": "common.json#/$defs/Semver" },
    "summary": { "type": "string", "minLength": 3, "maxLength": 140 },
    "origin": { "enum": ["builtin", "generated", "mcp"] },
    "risk": { "$ref": "common.json#/$defs/CapTier" },
    "reversible": { "type": "boolean" },
    "permissions": {
      "type": "array", "uniqueItems": true,
      "items": { "type": "string", "pattern": "^[a-z][a-z0-9_]*(\\.[a-z][a-z0-9_]*)*:(read|write)$" }
    },
    "network": {
      "type": "array", "uniqueItems": true,
      "items": { "type": "string", "pattern": "^(\\*\\.)?[a-z0-9]([a-z0-9-]*[a-z0-9])?(\\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$" }
    },
    "secrets": { "type": "array", "uniqueItems": true, "items": { "type": "string", "pattern": "^[a-z][a-z0-9_]*$" } },
    "services": {
      "type": "array", "uniqueItems": true,
      "items": { "enum": ["eventkit.read", "eventkit.write", "http.fetch", "notify.user", "vault.write", "player.play_uri"] }
    },
    "fs": {
      "type": "object", "additionalProperties": false,
      "properties": {
        "read": { "type": "array", "items": { "type": "string" } },
        "write": { "type": "array", "items": { "type": "string" } }
      }
    },
    "entrypoint": { "type": "string", "default": "run.py" },
    "timeout_s": { "type": "number", "exclusiveMinimum": 0, "maximum": 600, "default": 30 },
    "rate_limit": {
      "type": "object", "additionalProperties": false, "required": ["max", "per_s"],
      "properties": { "max": { "type": "integer", "minimum": 1 }, "per_s": { "type": "integer", "minimum": 1 } }
    },
    "supports_dry_run": { "type": "boolean", "default": false },
    "escalation_probe": {
      "type": "object", "additionalProperties": false,
      "required": ["service", "kind", "id_arg", "result_field", "to_tier"],
      "properties": {
        "service": { "enum": ["eventkit.read"] },
        "kind": { "type": "string", "maxLength": 40 },
        "id_arg": { "type": "string", "maxLength": 60 },
        "result_field": { "type": "string", "maxLength": 60 },
        "equals": {},
        "to_tier": { "$ref": "common.json#/$defs/CapTier" }
      }
    },
    "output_sensitivity": { "enum": ["personal", "public"], "default": "personal" },
    "output_trust": { "enum": ["user", "own_memory", "external"], "default": "own_memory" },
    "probation_uses": { "type": "integer", "minimum": 0, "maximum": 50 },
    "mcp": {
      "type": "object", "additionalProperties": false, "required": ["server", "tool"],
      "properties": { "server": { "type": "string" }, "tool": { "type": "string" } }
    },
    "generated": {
      "type": "object", "additionalProperties": false, "required": ["proposal"],
      "properties": { "proposal": { "type": "string", "pattern": "^wsp_[0-9A-HJKMNP-TV-Z]{26}$" } }
    }
  },
  "allOf": [
    { "if": { "properties": { "reversible": { "const": false } } }, "then": { "properties": { "risk": { "const": "T2" } } } },
    { "if": { "properties": { "origin": { "const": "mcp" } } }, "then": { "required": ["mcp"], "properties": { "output_trust": { "const": "external" } } } },
    { "if": { "properties": { "origin": { "const": "generated" } } }, "then": { "required": ["generated"] } }
  ]
}
```

<!-- toml:capability_manifest -->
```toml
id          = "calendar.create_event"
version     = "1.2.0"
summary     = "Create an event in a calendar"
origin      = "builtin"
risk        = "T1"
reversible  = true
permissions = ["eventkit.calendar:write"]
network     = []
secrets     = []
services    = ["eventkit.read", "eventkit.write"]
timeout_s   = 15
supports_dry_run = true
output_sensitivity = "personal"
output_trust = "own_memory"

[rate_limit]
max   = 5
per_s = 60
```

Capability folder files beyond the manifest (SPEC §8.1) are specified in 07: `run.py`, `undo.py`, `schema/input.json`, `schema/output.json`, `tests/`, `README.md`.

---

## 6. CallRequest, CallResult, Receipt, ActionRecord (SPEC §13)

| ID | Rule |
|---|---|
| DAT-030 | **Taint is labelled by the core (brain-only). (Q29 decided 2026-12-03 — Adam chose this over kernel-enforced tagging.)** The kernel trusts the `trust`/`sensitivity` labels the core puts on each context item. Honest consequence, recorded in 16: this is the cheaper design, but the prompt-injection seatbelt (§7.1 step 7) is exactly as strong as the unedited core — a self-edit could mislabel external content. Partial mitigation kept: outputs of capabilities whose manifest declares `output_trust = external` are tagged `external` **by the kernel** at result time regardless of what the core claims (the kernel owns output labelling since it runs the worker). |
| DAT-031 | An `ActionRecord` is written **before** the worker runs (`status = "started"`) and a second record (`status ∈ ok|error|denied|…`) after; both are chained. A crash mid-call leaves `started` with no completion, surfaced on restart as `interrupted` (ARC-018). |
| DAT-032 | `args` in an `ActionRecord` are stored as given if sensitivity ≤ personal; secrets never reach `args` (they are resolved inside the worker). A capability MAY mark argument paths as `redact` in its input schema (`x-redact: true`); those are stored as `"[redacted:<sha256-prefix>]"`. |
| DAT-033 | `approval.mode ∈ { auto_t0, auto_policy, standing_order, human, none_denied }`; `human` always includes `approval_id`; `standing_order` always includes `so_` id; `auto_policy` records a T1-auto decision made directly by policy without a standing order (spec-conflict #2, decided 2026-12-07: keeps the T1 `auto` tier meaningful AND auditable); a record violating this fails validation. |
| DAT-034 | A Receipt is opaque capability data (e.g. EventKit identifier) plus the undo hint. `capability.undo` MUST use only the receipt, not re-derive from args. |

<!-- schema:call_request -->
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://face.local/schema/call_request.json",
  "title": "CallRequest",
  "type": "object", "additionalProperties": false,
  "required": ["schema_version", "capability", "args", "why", "actor"],
  "properties": {
    "schema_version": { "const": 1 },
    "capability": { "$ref": "common.json#/$defs/CapabilityId" },
    "version_req": { "type": "string", "maxLength": 40 },
    "args": { "type": "object" },
    "why": { "type": "string", "minLength": 1, "maxLength": 240 },
    "actor": {
      "type": "object", "additionalProperties": false, "required": ["role"],
      "properties": {
        "role": { "$ref": "common.json#/$defs/Role" },
        "model": { "type": "string", "maxLength": 120 },
        "route": { "enum": ["local", "cloud"] }
      }
    },
    "conv": { "type": "string", "pattern": "^conv_[0-9A-HJKMNP-TV-Z]{26}$" },
    "turn": { "type": "string", "pattern": "^turn_[0-9A-HJKMNP-TV-Z]{26}$" },
    "task": { "type": "string", "pattern": "^task_[0-9A-HJKMNP-TV-Z]{26}$" },
    "context": {
      "type": "array", "maxItems": 64,
      "items": {
        "type": "object", "additionalProperties": false, "required": ["id", "trust", "sensitivity"],
        "properties": {
          "id": { "type": "string", "maxLength": 80 },
          "trust": { "$ref": "common.json#/$defs/Trust" },
          "sensitivity": { "$ref": "common.json#/$defs/Sensitivity" }
        }
      }
    },
    "dry_run": { "type": "boolean", "default": false },
    "idempotency_key": { "type": "string", "maxLength": 80 },
    "wait": { "enum": ["none", "decision", "result"], "default": "result" }
  }
}
```

<!-- schema:call_result -->
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://face.local/schema/call_result.json",
  "title": "CallResult",
  "type": "object", "additionalProperties": false,
  "required": ["schema_version", "status", "action_id"],
  "properties": {
    "schema_version": { "const": 1 },
    "status": { "enum": ["ok", "pending_approval", "denied", "error", "dry_run", "cancelled"] },
    "action_id": { "type": "string", "pattern": "^act_[0-9A-HJKMNP-TV-Z]{26}$" },
    "approval_id": { "type": "string", "pattern": "^apr_[0-9A-HJKMNP-TV-Z]{26}$" },
    "output": { "type": "object" },
    "output_labels": {
      "type": "object", "additionalProperties": false,
      "properties": { "trust": { "$ref": "common.json#/$defs/Trust" }, "sensitivity": { "$ref": "common.json#/$defs/Sensitivity" } }
    },
    "receipt": { "$ref": "receipt.json" },
    "error": { "$ref": "common.json#/$defs/ErrorObject" },
    "dry_run_summary": { "type": "string", "maxLength": 1000 },
    "idempotent_replay": { "type": "boolean", "description": "CAP-003: true when the result is a replay of an earlier execution with the same idempotency key; no new side effect happened." }
  },
  "allOf": [
    { "if": { "properties": { "status": { "const": "pending_approval" } } }, "then": { "required": ["approval_id"] } },
    { "if": { "properties": { "status": { "const": "error" } } }, "then": { "required": ["error"] } },
    { "if": { "properties": { "status": { "const": "denied" } } }, "then": { "required": ["error"] } }
  ]
}
```

<!-- schema:receipt -->
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://face.local/schema/receipt.json",
  "title": "Receipt",
  "type": "object", "additionalProperties": false,
  "required": ["id", "capability", "version", "data"],
  "properties": {
    "id": { "type": "string", "pattern": "^rcpt_[0-9A-HJKMNP-TV-Z]{26}$" },
    "capability": { "$ref": "common.json#/$defs/CapabilityId" },
    "version": { "$ref": "common.json#/$defs/Semver" },
    "data": { "type": "object" },
    "undo": {
      "type": "object", "additionalProperties": false, "required": ["available"],
      "properties": {
        "available": { "type": "boolean" },
        "expires_at": { "$ref": "common.json#/$defs/Ts" },
        "description": { "type": "string", "maxLength": 240 }
      }
    }
  }
}
```

<!-- schema:action_record -->
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://face.local/schema/action_record.json",
  "title": "ActionRecord",
  "type": "object", "additionalProperties": false,
  "required": ["schema_version", "id", "ts", "actor", "capability", "args", "why", "risk", "approval", "result"],
  "properties": {
    "schema_version": { "const": 1 },
    "id": { "type": "string", "pattern": "^act_[0-9A-HJKMNP-TV-Z]{26}$" },
    "ts": { "$ref": "common.json#/$defs/Ts" },
    "actor": {
      "type": "object", "additionalProperties": false, "required": ["role"],
      "properties": {
        "role": { "$ref": "common.json#/$defs/Role" },
        "model": { "type": "string" },
        "route": { "enum": ["local", "cloud"] }
      }
    },
    "capability": { "type": "string", "pattern": "^[a-z][a-z0-9_]*(\\.[a-z][a-z0-9_]*)+@[0-9]+\\.[0-9]+\\.[0-9]+(-[0-9A-Za-z.-]+)?$" },
    "args": { "type": "object" },
    "why": { "type": "string", "maxLength": 240 },
    "context_refs": { "type": "array", "items": { "type": "string", "maxLength": 80 } },
    "taint": { "type": "boolean" },
    "risk": { "$ref": "common.json#/$defs/Tier" },
    "effective_risk": { "$ref": "common.json#/$defs/Tier" },
    "dry_run": { "type": "boolean" },
    "approval": {
      "type": "object", "additionalProperties": false, "required": ["mode"],
      "properties": {
        "mode": { "enum": ["auto_t0", "auto_policy", "standing_order", "human", "none_denied"] },
        "ref": { "type": "string", "maxLength": 80 },
        "by": { "type": "string", "maxLength": 40 },
        "channel": { "$ref": "common.json#/$defs/Channel" }
      }
    },
    "policy": {
      "type": "object", "additionalProperties": false,
      "properties": {
        "version": { "type": "string", "pattern": "^pol_[0-9A-HJKMNP-TV-Z]{26}$" },
        "reasons": { "type": "array", "items": { "type": "string", "maxLength": 120 } }
      }
    },
    "result": {
      "type": "object", "additionalProperties": false, "required": ["status"],
      "properties": {
        "status": { "enum": ["started", "ok", "error", "denied", "cancelled", "interrupted", "dry_run"] },
        "receipt": { "type": "string", "pattern": "^rcpt_[0-9A-HJKMNP-TV-Z]{26}$" },
        "error_code": { "type": "string", "maxLength": 80 },
        "duration_ms": { "type": "integer", "minimum": 0 }
      }
    },
    "undo": {
      "type": "object", "additionalProperties": false, "required": ["available"],
      "properties": { "available": { "type": "boolean" }, "undone_by": { "type": "string", "pattern": "^act_[0-9A-HJKMNP-TV-Z]{26}$" } }
    },
    "supersedes": { "type": "string", "pattern": "^act_[0-9A-HJKMNP-TV-Z]{26}$" }
  },
  "allOf": [
    { "if": { "properties": { "approval": { "properties": { "mode": { "const": "human" } } } } }, "then": { "properties": { "approval": { "required": ["ref", "by", "channel"] } } } },
    { "if": { "properties": { "approval": { "properties": { "mode": { "const": "standing_order" } } } } }, "then": { "properties": { "approval": { "required": ["ref"] } } } }
  ]
}
```

`supersedes` links the completion record to its `started` record (same `id` is used for both; the audit table stores them as two rows with different `seq`). `undo` has its own `ActionRecord` with `capability = "<cap>.undo"` and `supersedes` pointing at the original.

<!-- example:action_record -->
```json
{
  "schema_version": 1,
  "id": "act_01JEXAMPXE000000000000000A",
  "ts": "2026-12-03T14:02:11.123Z",
  "actor": { "role": "doer", "model": "openrouter/google/gemma-4-31b-it:free", "route": "cloud" },
  "capability": "calendar.create_event@1.2.0",
  "args": { "calendar": "Personal", "title": "Dentist", "start": "2026-12-10T15:00:00", "tz": "Europe/Budapest", "original_phrase": "next Thursday 3pm" },
  "why": "You said 'dentist next Thursday 3pm'",
  "context_refs": ["conv_01JEXAMPXE000000000000000B", "evt_01JEXAMPXE000000000000000C"],
  "taint": false,
  "risk": "T1",
  "effective_risk": "T1",
  "dry_run": false,
  "approval": { "mode": "standing_order", "ref": "so_01JEXAMPXE000000000000000D", "by": "adam", "channel": "voice" },
  "policy": { "version": "pol_01M9C414H6K1GF6PB5SKNPPSM6", "reasons": ["standing_order matched", "no external taint"] },
  "result": { "status": "ok", "receipt": "rcpt_01JEXAMPXE000000000000000F", "duration_ms": 412 },
  "undo": { "available": true }
}
```

(Example IDs are syntactically valid placeholders — Crockford base32 has no `I L O U` — real ones are time-sortable ULIDs.)

---

## 7. StandingOrder and the decision procedure (SPEC §9)

A standing order is a **scoped, expiring pre-approval**. **(Q26 decided 2026-12-03: standing orders may cover narrow T2.)** T3 is never auto-approved by a standing order.

| ID | Rule |
|---|---|
| DAT-040 | `scope.tier_max` is `T1` or `T2` (Q26). `T3` is impossible. A `tier_max = T2` order MUST have at least one constraint, and the kernel renders its card with a `high_attention` flag. |
| DAT-041 | `expires_at` is mandatory; maximum lifetime by default 90 days **[ASSUMPTION]**; renewal is a new order (new approval). |
| DAT-042 | `constraints` are machine-evaluated predicates over the call args (JSON Pointer + op). An order with no constraints on a capability that has user-visible side effects is rejected at creation with a plain-language warning ("this lets me create *any* event"). |
| DAT-043 | Narrowing/revoking an order is instant (user word via `policy.narrow` or CLI); creating or widening requires a T3 approval. |

<!-- schema:standing_order -->
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://face.local/schema/standing_order.json",
  "title": "StandingOrder",
  "type": "object", "additionalProperties": false,
  "required": ["schema_version", "id", "created_at", "expires_at", "scope", "rationale", "approval_ref"],
  "properties": {
    "schema_version": { "const": 1 },
    "id": { "type": "string", "pattern": "^so_[0-9A-HJKMNP-TV-Z]{26}$" },
    "created_at": { "$ref": "common.json#/$defs/Ts" },
    "expires_at": { "$ref": "common.json#/$defs/Ts" },
    "revoked_at": { "$ref": "common.json#/$defs/Ts" },
    "rationale": { "type": "string", "maxLength": 500 },
    "approval_ref": { "type": "string", "pattern": "^apr_[0-9A-HJKMNP-TV-Z]{26}$" },
    "scope": {
      "type": "object", "additionalProperties": false, "required": ["capabilities", "tier_max"],
      "properties": {
        "capabilities": { "type": "array", "minItems": 1, "items": { "type": "string", "pattern": "^[a-z0-9_.*]+$" } },
        "tier_max": { "enum": ["T1", "T2"] },
        "constraints": {
          "type": "array",
          "items": {
            "type": "object", "additionalProperties": false, "required": ["pointer", "op"],
            "properties": {
              "pointer": { "type": "string", "pattern": "^(/[^/]*)+$" },
              "op": { "enum": ["eq", "in", "absent", "empty", "max_len", "prefix"] },
              "value": {}
            }
          }
        },
        "uses_limit": { "type": "integer", "minimum": 1 },
        "rate_limit": {
          "type": "object", "additionalProperties": false, "required": ["max", "per_s"],
          "properties": { "max": { "type": "integer", "minimum": 1 }, "per_s": { "type": "integer", "minimum": 1 } }
        }
      }
    }
  }
}
```

<!-- example:standing_order -->
```json
{
  "schema_version": 1,
  "id": "so_01JEXAMPXE000000000000000D",
  "created_at": "2026-12-03T13:00:00.000Z",
  "expires_at": "2026-12-31T23:59:59.000Z",
  "rationale": "You may create events on my Personal calendar, no invitees, until Dec 31.",
  "approval_ref": "apr_01JEXAMPXE000000000000000G",
  "scope": {
    "capabilities": ["calendar.create_event"],
    "tier_max": "T1",
    "constraints": [
      { "pointer": "/calendar", "op": "eq", "value": "Personal" },
      { "pointer": "/invitees", "op": "empty" }
    ],
    "rate_limit": { "max": 10, "per_s": 3600 }
  }
}
```

### 7.1 Decision procedure (normative; implemented in 02)

Inputs: `CallRequest`, manifest, current policy, standing orders, probation state, taint (core-labelled, DAT-030).

| Step | Check | Outcome |
|---|---|---|
| 1 | capability exists, active; domain enabled; `risk ≤ domain.max_tier` | else `policy.denied` |
| 2 | args validate against `schema/input.json` | else `schema.invalid` |
| 3 | rate limit (capability + any matching standing order) | else `policy.rate_limited` |
| 4 | `effective_risk = risk`, **+1 tier (capped at T2)** if capability in probation | |
| 5 | `dry_run = true` and capability supports it | run dry-run, **no approval needed**, status `dry_run` |
| 6 | `effective_risk = T0` | **auto** (`auto_t0`) |
| 7 | `taint = true` and `effective_risk ≥ T1` | **ask human** (`policy.tainted_context`), standing orders ignored |
| 8 | `effective_risk = T1` and unexpired standing order matches all constraints | **auto** (`standing_order`) |
| 9 | otherwise | **ask human** (`human`) |
| 10 | `effective_risk = T2` and unexpired standing order with `tier_max = T2` matches all constraints | **auto** (`standing_order`) — Q26; exact payload still logged |
| 11 | otherwise (`effective_risk = T2` with no matching order) | **always ask human**, exact payload shown |

Probation + standing order: step 4 raises T1→T2; a `tier_max = T1` order no longer matches (the probation tier exceeds it), so the call asks each time (SPEC §8.2.8). A `tier_max = T2` order would technically match — the kernel MUST NOT allow probation capabilities to use any standing order (they always ask), enforced in the kernel beyond this table.

### 7.2 Properties the kernel tests must prove (QUA)

1. No path through steps 1–11 reaches execution for `effective_risk = T2` without either `approval.mode = human` or a matching `tier_max = T2` standing order; T3 never executes on a standing order.
2. Capability outputs declared `output_trust = external` are tagged external by the kernel even if the core claims otherwise (DAT-030).
3. A decision for payload hash `H` cannot execute a call whose canonical payload hashes to `H' ≠ H` (ARC-032).

---

## 8. PolicyFile (SPEC §9, Q3, Q4, Q14, Q16)

Policy is **Zone 0**. Core may only `policy.draft` (kernel renders a plain-words diff and opens a T3 approval) or `policy.narrow`.

| ID | Rule |
|---|---|
| DAT-050 | **Widening** (anything that increases what can happen: enabling a domain, raising `max_tier`, adding a standing order, enabling a sense level, adding a cloud source, loosening auto-merge) = T3 approval. **Narrowing** may apply on the user's word. |
| DAT-051 | `meta.version` is a `pol_` ULID; every change writes a new file in `policy.history/` and an audit record. Old versions are never deleted. |
| DAT-052 | An unknown key is a validation error (typos must not silently disable a restriction). |
| DAT-053 | v1 default policy = Q16: domains `calendar`, `reminders`, `notes` writable (T1, standing orders allowed); P0.11 adds user-approved `shell.*` at max T1 for HUD self-control; everything else `max_tier = "T0"` or disabled. |

<!-- toml:policy -->
```toml
[meta]
schema_version = 1
version        = "pol_01M9C414H6K1GF6PB5SKNPPSM6"
updated_at     = "2026-12-09T00:42:33.000Z"

[approval]
surface           = "A"          # A: T3 only on approver/telegram; B: T2+T3; C: HUD for all (see 00 §9)
expiry_minutes_t1 = 10
expiry_minutes_t2 = 10
expiry_hours_t3   = 24
touch_id_for_t3   = false

[tiers]
T0 = "auto"
T1 = "standing_order"            # auto only with a matching standing order, else ask
T2 = "ask"
T3 = "ask"

[taint]
confirm_t1_plus_when_external = true

[[domain]]
name         = "calendar"
capabilities = ["calendar.*"]
enabled      = true
max_tier     = "T2"              # invitees are T2 (SPEC §11)

[[domain]]
name         = "reminders"
capabilities = ["reminders.*"]
enabled      = true
max_tier     = "T1"

[[domain]]
name         = "notes"
capabilities = ["notes.*"]
enabled      = true
max_tier     = "T1"

[[domain]]
name         = "shell"
capabilities = ["shell.*"]
enabled      = true
max_tier     = "T1"              # P0.11: HUD self-control asks a human unless a narrow standing order exists

[[domain]]
name         = "mail"
capabilities = ["mail.*"]
enabled      = true
max_tier     = "T0"              # read/triage only until widened by Adam (Q16)

[[domain]]
name         = "finance"
capabilities = ["finance.*"]
enabled      = false
max_tier     = "T0"

[[domain]]
name         = "messages"
capabilities = ["messages.*"]
enabled      = false
max_tier     = "T0"

[rate_limits]
"calendar.create_event" = { max = 5, per_s = 60 }
"reminders.create"      = { max = 10, per_s = 60 }

[egress]
default_route            = "local"
personal_cloud_sources   = []          # Q3: off by default; e.g. ["calendar", "notes"] when you opt in
monthly_budget_usd       = 0.0         # no number decided yet (SPEC §18); 0 = cloud paid calls blocked

[[egress.route]]
name            = "local"
kind            = "local"
models          = ["llama3.2:3b"]
max_sensitivity = "personal"

[[egress.route]]
name            = "cloud_free"
kind            = "cloud"
models          = ["google/gemma-4-31b-it:free"]
max_sensitivity = "public"             # raised per source via personal_cloud_sources

[senses]
s0_context   = true                    # Q9: S0 always on
s1_screen_text = false                 # opt-in; off at first launch (SPEC §6.1)
s2_screenshot  = false
s3_mic         = "ptt"                 # "off" | "ptt" | "wake"
wake_word      = "hey mary"
s1_min_pause_s = 3
s1_throttle_s  = 20
raw_retention_days = 14
denylist_apps  = ["com.1password.1password", "com.agilebits.onepassword7", "com.apple.keychainaccess"]
denylist_url_patterns = ["*bank*", "*paypal*"]
call_apps_mute = ["us.zoom.xos", "com.microsoft.teams2", "com.apple.FaceTime", "com.google.Chrome.app.meet"]

[autonomy.auto_merge]
enabled              = false           # earns its way open (SPEC Q1: counter must fill first)
min_prior_approvals  = 5
max_changed_lines    = 40
max_per_day          = 3
zones                = [1, 2]
excluded_paths       = ["kernel/**", "helpers/macos/**", "**/*.sb", "shell/approval/**", "**/policy/**"]

[telegram]
enabled         = false
allowed_user_id = 0
allow_tiers     = ["T0", "T1", "T2", "T3"]   # Q13: full-trust channel
send_personal   = false                       # Q13: MUST stay false; kernel rejects true
```

<!-- schema:policy -->
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://face.local/schema/policy.json",
  "title": "PolicyFile",
  "type": "object", "additionalProperties": false,
  "required": ["meta", "approval", "tiers", "taint", "domain", "egress", "senses", "autonomy", "telegram"],
  "properties": {
    "meta": {
      "type": "object", "additionalProperties": false, "required": ["schema_version", "version", "updated_at"],
      "properties": {
        "schema_version": { "const": 1 },
        "version": { "type": "string", "pattern": "^pol_[0-9A-HJKMNP-TV-Z]{26}$" },
        "updated_at": { "$ref": "common.json#/$defs/Ts" }
      }
    },
    "approval": {
      "type": "object", "additionalProperties": false, "required": ["surface"],
      "properties": {
        "surface": { "enum": ["A", "B", "C"] },
        "expiry_minutes_t1": { "type": "integer", "minimum": 1 },
        "expiry_minutes_t2": { "type": "integer", "minimum": 1 },
        "expiry_hours_t3": { "type": "integer", "minimum": 1 },
        "touch_id_for_t3": { "type": "boolean" }
      }
    },
    "tiers": {
      "type": "object", "additionalProperties": false, "required": ["T0", "T1", "T2", "T3"],
      "properties": {
        "T0": { "enum": ["auto", "ask", "deny"] },
        "T1": { "enum": ["auto", "standing_order", "ask", "deny"] },
        "T2": { "enum": ["ask", "deny"] },
        "T3": { "enum": ["ask", "deny"] }
      }
    },
    "taint": {
      "type": "object", "additionalProperties": false, "required": ["confirm_t1_plus_when_external"],
      "properties": { "confirm_t1_plus_when_external": { "const": true } }
    },
    "domain": {
      "type": "array", "minItems": 1,
      "items": {
        "type": "object", "additionalProperties": false, "required": ["name", "capabilities", "enabled", "max_tier"],
        "properties": {
          "name": { "type": "string", "pattern": "^[a-z][a-z0-9_]*$" },
          "capabilities": { "type": "array", "minItems": 1, "items": { "type": "string", "pattern": "^[a-z0-9_.*]+$" } },
          "enabled": { "type": "boolean" },
          "max_tier": { "$ref": "common.json#/$defs/CapTier" }
        }
      }
    },
    "rate_limits": {
      "type": "object",
      "additionalProperties": {
        "type": "object", "additionalProperties": false, "required": ["max", "per_s"],
        "properties": { "max": { "type": "integer", "minimum": 1 }, "per_s": { "type": "integer", "minimum": 1 } }
      }
    },
    "egress": {
      "type": "object", "additionalProperties": false, "required": ["default_route", "personal_cloud_sources", "monthly_budget_usd", "route"],
      "properties": {
        "default_route": { "type": "string" },
        "personal_cloud_sources": { "type": "array", "uniqueItems": true, "items": { "enum": ["calendar", "reminders", "notes", "mail", "screen", "files", "contacts", "browser", "activity"] } },
        "monthly_budget_usd": { "type": "number", "minimum": 0 },
        "route": {
          "type": "array", "minItems": 1,
          "items": {
            "type": "object", "additionalProperties": false, "required": ["name", "kind", "models", "max_sensitivity"],
            "properties": {
              "name": { "type": "string" },
              "kind": { "enum": ["local", "cloud"] },
              "models": { "type": "array", "minItems": 1, "items": { "type": "string" } },
              "max_sensitivity": { "enum": ["personal", "public"] },
              "cost_per_mtok": {
                "type": "object",
                "additionalProperties": {
                  "type": "object", "additionalProperties": false, "required": ["input", "output"],
                  "properties": {
                    "input": { "type": "number", "minimum": 0 },
                    "output": { "type": "number", "minimum": 0 },
                    "cache_read": { "type": "number", "minimum": 0 }
                  }
                }
              }
            }
          }
        }
      }
    },
    "senses": {
      "type": "object", "additionalProperties": false,
      "required": ["s0_context", "s1_screen_text", "s2_screenshot", "s3_mic", "raw_retention_days", "denylist_apps"],
      "properties": {
        "s0_context": { "type": "boolean" },
        "s1_screen_text": { "type": "boolean" },
        "s2_screenshot": { "type": "boolean" },
        "s3_mic": { "enum": ["off", "ptt", "wake"] },
        "wake_word": { "type": "string" },
        "s1_min_pause_s": { "type": "integer", "minimum": 1 },
        "s1_throttle_s": { "type": "integer", "minimum": 1 },
        "raw_retention_days": { "type": "integer", "minimum": 1, "maximum": 365 },
        "denylist_apps": { "type": "array", "items": { "type": "string" } },
        "denylist_url_patterns": { "type": "array", "items": { "type": "string" } },
        "call_apps_mute": { "type": "array", "items": { "type": "string" } }
      }
    },
    "autonomy": {
      "type": "object", "additionalProperties": false, "required": ["auto_merge"],
      "properties": {
        "auto_merge": {
          "type": "object", "additionalProperties": false,
          "required": ["enabled", "min_prior_approvals", "max_changed_lines", "max_per_day", "zones", "excluded_paths"],
          "properties": {
            "enabled": { "type": "boolean" },
            "min_prior_approvals": { "type": "integer", "minimum": 1 },
            "max_changed_lines": { "type": "integer", "minimum": 1, "maximum": 300 },
            "max_per_day": { "type": "integer", "minimum": 1 },
            "zones": { "type": "array", "items": { "enum": [1, 2] }, "uniqueItems": true },
            "excluded_paths": { "type": "array", "items": { "type": "string" } }
          }
        }
      }
    },
    "telegram": {
      "type": "object", "additionalProperties": false, "required": ["enabled", "allowed_user_id", "allow_tiers", "send_personal"],
      "properties": {
        "enabled": { "type": "boolean" },
        "allowed_user_id": { "type": "integer", "minimum": 0 },
        "allow_tiers": { "type": "array", "items": { "$ref": "common.json#/$defs/Tier" }, "uniqueItems": true },
        "send_personal": { "const": false }
      }
    }
  }
}
```

DAT-054: schema-enforced invariants worth noting: `taint.confirm_t1_plus_when_external` can only be `true`; `telegram.send_personal` can only be `false` (Q13); `auto_merge.zones` can never include `0`; `T2`/`T3` can never be `auto`.
DAT-055: the **kernel**, not the schema, additionally enforces `auto_merge.excluded_paths ⊇ {kernel/**, helpers/macos/**, **/*.sb, shell/approval/**}` (ARC-036) regardless of file content.

---

## 9. ApprovalRequest and ApprovalDecision (SPEC §8.2.6, §9)

| ID | Rule |
|---|---|
| DAT-060 | `summary_plain` and `facts[]` are **kernel-rendered** from the payload (ARC-034). `mary_says` is model-authored, shown separately and labelled. |
| DAT-061 | `summary_public` contains **no `personal` data** and is the only text sent to Telegram (ARC-014). For personal content it says "see it on the Mac". |
| DAT-062 | `risks[]` holds the Challenger's output **verbatim**, not summarised (SPEC §8.2.5, principle: preserve disagreement). |
| DAT-063 | Status is *derived* from the audit log (request, decision, expiry records), not mutated in place. |

<!-- schema:approval_request -->
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://face.local/schema/approval_request.json",
  "title": "ApprovalRequest",
  "type": "object", "additionalProperties": false,
  "required": ["schema_version", "id", "created_at", "expires_at", "nonce", "kind", "tier", "subject", "payload_hash", "summary_plain", "summary_public", "facts", "channels_allowed"],
  "properties": {
    "schema_version": { "const": 1 },
    "id": { "type": "string", "pattern": "^apr_[0-9A-HJKMNP-TV-Z]{26}$" },
    "created_at": { "$ref": "common.json#/$defs/Ts" },
    "expires_at": { "$ref": "common.json#/$defs/Ts" },
    "nonce": { "type": "string", "pattern": "^[0-9a-f]{32}$" },
    "kind": { "enum": ["action", "policy_change", "capability_activation", "selfedit_merge", "standing_order"] },
    "tier": { "enum": ["T1", "T2", "T3"] },
    "subject": { "type": "string", "pattern": "^(act|draft|wsp|so)_[0-9A-HJKMNP-TV-Z]{26}$" },
    "payload_hash": { "$ref": "common.json#/$defs/Sha256" },
    "summary_plain": { "type": "string", "maxLength": 600 },
    "summary_public": { "type": "string", "maxLength": 300 },
    "mary_says": { "type": "string", "maxLength": 600 },
    "facts": {
      "type": "array", "maxItems": 24,
      "items": {
        "type": "object", "additionalProperties": false, "required": ["label", "value"],
        "properties": {
          "label": { "type": "string", "maxLength": 60 },
          "value": { "type": "string", "maxLength": 400 },
          "kind": { "enum": ["what", "touches", "permission", "network", "secret", "diff_stat", "undo", "expiry", "other"] }
        }
      }
    },
    "risks": {
      "type": "array",
      "items": {
        "type": "object", "additionalProperties": false, "required": ["severity", "text", "source"],
        "properties": {
          "severity": { "enum": ["low", "medium", "high"] },
          "text": { "type": "string", "maxLength": 1000 },
          "source": { "type": "string", "maxLength": 120 }
        }
      }
    },
    "diff_ref": { "type": "string", "maxLength": 200 },
    "undo_hint": { "type": "string", "maxLength": 300 },
    "high_attention": { "type": "boolean" },
    "channels_allowed": { "type": "array", "minItems": 1, "items": { "$ref": "common.json#/$defs/Channel" } }
  }
}
```

<!-- schema:approval_decision -->
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://face.local/schema/approval_decision.json",
  "title": "ApprovalDecision",
  "type": "object", "additionalProperties": false,
  "required": ["schema_version", "approval_id", "nonce", "payload_hash", "decision", "channel", "decided_at"],
  "properties": {
    "schema_version": { "const": 1 },
    "approval_id": { "type": "string", "pattern": "^apr_[0-9A-HJKMNP-TV-Z]{26}$" },
    "nonce": { "type": "string", "pattern": "^[0-9a-f]{32}$" },
    "payload_hash": { "$ref": "common.json#/$defs/Sha256" },
    "decision": { "enum": ["approve", "reject", "changes_requested"] },
    "channel": { "$ref": "common.json#/$defs/Channel" },
    "decided_by": { "type": "string", "maxLength": 40 },
    "decided_at": { "$ref": "common.json#/$defs/Ts" },
    "reason": { "type": "string", "maxLength": 1000 },
    "changes": { "type": "string", "maxLength": 2000 }
  },
  "allOf": [
    { "if": { "properties": { "decision": { "const": "changes_requested" } } }, "then": { "required": ["changes"] } }
  ]
}
```

---

## 10. ModelCallRecord (SPEC §5.3, §13)

Records **which model saw what**. Stores content *references and hashes*, never prompt text, so the audit log does not become a second copy of personal data.

<!-- schema:model_call_record -->
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://face.local/schema/model_call_record.json",
  "title": "ModelCallRecord",
  "type": "object", "additionalProperties": false,
  "required": ["schema_version", "id", "ts", "role", "route", "model", "local", "max_sensitivity", "item_refs", "prompt_hash", "status"],
  "properties": {
    "schema_version": { "const": 1 },
    "id": { "type": "string", "pattern": "^mc_[0-9A-HJKMNP-TV-Z]{26}$" },
    "ts": { "$ref": "common.json#/$defs/Ts" },
    "role": { "$ref": "common.json#/$defs/Role" },
    "route": { "type": "string", "maxLength": 40 },
    "model": { "type": "string", "maxLength": 120 },
    "vendor": { "type": "string", "maxLength": 60 },
    "local": { "type": "boolean" },
    "max_sensitivity": { "enum": ["personal", "public"] },
    "source_kinds": { "type": "array", "items": { "type": "string" } },
    "item_refs": { "type": "array", "items": { "type": "string", "maxLength": 80 } },
    "prompt_hash": { "$ref": "common.json#/$defs/Sha256" },
    "tokens": {
      "type": "object", "additionalProperties": false,
      "properties": { "prompt": { "type": "integer" }, "completion": { "type": "integer" } }
    },
    "cost_usd": { "type": "number", "minimum": 0 },
    "latency_ms": { "type": "integer", "minimum": 0 },
    "conv": { "type": "string" },
    "turn": { "type": "string" },
    "status": { "enum": ["ok", "error", "blocked_sensitivity", "blocked_budget", "fallback"] },
    "fallback_from": { "type": "string", "maxLength": 40 }
  }
}
```

---

## 11. Timeline-side records: ActivityEvent, Conversation/Turn, DoerTask, Suggestion

### 11.1 ActivityEvent (SPEC §6.2)

| ID | Rule |
|---|---|
| DAT-070 | An activity event for a **denylisted** app/URL is **never created**, not even S0 title (SPEC §6.1). |
| DAT-071 | `text` is post-scrubbing OCR text, truncated to 8 KiB, `trust = external` (it is other people's words on your screen) and `sensitivity = personal`. It is stored only at S1+. |
| DAT-072 | Raw events older than `senses.raw_retention_days` are deleted; the Summarizer's roll-up carries `provenance` back to event id ranges (the events are gone, the ids remain as dangling-but-explained refs). |

<!-- schema:activity_event -->
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://face.local/schema/activity_event.json",
  "title": "ActivityEvent",
  "type": "object", "additionalProperties": false,
  "required": ["schema_version", "id", "ts", "level", "app", "bundle_id", "sensitivity", "trust"],
  "properties": {
    "schema_version": { "const": 1 },
    "id": { "type": "string", "pattern": "^ae_[0-9A-HJKMNP-TV-Z]{26}$" },
    "ts": { "$ref": "common.json#/$defs/Ts" },
    "level": { "enum": ["s0", "s1"] },
    "app": { "type": "string", "maxLength": 120 },
    "bundle_id": { "type": "string", "maxLength": 160 },
    "title": { "type": "string", "maxLength": 300 },
    "url": { "type": "string", "maxLength": 2000 },
    "text": { "type": "string", "maxLength": 8192 },
    "text_hash": { "$ref": "common.json#/$defs/Sha256" },
    "redactions": { "type": "integer", "minimum": 0 },
    "idle": { "type": "boolean" },
    "sensitivity": { "const": "personal" },
    "trust": { "const": "external" }
  },
  "allOf": [
    { "if": { "properties": { "level": { "const": "s1" } } }, "then": { "required": ["text_hash"] } }
  ]
}
```

### 11.2 Conversation and Turn

Shapes only as SQL (§13.2): `conversation(id, started_at, channel, …)` and `turn(id, conv, idx, role, text, mood, thought, output_json, usage…)`. `turn.output_json` is a `TurnOutput` (§4). User turns store `trust` (`user`) and the input channel (`typed|voice|telegram`).

### 11.3 DoerTask (SPEC §5.5)

| ID | Rule |
|---|---|
| DAT-075 | `status_line` is the **only** progress field the Talker may read (coarse, never a transcript) (SPEC §5.5). |
| DAT-076 | `state` machine: `queued → running → (awaiting_approval ⇄ running) → done | failed | cancelled`. Transitions emit `task.*` events. `cancelled` is reached only if cancellation is implemented for the capability in flight; otherwise the task finishes and the result is **logged but not spoken** (SPEC §5.5). |

<!-- schema:doer_task -->
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://face.local/schema/doer_task.json",
  "title": "DoerTask",
  "type": "object", "additionalProperties": false,
  "required": ["schema_version", "id", "conv", "turn", "request", "state", "created_at", "updated_at"],
  "properties": {
    "schema_version": { "const": 1 },
    "id": { "type": "string", "pattern": "^task_[0-9A-HJKMNP-TV-Z]{26}$" },
    "conv": { "type": "string", "pattern": "^conv_[0-9A-HJKMNP-TV-Z]{26}$" },
    "turn": { "type": "string", "pattern": "^turn_[0-9A-HJKMNP-TV-Z]{26}$" },
    "request": { "type": "string", "maxLength": 2000 },
    "state": { "enum": ["queued", "running", "awaiting_approval", "done", "failed", "cancelled"] },
    "status_line": { "type": "string", "maxLength": 120 },
    "estimate_s": { "type": "integer", "minimum": 0 },
    "notify_on_complete": { "type": "boolean" },
    "cancel_requested": { "type": "boolean" },
    "actions": { "type": "array", "items": { "type": "string", "pattern": "^act_[0-9A-HJKMNP-TV-Z]{26}$" } },
    "result_summary": { "type": "string", "maxLength": 1000 },
    "error": { "$ref": "common.json#/$defs/ErrorObject" },
    "created_at": { "$ref": "common.json#/$defs/Ts" },
    "updated_at": { "$ref": "common.json#/$defs/Ts" }
  }
}
```

### 11.4 Suggestion (SPEC §10)

<!-- schema:suggestion -->
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://face.local/schema/suggestion.json",
  "title": "Suggestion",
  "type": "object", "additionalProperties": false,
  "required": ["schema_version", "id", "created_at", "kind", "reason", "state", "interrupt_cost"],
  "properties": {
    "schema_version": { "const": 1 },
    "id": { "type": "string", "pattern": "^sug_[0-9A-HJKMNP-TV-Z]{26}$" },
    "created_at": { "$ref": "common.json#/$defs/Ts" },
    "expires_at": { "$ref": "common.json#/$defs/Ts" },
    "kind": { "enum": ["reminder", "conflict", "brief", "stuck", "mail_vip", "deadline", "capability_gap", "selfedit", "other"] },
    "reason": { "type": "string", "minLength": 1, "maxLength": 300 },
    "refs": { "type": "array", "items": { "type": "string", "maxLength": 80 } },
    "proposal": {
      "type": "object", "additionalProperties": false,
      "properties": {
        "say": { "type": "string", "maxLength": 300 },
        "action": {
          "type": "object", "additionalProperties": false, "required": ["capability", "args"],
          "properties": { "capability": { "$ref": "common.json#/$defs/CapabilityId" }, "args": { "type": "object" } }
        },
        "workshop_intent": { "type": "string", "maxLength": 500 }
      }
    },
    "state": { "enum": ["new", "shown", "accepted", "dismissed", "expired"] },
    "dismiss_reason": { "type": "string", "maxLength": 200 },
    "interrupt_cost": { "type": "integer", "minimum": 0, "maximum": 3 },
    "urgent": { "type": "boolean" }
  }
}
```

DAT-077: a suggestion with `proposal.workshop_intent` can only **enter** the workshop through a user accept; the kernel refuses to start a workshop proposal whose `origin = suggestion` without an `accepted` suggestion id (SPEC §8.2.1: "never starts building on its own").

---

## 12. MemoryItem (SPEC §7)

Semantic memory = Markdown files in the vault at `Life/FACE/memory/<kind>/<slug>.md` with YAML frontmatter. The vault is git-tracked and human-editable; Adam's edit always wins (DAT-082). The vector index is rebuildable from these files (§13.3).

| ID | Rule |
|---|---|
| DAT-080 | Every item has `provenance` (≥ 1 entry): where from, when, and confidence (SPEC §7). An item without provenance is invalid and is not indexed. |
| DAT-081 | `trait_class ≠ none` (health, finance, relationships, religion, politics, sexuality, other) requires `user_confirmed: true`. Mary MUST ask first; the schema refuses to validate otherwise (SPEC §7 "no silent inference of sensitive traits"). |
| DAT-082 | The file is the source of truth. If the file and index disagree, the index is rebuilt. If Adam edits the file, `updated_by: adam` is respected and the Summarizer MUST NOT overwrite; it may add a `proposed_change` sibling note. |
| DAT-083 | `status`: `active | superseded | rejected`. "Forget this" sets `rejected` (kept as a tombstone so Mary does not re-learn it) unless Adam asks for hard delete (file removed; tombstone hash kept in `timeline.db`). |
| DAT-084 | Zone 3 writes are logged: each write emits `memory.written` and a git commit in the vault with the provenance in the message. |

<!-- schema:memory_frontmatter -->
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://face.local/schema/memory_frontmatter.json",
  "title": "MemoryFrontmatter",
  "type": "object", "additionalProperties": false,
  "required": ["schema_version", "id", "kind", "title", "created", "updated", "updated_by", "sensitivity", "provenance", "status", "trait_class"],
  "properties": {
    "schema_version": { "const": 1 },
    "id": { "type": "string", "pattern": "^mem_[0-9A-HJKMNP-TV-Z]{26}$" },
    "kind": { "enum": ["fact", "preference", "routine", "person", "project", "place"] },
    "title": { "type": "string", "minLength": 1, "maxLength": 120 },
    "created": { "$ref": "common.json#/$defs/Ts" },
    "updated": { "$ref": "common.json#/$defs/Ts" },
    "updated_by": { "enum": ["adam", "mary"] },
    "sensitivity": { "enum": ["personal", "public"] },
    "provenance": { "type": "array", "minItems": 1, "items": { "$ref": "common.json#/$defs/Provenance" } },
    "status": { "enum": ["active", "superseded", "rejected"] },
    "supersedes": { "type": "string", "pattern": "^mem_[0-9A-HJKMNP-TV-Z]{26}$" },
    "trait_class": { "enum": ["none", "health", "finance", "relationship", "religion", "politics", "sexuality", "other"] },
    "user_confirmed": { "type": "boolean" },
    "tags": { "type": "array", "items": { "type": "string", "maxLength": 40 } },
    "expires": { "$ref": "common.json#/$defs/Ts" }
  },
  "allOf": [
    { "if": { "properties": { "trait_class": { "not": { "const": "none" } } } }, "then": { "required": ["user_confirmed"], "properties": { "user_confirmed": { "const": true } } } }
  ]
}
```

<!-- example:memory_frontmatter -->
```json
{
  "schema_version": 1,
  "id": "mem_01JEXAMPXE000000000000000H",
  "kind": "preference",
  "title": "Prefers calendar events on the Personal calendar by default",
  "created": "2026-12-03T14:05:00.000Z",
  "updated": "2026-12-03T14:05:00.000Z",
  "updated_by": "mary",
  "sensitivity": "personal",
  "provenance": [
    { "source_kind": "user_said", "refs": ["conv_01JEXAMPXE000000000000000B"], "recorded_at": "2026-12-03T14:05:00.000Z", "confidence": 0.9, "confidence_basis": "stated directly" }
  ],
  "status": "active",
  "trait_class": "none"
}
```

---

## 13. SQLite DDL

All databases: `PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON; PRAGMA user_version=<schema int>`. JSON columns are `TEXT` with `CHECK (json_valid(...))`. Migrations are forward-only files `migrations/<db>/<NNNN>_*.sql` (DAT-090).

### 13.1 `audit.db` (kernel-only writer; ARC-043)

One **append-only, hash-chained** log. Mutable state (approval status, standing order liveness) is **derived by views**, never updated in place.

| ID | Rule |
|---|---|
| DAT-091 | `hash = sha256_hex(prev_hash || jcs(record))`; `prev_hash` of the first row is 64 zeros. The kernel computes it; the DB cannot. |
| DAT-092 | Triggers reject `UPDATE` and `DELETE`. Purging is the only exception and goes through the documented procedure in §14.2, which writes a `checkpoint` record first. |
| DAT-093 | `audit.verify` recomputes the chain; run at kernel start, nightly, and on demand. A break ⇒ `audit.integrity` (00 §14). |
| DAT-094 | `record_kind` ∈ `action`, `approval_request`, `approval_decision`, `approval_expired`, `standing_order`, `standing_order_revoked`, `policy_version`, `model_call`, `selfedit`, `workshop_stage`, `sense_toggle`, `egress`, `service_call`, `system`, `checkpoint`. |

<!-- ddl:audit -->
```sql
PRAGMA user_version = 1;

CREATE TABLE audit_log (
  seq         INTEGER PRIMARY KEY AUTOINCREMENT,
  id          TEXT    NOT NULL,
  record_kind TEXT    NOT NULL CHECK (record_kind IN (
                'action','approval_request','approval_decision','approval_expired',
                'standing_order','standing_order_revoked','policy_version','model_call',
                'selfedit','workshop_stage','sense_toggle','egress','service_call','system','checkpoint')),
  ts          TEXT    NOT NULL,
  record_json TEXT    NOT NULL CHECK (json_valid(record_json)),
  prev_hash   TEXT    NOT NULL CHECK (length(prev_hash) = 64),
  hash        TEXT    NOT NULL CHECK (length(hash) = 64),
  capability  TEXT GENERATED ALWAYS AS (json_extract(record_json, '$.capability')) VIRTUAL,
  conv        TEXT GENERATED ALWAYS AS (json_extract(record_json, '$.conv')) VIRTUAL,
  subject     TEXT GENERATED ALWAYS AS (json_extract(record_json, '$.subject')) VIRTUAL,
  status      TEXT GENERATED ALWAYS AS (json_extract(record_json, '$.result.status')) VIRTUAL,
  UNIQUE (hash)
);
CREATE INDEX audit_id_idx          ON audit_log (id);
CREATE INDEX audit_kind_ts_idx     ON audit_log (record_kind, ts);
CREATE INDEX audit_capability_idx  ON audit_log (capability, ts);
CREATE INDEX audit_conv_idx        ON audit_log (conv);
CREATE INDEX audit_subject_idx     ON audit_log (subject);

CREATE TRIGGER audit_log_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;

CREATE TRIGGER audit_log_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;

-- Derived: approvals still waiting (survive kernel restarts, ARC-017)
CREATE VIEW approval_pending AS
SELECT r.id AS approval_id, r.ts, r.record_json AS request_json
FROM audit_log r
WHERE r.record_kind = 'approval_request'
  AND NOT EXISTS (SELECT 1 FROM audit_log d
                  WHERE d.record_kind IN ('approval_decision', 'approval_expired')
                    AND json_extract(d.record_json, '$.approval_id') = r.id)
  AND json_extract(r.record_json, '$.expires_at') > strftime('%Y-%m-%dT%H:%M:%fZ', 'now');

-- Derived: standing orders currently usable
CREATE VIEW standing_order_active AS
SELECT s.id AS so_id, s.record_json AS order_json
FROM audit_log s
WHERE s.record_kind = 'standing_order'
  AND json_extract(s.record_json, '$.expires_at') > strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
  AND NOT EXISTS (SELECT 1 FROM audit_log v
                  WHERE v.record_kind = 'standing_order_revoked'
                    AND json_extract(v.record_json, '$.subject') = s.id);

-- Derived: latest state of each action (started + completion share the id)
CREATE VIEW action_latest AS
SELECT a.*
FROM audit_log a
WHERE a.record_kind = 'action'
  AND a.seq = (SELECT MAX(b.seq) FROM audit_log b WHERE b.record_kind = 'action' AND b.id = a.id);
```

### 13.2 `timeline.db` (core writer; Zone 1)

| ID | Rule |
|---|---|
| DAT-095 | `activity_event` rows older than retention are deleted by a daily job, after the Summarizer has rolled them up (or user declined summary). |
| DAT-096 | `activity_fts` indexes only `activity_event.title` and `text` (already scrubbed). |
| DAT-097 | `face wipe` truncates `activity_event`, `activity_summary`, `activity_fts` and the vector index; it never touches `audit.db` (ARC-044). |

<!-- ddl:timeline -->
```sql
PRAGMA user_version = 1;

CREATE TABLE conversation (
  id          TEXT PRIMARY KEY,
  started_at  TEXT NOT NULL,
  ended_at    TEXT,
  channel     TEXT NOT NULL CHECK (channel IN ('hud','voice','telegram','cli'))
);

CREATE TABLE turn (
  id          TEXT PRIMARY KEY,
  conv        TEXT NOT NULL REFERENCES conversation(id),
  idx         INTEGER NOT NULL,
  ts          TEXT NOT NULL,
  actor       TEXT NOT NULL CHECK (actor IN ('user','talker','doer','system')),
  trust       TEXT NOT NULL CHECK (trust IN ('user','own_memory','external')),
  input_mode  TEXT CHECK (input_mode IN ('typed','voice','telegram')),
  text        TEXT NOT NULL,
  mood        TEXT,
  thought     TEXT,
  output_json TEXT CHECK (output_json IS NULL OR json_valid(output_json)),
  model       TEXT,
  route       TEXT,
  prompt_tokens     INTEGER,
  completion_tokens INTEGER,
  UNIQUE (conv, idx)
);
CREATE INDEX turn_conv_idx ON turn (conv, idx);

CREATE TABLE activity_event (
  id          TEXT PRIMARY KEY,
  ts          TEXT NOT NULL,
  level       TEXT NOT NULL CHECK (level IN ('s0','s1')),
  app         TEXT NOT NULL,
  bundle_id   TEXT NOT NULL,
  title       TEXT,
  url         TEXT,
  text        TEXT,
  text_hash   TEXT,
  redactions  INTEGER NOT NULL DEFAULT 0,
  idle        INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX activity_ts_idx ON activity_event (ts);

CREATE VIRTUAL TABLE activity_fts USING fts5(title, text, content='activity_event', content_rowid='rowid');

CREATE TRIGGER activity_ai AFTER INSERT ON activity_event BEGIN
  INSERT INTO activity_fts(rowid, title, text) VALUES (new.rowid, new.title, new.text);
END;
CREATE TRIGGER activity_ad AFTER DELETE ON activity_event BEGIN
  INSERT INTO activity_fts(activity_fts, rowid, title, text) VALUES ('delete', old.rowid, old.title, old.text);
END;

CREATE TABLE activity_summary (
  id          TEXT PRIMARY KEY,
  period_start TEXT NOT NULL,
  period_end   TEXT NOT NULL,
  summary     TEXT NOT NULL,
  provenance_json TEXT NOT NULL CHECK (json_valid(provenance_json)),
  created_at  TEXT NOT NULL
);

CREATE TABLE doer_task (
  id          TEXT PRIMARY KEY,
  conv        TEXT NOT NULL REFERENCES conversation(id),
  turn        TEXT NOT NULL REFERENCES turn(id),
  request     TEXT NOT NULL,
  state       TEXT NOT NULL CHECK (state IN ('queued','running','awaiting_approval','done','failed','cancelled')),
  status_line TEXT,
  estimate_s  INTEGER,
  notify_on_complete INTEGER NOT NULL DEFAULT 0,
  cancel_requested   INTEGER NOT NULL DEFAULT 0,
  record_json TEXT NOT NULL CHECK (json_valid(record_json)),
  created_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL
);
CREATE INDEX doer_task_state_idx ON doer_task (state);

CREATE TABLE suggestion (
  id          TEXT PRIMARY KEY,
  created_at  TEXT NOT NULL,
  expires_at  TEXT,
  kind        TEXT NOT NULL,
  state       TEXT NOT NULL CHECK (state IN ('new','shown','accepted','dismissed','expired')),
  interrupt_cost INTEGER NOT NULL DEFAULT 1,
  record_json TEXT NOT NULL CHECK (json_valid(record_json))
);
CREATE INDEX suggestion_state_idx ON suggestion (state, created_at);

CREATE TABLE interruption_ledger (
  ts          TEXT NOT NULL,
  suggestion_id TEXT,
  cost        INTEGER NOT NULL,
  suppressed_reason TEXT
);

CREATE TABLE memory_tombstone (
  mem_id      TEXT PRIMARY KEY,
  content_hash TEXT NOT NULL,
  rejected_at TEXT NOT NULL,
  hard_deleted INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE kv_meta (
  k TEXT PRIMARY KEY,
  v TEXT NOT NULL
);
```

### 13.3 `index/vault.db` (rebuildable)

Vector index for semantic retrieval (SPEC §7). **[ASSUMPTION]** embedding dimension 384 (a small local embedding model); changing the model means a full rebuild, recorded in `embed_meta`.

<!-- ddl:index -->
```sql
PRAGMA user_version = 1;

CREATE TABLE embed_meta (
  id         INTEGER PRIMARY KEY CHECK (id = 1),
  model      TEXT NOT NULL,
  dim        INTEGER NOT NULL,
  built_at   TEXT NOT NULL
);

CREATE TABLE chunk (
  id           INTEGER PRIMARY KEY,
  source_kind  TEXT NOT NULL CHECK (source_kind IN ('vault_note','memory','activity_summary','conversation_summary')),
  source_ref   TEXT NOT NULL,
  chunk_idx    INTEGER NOT NULL,
  content_hash TEXT NOT NULL,
  text         TEXT NOT NULL,
  sensitivity  TEXT NOT NULL CHECK (sensitivity IN ('personal','public')),
  trust        TEXT NOT NULL CHECK (trust IN ('user','own_memory','external')),
  updated_at   TEXT NOT NULL,
  UNIQUE (source_kind, source_ref, chunk_idx)
);
CREATE INDEX chunk_source_idx ON chunk (source_kind, source_ref);

-- sqlite-vec virtual table (extension loaded at runtime); rowid = chunk.id
CREATE VIRTUAL TABLE vec_chunk USING vec0(embedding float[384]);
```

---

## 14. Retention and purge

### 14.1 Retention table (SPEC §6.1, §7)

| Data | Store | Default retention | Deleted by | Who may change default |
|---|---|---|---|---|
| Raw activity events (S0/S1) | `timeline.db` | **14 days** (decided Q28) | daily job after roll-up; `face wipe` | Adam (policy `senses.raw_retention_days`, narrowing instant, lengthening = T3) |
| Activity summaries | `timeline.db` | until Adam deletes | Adam / `face wipe` | Adam |
| Conversations/turns | `timeline.db` | 90 days raw (decided Q28), then Summarizer roll-up | daily job | Adam |
| Doer tasks, suggestions | `timeline.db` | 90 days | daily job | core config |
| Vector index | `index/` | rebuildable | rebuild | — |
| Semantic memory | vault (git) | until Adam rejects/deletes | Adam; Mary only sets `rejected` | Adam |
| **Audit log** | `audit.db` | **forever** | nobody, except §14.2 | Adam only |
| Policy versions | `policy.history/` | forever | nobody | — |
| Model call records | `audit.db` | forever (hashes and refs only) | §14.2 | Adam only |
| Call-app mute events etc. | logs | 14 days | log rotation | — |
| Pregenerated ack WAVs | `FACE/voice/ack/` | regenerable | rebuild | — |

### 14.2 Audit purge procedure (human-only)

Why it exists: "auditable forever" (SPEC §3.7) conflicts with privacy/size over years. A purge must be possible but never silent.

1. Adam runs `face audit purge --before <date>` via `kernel-ui.sock` (CLI). Core cannot call it (ARC-031).
2. Kernel exports the to-be-deleted range to an **encrypted archive** Adam chooses (default: refuse to purge without an archive path).
3. Kernel appends a `checkpoint` record: `{range: [seq_a, seq_b], count, last_deleted_hash, archive_sha256}`.
4. Triggers are dropped inside one transaction, rows deleted, triggers recreated; chain continues from the checkpoint (its `prev_hash` = hash of the last *retained* row's predecessor). `audit.verify` accepts a chain that restarts at a `checkpoint`.
5. The operation is itself audited.

DAT-098: purge is **T3**, human-only, Zone 0. It is the only code path allowed to drop the append-only triggers. **[OPEN]** Adam may prefer "never purge" (disk is cheap); default here: provide the procedure, never run it automatically.

---

## 15. Workshop and self-edit records (SPEC §8.2, §8.3)

| ID | Rule |
|---|---|
| DAT-100 | `WorkshopProposal` is a *state record*; each stage change also appends a `workshop_stage` audit record. |
| DAT-101 | `protected_paths_touched = true` ⇒ stage is forced to `rejected` before `review` (ARC-007). |
| DAT-102 | `lane = "auto_merge"` is only valid if `auto_merge.eligible = true` **at the moment of merge**, recomputed by the kernel, not taken from the proposal. |
| DAT-103 | **Change kind** for the track record (Q14: "same kind approved ≥ N times") = `(zone, path_prefix, change_class)`. `path_prefix` = first two path segments of the dominant changed file (e.g. `core/persona`); `change_class` ∈ `prompt_tweak | bugfix | schema_compat | ui_text | refactor | new_feature`. **(Q27 decided 2026-12-03: `new_feature` is NOT excluded from the auto-merge lane)** — small features may auto-merge if all other lane criteria hold. The size and track-record gates are the only guardrails; recorded in 16. |
| DAT-104 | `SelfEditRecord` stores the prompt hash, model, diff hash, Challenger report ref, and Adam's decision (SPEC §13 last bullet). |
| DAT-105 | **Probation** is state on the capability (`capabilities/<id>/.state.json`, kernel-owned) not in the manifest: `{uses_remaining, graduated_at?}`. |

<!-- schema:workshop_proposal -->
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://face.local/schema/workshop_proposal.json",
  "title": "WorkshopProposal",
  "type": "object", "additionalProperties": false,
  "required": ["schema_version", "id", "created_at", "kind", "origin", "intent", "zone", "stage"],
  "properties": {
    "schema_version": { "const": 1 },
    "id": { "type": "string", "pattern": "^wsp_[0-9A-HJKMNP-TV-Z]{26}$" },
    "created_at": { "$ref": "common.json#/$defs/Ts" },
    "kind": { "enum": ["capability", "core_edit"] },
    "origin": { "enum": ["user_intent", "suggestion"] },
    "suggestion_id": { "type": "string", "pattern": "^sug_[0-9A-HJKMNP-TV-Z]{26}$" },
    "intent": { "type": "string", "minLength": 1, "maxLength": 2000 },
    "zone": { "enum": [1, 2] },
    "stage": { "enum": ["intent", "spec_tests", "build", "verify", "review", "awaiting_human", "activate", "probation", "rolled_back", "rejected", "abandoned", "done"] },
    "target": { "type": "string", "maxLength": 200 },
    "worktree": { "type": "string", "maxLength": 300 },
    "branch": { "type": "string", "maxLength": 120 },
    "base_tag": { "type": "string", "maxLength": 80 },
    "spec_ref": { "type": "string", "maxLength": 300 },
    "diff": {
      "type": "object", "additionalProperties": false, "required": ["files", "added", "removed", "hash"],
      "properties": {
        "files": { "type": "integer", "minimum": 0 },
        "added": { "type": "integer", "minimum": 0 },
        "removed": { "type": "integer", "minimum": 0 },
        "hash": { "$ref": "common.json#/$defs/Sha256" },
        "protected_paths_touched": { "type": "boolean" },
        "paths": { "type": "array", "items": { "type": "string" } }
      }
    },
    "verify": {
      "type": "object", "additionalProperties": false,
      "properties": {
        "tests_passed": { "type": "boolean" },
        "evals_no_regression": { "type": "boolean" },
        "lint_ok": { "type": "boolean" },
        "types_ok": { "type": "boolean" },
        "dry_run_ok": { "type": "boolean" },
        "manifest_check": {
          "type": "object", "additionalProperties": false, "required": ["ok"],
          "properties": {
            "ok": { "type": "boolean" },
            "mismatches": { "type": "array", "items": { "type": "string", "maxLength": 300 } }
          }
        }
      }
    },
    "review": {
      "type": "object", "additionalProperties": false, "required": ["challenger_model", "challenger_vendor", "findings"],
      "properties": {
        "challenger_model": { "type": "string" },
        "challenger_vendor": { "type": "string" },
        "builder_vendor": { "type": "string" },
        "findings": {
          "type": "array",
          "items": {
            "type": "object", "additionalProperties": false, "required": ["severity", "text"],
            "properties": { "severity": { "enum": ["low", "medium", "high"] }, "text": { "type": "string", "maxLength": 1000 } }
          }
        },
        "raw_ref": { "type": "string", "maxLength": 200 }
      }
    },
    "lane": { "enum": ["approve_first", "auto_merge"] },
    "change_kind": {
      "type": "object", "additionalProperties": false, "required": ["zone", "path_prefix", "change_class"],
      "properties": {
        "zone": { "enum": [1, 2] },
        "path_prefix": { "type": "string", "maxLength": 120 },
        "change_class": { "enum": ["prompt_tweak", "bugfix", "schema_compat", "ui_text", "refactor", "new_feature"] }
      }
    },
    "auto_merge": {
      "type": "object", "additionalProperties": false, "required": ["eligible", "reasons"],
      "properties": {
        "eligible": { "type": "boolean" },
        "reasons": { "type": "array", "items": { "type": "string", "maxLength": 200 } },
        "prior_approvals": { "type": "integer", "minimum": 0 },
        "changed_lines": { "type": "integer", "minimum": 0 },
        "new_permissions": { "type": "boolean" },
        "new_hosts": { "type": "boolean" },
        "new_dependencies": { "type": "boolean" },
        "high_findings": { "type": "integer", "minimum": 0 },
        "merges_today": { "type": "integer", "minimum": 0 }
      }
    },
    "approval_id": { "type": "string", "pattern": "^apr_[0-9A-HJKMNP-TV-Z]{26}$" },
    "tag_before": { "type": "string", "maxLength": 80 },
    "tag_after": { "type": "string", "maxLength": 80 },
    "probation": {
      "type": "object", "additionalProperties": false, "required": ["uses_remaining"],
      "properties": { "uses_remaining": { "type": "integer", "minimum": 0 }, "graduated_at": { "$ref": "common.json#/$defs/Ts" } }
    },
    "abandon_reason": { "type": "string", "maxLength": 500 }
  },
  "allOf": [
    { "if": { "properties": { "lane": { "const": "auto_merge" } }, "required": ["lane"] }, "then": { "required": ["auto_merge", "change_kind"], "properties": { "auto_merge": { "properties": { "eligible": { "const": true } } } } } },
    { "if": { "properties": { "origin": { "const": "suggestion" } } }, "then": { "required": ["suggestion_id"] } }
  ]
}
```

<!-- schema:self_edit_record -->
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://face.local/schema/self_edit_record.json",
  "title": "SelfEditRecord",
  "type": "object", "additionalProperties": false,
  "required": ["schema_version", "id", "ts", "proposal", "zone", "diff_hash", "coder", "challenger", "decision", "outcome"],
  "properties": {
    "schema_version": { "const": 1 },
    "id": { "type": "string", "pattern": "^se_[0-9A-HJKMNP-TV-Z]{26}$" },
    "ts": { "$ref": "common.json#/$defs/Ts" },
    "proposal": { "type": "string", "pattern": "^wsp_[0-9A-HJKMNP-TV-Z]{26}$" },
    "zone": { "enum": [1, 2] },
    "diff_hash": { "$ref": "common.json#/$defs/Sha256" },
    "prompt_hash": { "$ref": "common.json#/$defs/Sha256" },
    "coder": {
      "type": "object", "additionalProperties": false, "required": ["tool", "version"],
      "properties": { "tool": { "const": "devin-cli" }, "version": { "type": "string" }, "model": { "type": "string" } }
    },
    "challenger": {
      "type": "object", "additionalProperties": false, "required": ["model", "vendor", "report_ref"],
      "properties": { "model": { "type": "string" }, "vendor": { "type": "string" }, "report_ref": { "type": "string" } }
    },
    "decision": {
      "type": "object", "additionalProperties": false, "required": ["mode"],
      "properties": {
        "mode": { "enum": ["human", "auto_merge"] },
        "approval_id": { "type": "string", "pattern": "^apr_[0-9A-HJKMNP-TV-Z]{26}$" },
        "by": { "type": "string" },
        "channel": { "$ref": "common.json#/$defs/Channel" },
        "reason": { "type": "string", "maxLength": 1000 }
      },
      "allOf": [ { "if": { "properties": { "mode": { "const": "human" } } }, "then": { "required": ["approval_id", "by", "channel"] } } ]
    },
    "tag_before": { "type": "string" },
    "tag_after": { "type": "string" },
    "outcome": { "enum": ["healthy", "rolled_back_auto", "reverted_by_user", "pending"] },
    "revert_of": { "type": "string", "pattern": "^se_[0-9A-HJKMNP-TV-Z]{26}$" },
    "digest_included": { "type": "boolean" }
  }
}
```

---

## 16. Validation (how these blocks are checked)

DAT-110: a script (`tools/check_spec.py`, throwaway-`uv run --with jsonschema --with referencing --with sqlite-vec`) MUST:

1. Parse every `<!-- schema:NAME -->` JSON block; check it is a valid 2020-12 schema; register all under their `$id` so `common.json#…` references resolve.
2. Validate every `<!-- example:NAME -->` against schema `NAME`.
3. Parse `<!-- toml:policy -->` and validate it against `PolicyFile`; parse `<!-- toml:capability_manifest -->` and validate against `CapabilityManifest`.
4. Execute every `<!-- ddl:* -->` block on an in-memory SQLite (loading `sqlite-vec` for `ddl:index`); then run smoke tests: append two chained rows to `audit_log`, confirm `UPDATE`/`DELETE` raise, confirm `approval_pending` and `standing_order_active` views return expected rows.
5. Exit non-zero on any failure.

The script is **not** part of the shipped system and is not committed unless you ask (plan: "nothing is committed from it"); it is rerun when these docs change.

---

## 17. Assumptions, uncertainty, open items

**Assumptions:** probation default 5 uses; standing-order max lifetime 90 days; kernel-owned output labelling only (DAT-030, Q29); change-kind = `(zone, path_prefix, change_class)`; embedding dim 384; conversation raw retention 90 days; OCR text stored scrubbed up to 8 KiB; forward-only migrations.

**Uncertainty:**
- **[U-14] (new)** *Taint completeness.* Q29 decided brain-only labelling: all taint tagging is core-judged except kernel-owned capability-output labels. External content arriving through any path is `external` only if the core labels it so. Mitigation: vault notes imported from external sources carry `trust=external` in frontmatter (to specify in 06); red-team eval scenarios (12) measure how often injected content gets mislabelled. Accepted residual risk, owner: Adam.
- **[U-15] (new)** *Hash-chain protects against tamper after the fact, not against a compromised writer.* The kernel is the sole writer; if the kernel is bypassed by malware as the user, the chain can be rewritten from genesis. Optional hardening: periodically anchor the head hash somewhere outside the machine (private repo / email to self). Not in scope unless you want it.
- **[U-16] (new)** `x-redact` for args relies on capability authors marking it; a generated capability could forget. The workshop static check (08) should warn on string args named like `password|token|secret|key`.

**Open items for later docs:** exact `canonical(call)` definition for `payload_hash` (02); mapping of `permissions` strings to sandbox rules (02, 07); per-capability `schema/input.json` conventions (07); Telegram message envelope (11).

---

## 18. Decisions needed from Adam (Gate 1)

Beyond the questions raised in [00 §18](./00-architecture-and-contracts.md) (all since decided — see [16](./16-open-questions-and-uncertainty.md)):

| # | Decision | Outcome (2026-12-03, Adam) |
|---|---|---|
| Q25 ✓ | Audit purge | **human-only procedure exists, never automatic, requires archive** (§14.2 as written) |
| Q26 ✓ | Standing order tier scope | **may cover narrow T2** — schema and decision procedure updated above |
| Q27 ✓ | `new_feature` in auto-merge lane | **allowed** — DAT-103 updated |
| Q28 ✓ | Retention | **14 d activity / 90 d conversations** as written |
| Q29 ✓ | Taint labelling | **brain-only** — DAT-030 rewritten; residual risk recorded in 16 |
