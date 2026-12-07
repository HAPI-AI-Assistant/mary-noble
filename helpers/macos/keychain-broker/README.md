# face-keychain-broker (U12 spike, candidate B)

Swift binary that owns the Keychain items holding Mary's keys: generic passwords, service `ai.face.secrets.<name>`,
account `face`, ACL trusting only this binary's code signature. The kernel spawns it and speaks framed JSON-RPC
over stdin/stdout (`secret.get/set/delete/list`, `broker.info`, `broker.probe_data_protection`). User interaction
is disabled, so a refused access is an error, never a dialog.

Findings and the recommendation: [`docs/spikes/u12-keychain-broker.md`](../../../docs/spikes/u12-keychain-broker.md).
Built ad-hoc signed here, which pins the ACL to the cdhash, so every rebuild loses access to its old items. A stable
signing identity is Adam's decision. When the helper lands (P0.5), this folds into it on K-HELPER-ACT (KER-061).

```sh
swift build -c release --package-path helpers/macos/keychain-broker
```
