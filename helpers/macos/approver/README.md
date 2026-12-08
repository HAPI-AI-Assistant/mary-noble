# face-approver (Zone 0)

Kernel-owned approval panel (spec/00 §9, ARC-032..038). Minimal AppKit shell for P0.3: lists pending requests from
`approval.list_pending`, shows only kernel-rendered facts (model text is labelled "Mary says"), and sends a
nonce- and hash-bound `approval.respond` with `channel: "approver"` only when a human clicks. T3 and high-attention
approvals ask once more. Escape rejects; there is no keyboard default for Approve.

```sh
swift build -c release
.build/release/face-approver --socket "$KDIR/run/kernel-ui.sock" --token-file "$KDIR/run/ui.token"
.build/release/face-approver --socket … --token-file … --list   # read-only JSON view
```

Not yet: kernel-spawned on demand with the token over stdin (`--token-stdin` is ready for it), push notifications
instead of the 2 s poll, Touch ID step-up (ARC-038, off by default), menu-bar item. Card UX needs Adam's review on a
real Mac (`needs-real-mac`).
