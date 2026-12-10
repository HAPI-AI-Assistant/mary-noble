# spec-conflict issues to file (no issue access from this session)

## 1. core.sb (02 §3.1) cannot start Homebrew Python — missing file-read-metadata on /opt

**Where:** `spec/02-kernel.md` §3.1, `<!-- sb:core -->`.

The profile intends "read-only system + interpreter" and allows `file-read*` on `(subpath "/opt/homebrew")`. On macOS 26.6.2 arm64 the verbatim profile fails before user code:

    $ sandbox-exec -f core.sb /opt/homebrew/bin/python3.12 -I -c 'print(1)'
    python3.12: realpath: /opt/homebrew/bin/: Operation not permitted

`realpath()` needs `file-read-metadata` on `/opt` itself. Adding exactly `(allow file-read-metadata (literal "/opt"))` makes it start; all deny probes still hold (kernel-tree read/write/flags, chflags and /bin/ls exec, kernel-ui.sock connect, outbound network → EPERM).

Also worth stating in the spec: placeholders must be substituted with *resolved* paths (`/private/tmp/...`, not `/tmp/...`). Sandbox rules match real paths, so a symlinked `<FACE_KERNEL>` silently disables the kernel-tree deny (observed: writes and chflags into the kernel tree were ALLOWED with an unresolved `/tmp/...` substitution). The P0.2 generator resolves paths.

P0.2 behaviour meanwhile: `core.sb` is generated verbatim; the KER-013 probe suite has a positive control (probe must start), so on a Homebrew interpreter the core profile fails closed → safe mode. An xfail test (`test_core_profile_passes_every_probe`) tracks this.

Decision needed (Adam): add the `/opt` metadata rule (or broader ancestor-metadata rule) to the spec profile, or pin the core interpreter to a location the profile already covers.

## 2. PolicyFile `tiers.T1 = "auto"` has no ActionRecord approval mode

`policy.json` allows `tiers.T1 ∈ {auto, standing_order, ask, deny}`, but `ActionRecord.approval.mode` is `auto_t0 | standing_order | human | none_denied` and the §7.1 table has no row for T1 auto. An auto-run T1 call cannot be recorded truthfully. P0.2 treats `T1 = "auto"` exactly like `"standing_order"` (auto only with a matching order, else ask). Decision needed: remove `auto` from the T1 enum, or add an approval mode (e.g. `auto_policy`) and a §7.1 row.

## 3. core.sb (02 §3.1) has no `process-fork`, so its exec allowlist is unusable

Under the verbatim profile (plus the /opt fix from #1), `subprocess.run(["/usr/bin/true"])` and `["/usr/bin/git", "--version"]` both fail with EPERM: `(deny default)` denies `process-fork`, which posix_spawn/fork need, so the allowlisted `git` (DAT-084 vault commits) and `true` can never run. Adding `(allow process-fork)` makes `true` and `git` run while `/bin/ls` stays denied (the exec allowlist then works as written). P0.2 generates the profile verbatim (more restrictive, not less); decision needed: add `(allow process-fork)` to the spec profile, or drop the exec allowlist and route git through another path.

## P0.3 notes (assumptions, not spec edits)

4. **ActionRecord.actor.role has no value for a human-initiated call.** `face undo` (KUI) starts a `capability.undo`
   call, but `Role` only lists core roles. P0.3 records `actor.role = "doer"`; the approval record names the human
   and channel. Adam: add a `user` role, or accept this?
5. **Undo supersedes.** An undo's `started` and `ok` rows both carry `supersedes = <original act_id>` (spec/01 §6 uses
   `supersedes` for both "completion of" and "undo of"). `face explain` shows `undone by` from this.
6. **`kernel.status` (KUI, read-only)** was added for `face status`; spec/00 §8 lists only `kernel.safe_mode` /
   `kernel.shutdown`, which are not implemented yet.
7. **Restart re-present** saves each waiting call under `FACE-Kernel/data/pending/` (0600). After restart the saved
   call is executed only if it re-hashes to the approved `payload_hash`; otherwise an `approval.unrestorable` system
   record is written and nothing runs.
8. **K-CORE sees approvals without `nonce`/`payload_hash`** (`approval.notify`, `audit.explain`), so a compromised
   core cannot even form a decision.

## P0.4 notes (U12 Keychain spike)

9. **Service name.** spec/02 KER-060 says `ai.face.<name>`; spec/00 §12 data table says `ai.face.secrets.<name>`.
   P0.4 uses `ai.face.secrets.<name>` (account `face`). Adam: confirm.
10. **`kSecAttrAccessibleAfterFirstUnlock` (KER-060) needs the data-protection keychain**, which needs a
    `keychain-access-groups` entitlement (provisioning profile). Measured: ad-hoc broker gets `-34018`. Both
    candidates use the legacy login keychain instead. Details in `docs/spikes/u12-keychain-broker.md` finding 4.

## P0.5 notes (face-helper v1)

11. **SEN-T05 hotkey.** The `Control+Alt+M` event tap needs Input Monitoring and is not built in v1. SEN-T05 is
    tested through what the hotkey would call: `senses.pause` from K-CORE (allowed, it narrows), resume only via
    KUI. Pause takes effect in < 1 s; no `context.changed` push after it.
12. **Read-channel status.** SEN-002 says don't reveal which app is denied. The read channel returns
    `{"event": null}` for paused, denylisted and nothing-frontmost alike; only the act channel (kernel) sees
    `denylist_active`. [ASSUMPTION]
13. **`idle`.** ActivityEvent has `idle: bool` with no threshold in the spec; the helper uses ≥ 60 s and also
    reports `idle_s`. [ASSUMPTION]
14. **This VM had all four TCC grants** (Calendars, Reminders, Accessibility, Screen Recording) for processes
    started from the session shell, so the EventKit round trip and SEN-T02 (planted token in a TextEdit window
    title) ran for real here. On Adam's Mac the grants attach to the helper's signature (U-4).
