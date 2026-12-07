# U12 spike: Keychain broker — recommendation (P0.4)

**Status:** recommendation for Adam. **The final path is Adam's decision** (spec/15 P0.4, cloud/P0-session-brief.md).
Both candidates are implemented behind one kernel interface (`kernel/secrets`), so either can be switched on
without code changes elsewhere.

## Question (spec/16 U12, spec/00 U-12, spec/02 KER-060/061)

Can the Python kernel keep API keys in the Keychain so that **only the kernel/helper** can read them, without
prompts that block a headless service? Candidates:

| | A — `security` CLI (KER-061 fallback) | B — signed Swift broker (`helpers/macos/keychain-broker`) |
|---|---|---|
| Who touches the Keychain | the kernel spawns `/usr/bin/security` per operation | a long-lived kernel-spawned Swift child, framed JSON-RPC over stdio |
| Who the item ACL trusts | `/usr/bin/security` (Apple-signed, used by everything) | that broker binary's code signature |
| Kernel code | `SecurityCliStore` | `HelperBrokerStore` |

## What was measured

`python tools/spikes/u12_measure.py --prompt-probe` on this session's macOS VM (macOS 26.6.2, arm64, throwaway
keychain, ad-hoc signed broker, synthetic canary value). Raw output: [`u12-results-vm.json`](u12-results-vm.json).

| Measurement | A — security CLI | B — Swift broker |
|---|---|---|
| `get` latency, median / p95 (20 rounds) | 11.5 / 13.7 ms | 0.35 / 0.57 ms (warm); 8.0 ms first call incl. spawn |
| `set` latency, median / p95 | 13.2 / 15.5 ms | 2.3 / 3.4 ms |
| ACL "decrypt" trusted apps | `/usr/bin/security` | `…/face-keychain-broker` only |
| Item read by an **unrelated user process** (runs `/usr/bin/security`) | **read the value, no prompt** | n/a — see next row |
| Broker item read via `security find-generic-password` | — | **blocked**: Keychain dialog, killed after 8 s |
| Broker item read by the **same broker rebuilt** (debug → release) | — | **refused** (`-25293`): ad-hoc ACL is bound to the cdhash |
| Data-protection keychain (`kSecAttrAccessibleAfterFirstUnlock`, KER-060) | not available to `security` | **`-34018` missing entitlement** (needs `keychain-access-groups` + provisioning profile) |
| Value in argv? | no (`security -i` reads the command on stdin) | no (stdin frame) |
| Value restrictions | printable ASCII, no `"` or `\` (stdin quoting) | none (UTF-8) |

Signature of the broker as built here: `flags=0x2(adhoc)`, designated requirement `cdhash H"…"`.

## Findings

1. **A gives no isolation from other user processes.** Any process that can exec `/usr/bin/security` reads the
   key silently. Core and workers cannot (core.sb and worker.sb deny that exec; tested in P0.2), but any other app
   or script running as Adam can. This is weaker than spec/00's "ACL = kernel/helper signing identities".
2. **B gives real isolation**: other binaries get a Keychain dialog (which Adam would see and can deny) or, with
   interaction disabled, a hard error. Nothing reads the key silently.
3. **B with ad-hoc signing breaks on every rebuild**: the ACL is pinned to the cdhash, so a rebuilt broker cannot
   read its own items. With a stable signing identity (Developer ID, or a local self-signed code-signing cert),
   the designated requirement is identity-based and survives rebuilds. **Not measurable on this VM** (no
   certificate; `needs-real-mac`).
4. **KER-060's `kSecAttrAccessibleAfterFirstUnlock` is a data-protection-keychain attribute**; using that
   keychain needs an entitlement that ad-hoc and plain Developer ID command-line tools do not have. Both
   candidates therefore use the legacy (file-based) login keychain, which has no "after first unlock" class: the
   item is readable while the login keychain is unlocked. Spec conflict, noted for Adam.
5. **Prompts on a headless kernel**: B with user interaction disabled never prompts; a refused read fails the call
   with `cap.failed` (spec/02 §11 "never falls back to plaintext"). A never prompts because `security` is always
   trusted, which is why finding 1 holds.
6. Latency is irrelevant at the kernel's call rates (a few secrets per capability call); B is faster.

## Recommendation (for Adam to accept or change)

**B — the Swift broker — signed with a stable identity**, as spec/00 Q19 anticipated. Options for the identity, in
order of preference:

1. Adam's Apple Developer ID (if he has one): survives rebuilds, also fixes U-04 (TCC grants) for the helper.
2. A local self-signed code-signing certificate created once in Keychain Access: survives rebuilds; no Apple
   account needed. Its private key sits in the login keychain.
3. Ad-hoc (as built here): works until the next rebuild, then needs a re-ACL step: the install script deletes and
   re-stores the keys via `face secret set` after each broker rebuild.

Keep **A** only as the documented bootstrap/fallback (KER-061) and accept finding 1 explicitly if it is used.

When the helper (P0.5) exists, fold the broker into it as `secret.get/set/delete/list` on K-HELPER-ACT (KER-061);
the stdio framing and method names here are the same, so `HelperBrokerStore` only changes transport.

## Needs Adam / a real Mac

- Choose A or B, and the signing identity for B (finding 3).
- Re-run `tools/spikes/u12_measure.py --default-keychain --prompt-probe` on the Mac with the chosen identity:
  check that a rebuilt broker still reads its items, and that the login keychain behaves like the throwaway one.
- Accept finding 4 (no AfterFirstUnlock without a provisioning profile), or decide to get one.

## What is wired now

- `Kernel(secret_store=…)` takes either store. A capability that declares `secrets = ["x"]` gets only `x`, fetched
  per call; a missing secret fails the call (`cap.failed`), never a plaintext fallback. The action record lists
  `secret x used`, never the value; outputs are scrubbed of secret values before the audit write (KER-062).
- KUI `secret.set` / `secret.list` / `secret.delete`; `face secret set <name>` reads the value from stdin (hidden
  prompt on a terminal), never argv. Each set/delete writes a `system` audit record with the name only.
- No store is chosen by default: with `secret_store=None` capabilities needing secrets fail closed.
