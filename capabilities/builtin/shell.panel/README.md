# shell.panel

Canonicalizes panel commands for Mary's floating webview windows (the merged HOVER panels).
The worker validates only; core dispatches `ui.panel.command` on the bus and the shell actuates,
reporting `ui.panel.outcome`. `q` (youtube search) resolution and duplicate-open suppression are
execution-side, in the shell — as in legacy `server/browser.py`.

Out of scope in v1 (follow-ups, not silent gaps): `html`/pages.publish (spec/14 splits it into its
own capability), undo of open/navigate/close (bus-actuated capabilities have no undo dispatch path
yet — same kernel/core gap as shell.hud).
