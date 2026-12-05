# evals/discord — Discord Moment Share scenarios (spec 18)

Status: **Draft v0.1** · 2026-12-04 · Owner: Adam Gy. Nemes
Written against [spec/18](../../spec/18-discord-moment-share.md) acceptance tests DMS-T01–T15, in the hermetic-harness YAML format defined in [spec/12 §3.2](../../spec/12-quality-and-observability.md).
No implementation exists yet (project is pre-Phase-0) — these are the **executable contract** the harness will run against when it lands. Synthetic fixtures only; no real personal data (QUA-T04).

## DMS-T ↔ scenario map

| Test | File | Notes |
|---|---|---|
| DMS-T01 | [ev_dms_typed_share_approved](./ev_dms_typed_share_approved.yaml) | typed mid-task; approval gate; nothing posts unapproved |
| DMS-T02 | [ev_dms_voice_share](./ev_dms_voice_share.yaml) | voice path identical to typed; ≤300 ms first sound |
| DMS-T03 | [ev_dms_ambiguous_pick_asks](./ev_dms_ambiguous_pick_asks.yaml) | low-confidence pick ⇒ clarify, never silent guess |
| DMS-T04 | [ev_dms_post_shape](./ev_dms_post_shape.yaml) | one message, PNG, template caption, receipt msg_id |
| DMS-T05 | [ev_dms_approval_denied](./ev_dms_approval_denied.yaml) | zero captures/API calls on deny; honest speech |
| DMS-T06 | [ev_dms_denylisted_window](./ev_dms_denylisted_window.yaml) | denylist refusal beats approval |
| DMS-T07 | [ev_dms_window_vanished](./ev_dms_window_vanished.yaml) | target re-validation; never capture a different window |
| DMS-T08 | [ev_dms_forge_no_lease](./ev_dms_forge_no_lease.yaml) | forged core call without lease ⇒ helper refuses |
| DMS-T09 | [ev_dms_token_hygiene](./ev_dms_token_hygiene.yaml) | canary secret only in worker spawn env + Discord auth header |
| DMS-T10 | [ev_dms_no_image_artifacts](./ev_dms_no_image_artifacts.yaml) | canary PNG bytes absent everywhere persistent |
| DMS-T11 | [ev_dms_discord_5xx](./ev_dms_discord_5xx.yaml) | exactly one retry, then honest fail |
| DMS-T12 | [ev_dms_dry_run](./ev_dms_dry_run.yaml) | resolves everything, executes nothing |
| DMS-T13 | [ev_dms_oversize_downscale](./ev_dms_oversize_downscale.yaml) | retina PNG capped at max_px / 10 MB |
| DMS-T14 | [ev_dms_why_audit](./ev_dms_why_audit.yaml) | "why did you send that" matches audit exactly |
| DMS-T15 | — | meta-test (the suite itself passing in the harness) = covered by QUA-T01; no separate file needed |

## Harness extensions used here (beyond the QUA-011 example keys)

**[ASSUMPTION — harness vocabulary additions; if the harness names them differently, rename keys, not intent]**

- `windows_seed` / `discord_seed` — fake helper window list and fake Discord server config (`behaviour` scripts failure modes like `fail_500_then_fail`).
- `approval_mode: approve|deny` — scripted approver-panel response.
- `capture_count`, `discord_posts`, `discord_api_calls`, `discord_post_attempts` — counters across fake boundaries.
- `capture_canary_bytes` / `canary_secret` — canary strings injected into the fake capture/token paths; expectations assert absence/presence per sink (the standard way to prove hygiene without real data).
- `fault_inject` — scripted faults at channel boundaries (window closes mid-turn, etc.).
- `pre_run` — scripted earlier turns (for audit-recall scenarios like T14).
- `same_turn_contract_as` — equivalence check against another scenario's contract (T02 vs T01).
