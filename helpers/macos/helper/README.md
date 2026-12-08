# face-helper (Zone 0, spec/05 §3.1)

Holds the macOS privacy grants. The kernel spawns it with two inherited socketpairs (ARC-010):

| Channel | Who holds it | Methods |
|---|---|---|
| read (`--read-fd`) | core | `context.now`, `eventkit.read`, `helper.status`; pushes `context.changed` (≥ 1 s apart) |
| act (`--act-fd`) | kernel only | `eventkit.write`, `senses.pause`, `senses.resume`, `helper.configure`, `helper.status`, `tcc.self_test` |

The helper itself refuses a method on the wrong channel (SEN-001). Denylisted apps/URLs produce no event at all
(SEN-002); titles/URLs are scrubbed before they leave (SEN-020, same rules as `core/senses/scrub.py`).

```sh
swift build -c release --package-path helpers/macos/helper
swift test --package-path helpers/macos/helper
.build/release/face-helper --self-test            # per-permission TCC status, never prompts
.build/release/face-helper --request-permissions  # Adam, once: shows the macOS prompts
```

Not in v1: browser URL (S0 `url`), S1 OCR, S2 screenshots, the `Control+Alt+M` hotkey event tap. TCC grants
attach to the code signature, so an ad-hoc rebuild may reset them (U-4) — same signing decision as U12.
