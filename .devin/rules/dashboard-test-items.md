# Dashboard rule — test items (Mary Noble)

When generating Mary Noble dashboards, the "What needs me to test" section curates for excitement:

- Show only things that are **cool to try** — tangible, interactive, novel: talk to Mary, watch the HUD move, cancel a task mid-flight, hear a new voice, trigger an approval card.
- Never list boring verification chores: lint, CI reruns, spec checks, config validation, "confirm the file exists", re-running a test suite.
- Frame each item as a one-line experience ("Say X, watch Y happen"), not as a test procedure with steps.
- If only boring items exist, write "nothing fun to test right now" and point at the nearest upcoming cool thing, linked.

## Reports too
Session closing reports end with the cool testable thing when one exists — never with git/CI mechanics. Git state is one line in the middle at most; if there's no human decision needed, it's not a blocker and not the headline.
