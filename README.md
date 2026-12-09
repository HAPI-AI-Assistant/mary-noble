# Mary Noble

> Local-first macOS AI assistant with a face and a voice: it sees what you work on, manages calendar/reminders/notes, and can grow new capabilities and edit its own code through a gated, human-approved pipeline. Full ideal-state design in [SPEC.md](./SPEC.md).

---

## Naming

- **Mary Noble** — the assistant's persona (the one you talk to).
- **FACE** — the shell/avatar app.
- **H.A.P.I.** — the overall system / research direction (parent: [AI/Assistant](../roster.md)).

## Quick links

- [SPEC.md](./SPEC.md) — the ideal-version system specification (Draft v0.2, 2026-12-03). Read this first.
- [Background](./background.md) — context an agent needs before touching anything here.
- [Status](./status.md) — current phase, blockers, next step.
- [Roster](./roster.md) — codebases and notes that belong to this project.

## Prior implementation

The existing codebase at [`AI/Assistant/Face`](../Face/) is the **previous working version** — especially its hover panels (HOVER) and how they are shown on macOS, which was tricky to get right. Reuse that experience; do not rediscover it. SPEC.md §14 maps today's code to the ideal architecture.

## Parent

- Category: [AI/Assistant](../roster.md)
- Root: [Adam Gy. Nemes](../../Adam%20Gy.%20Nemes.md)

---

*Generated from `Engine/ProjectTemplate`. Conformance is free; divergence is visible.*

## Development

Python 3.12 (kernel/core). From the repo root:

```sh
python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/python tools/check_spec.py        # spec/01 §16 self-check
.venv/bin/python tools/gen_schemas.py       # regenerate schemas/models/migrations from spec/01
.venv/bin/python tools/gen_schemas.py --check
.venv/bin/pytest
.venv/bin/python -m evals.runner             # deterministic golden behavior evals
.venv/bin/python -m evals.runner --live      # include optional live-local-model evals
```

Kernel tests under `tests/kernel/` run real sandboxed workers via `/usr/bin/sandbox-exec` (macOS only; skipped elsewhere).

`face` (installed by `pip install -e .`) is the KUI command-line client: `face status`, `face approvals`,
`face approve|reject <apr_id>`, `face audit [verify]`, `face explain <act_id>`, `face undo <act_id>`,
`face what-do-you-know --vault <path>`. Point it at a kernel with `--kernel-dir` or `FACE_KERNEL_DIR`.
Commands from later packages (`wipe`, `secret`, `replay`, `reindex`, `audit purge`) say so and exit 2.
The Zone 0 approver panel is a Swift package in `helpers/macos/approver/` (`swift test --package-path …`).
`helpers/macos/helper/` is `face-helper` (Zone 0: S0 context, EventKit, scrubber, TCC self-test).
`face secret set|list|delete` manage Keychain keys (the value is read from stdin). The two U12 Keychain broker
candidates and the recommendation are in `docs/spikes/u12-keychain-broker.md`; the choice is Adam's.
Synthetic capabilities for them live in `tests/fixtures/capabilities/`. Tests marked `needs_real_mac` are xfailed on the VM.

`kernel/face_schemas/{json,models}`, `core/schemas/` and `migrations/` are generated from `spec/01-data-model.md`; never edit them by hand.
