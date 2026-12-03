# Dashboard v2 — HTML

> The same dashboard contract, rendered as a self-contained HTML file.

---

## What It Extends

[`Dashboard.md`](./Dashboard.md) defines the dashboard as a file: specified at any level, generated on demand, stored in the tree, snapshot-not-stream.

Dashboard v2 keeps every one of those properties. It only changes the **rendering medium**: instead of ASCII art in a Markdown file, the artifact is a single `.html` file that opens in a browser.

Everything else — the specification dial, the template inheritance, the generation workflow, the snapshot semantics — is unchanged.

---

## Why HTML

ASCII is the lowest common denominator. HTML is the next one up that is still a single file, still offline-first, still auditable.

An HTML dashboard can carry:

- **Layout** — grids, columns, responsive breakpoints
- **Typography** — hierarchy beyond box-drawing characters
- **Colour** — categorical, sequential, diverging
- **Simple charts** — inline SVG bars, sparklines, heatmaps
- **Interactivity** — toggles, tabs, collapsible sections, client-side filtering

…without a server, without a build step, without a package manager. One file. Open it.

---

## The Self-Contained Constraint

A Dashboard v2 artifact is a **single `.html` file** with no external dependencies. No CDN links, no local assets, no separate stylesheet. Everything is inline.

- CSS lives in a single `<style>` block.
- JavaScript, if any, lives in a single `<script>` block.
- Images, if any, are inlined as base64 or SVG.
- Fonts, if needed, are the user's system fonts — no web-font downloads.

The test is simple: the file must render correctly with the network disabled. If it does not, it is not a dashboard; it is an application.

This preserves the Repo Prompting contract: a dashboard remains a portable, auditable, Git-diffable artifact.

---

## Specification Levels

Identical to `Dashboard.md`:

**Fully specified.** A template HTML file with placeholders. The model fills the slots. Layout and styling are fixed.

**Partially specified.** Section names, field lists, perhaps a colour palette. The model chooses layout and chart types.

**Intent-only.** A sentence. The model picks the content, the layout, the styling, and the interactivity — within the self-contained constraint.

The same template file may exist in two renderings side by side: `templates/project_status.ascii` and `templates/project_status.html`. A workflow chooses which one to invoke.

---

## Templates

HTML templates are HTML files with placeholders. The placeholder syntax matches the ASCII convention — `{{path.to.field}}` — and is resolved at generation time.

```html
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>{{project.name}} — Status</title>
  <style>
    :root { --fg: #111; --muted: #666; --accent: #0a84ff; --bg: #fafafa; }
    body { font: 14px/1.5 -apple-system, system-ui, sans-serif;
           color: var(--fg); background: var(--bg); margin: 2rem; }
    .grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 1rem; }
    .card { background: #fff; border: 1px solid #eee; border-radius: 8px; padding: 1rem; }
    .muted { color: var(--muted); }
    .bar { height: 6px; background: #eee; border-radius: 3px; overflow: hidden; }
    .bar > span { display: block; height: 100%; background: var(--accent); }
  </style>
</head>
<body>
  <h1>{{project.name}}</h1>
  <p class="muted">Phase: {{project.phase}} · Updated {{project.updated_at}}</p>

  <div class="grid">
    <section class="card">
      <h2>Blockers ({{blockers.count}})</h2>
      {{blockers.list | html_ul}}
    </section>
    <section class="card">
      <h2>Progress</h2>
      <div class="bar"><span style="width: {{project.progress_pct}}%"></span></div>
      <p class="muted">{{project.progress_pct}}%</p>
    </section>
    <section class="card">
      <h2>Next step</h2>
      <p>{{project.next_step}}</p>
    </section>
  </div>
</body>
</html>
```

Templates inherit down the tree exactly as in `Dashboard.md`. A root-level template provides the house style; a project may override it with a domain-specific variant.

---

## Generation

The workflow is identical to the ASCII case, with one extra step: **validation**.

1. **Resolve the specification** — template, partial spec, or intent sentence.
2. **Gather the inputs** — read the files referenced by the spec or chosen by the model.
3. **Render** — call the model to produce the HTML document.
4. **Validate** — confirm the artifact parses as HTML, contains no external references, and opens without network.
5. **Write** — save as a dated file under `dashboards/`.

```
/Code/WorkPlaces/Acme/dashboards/
├── 2026-04-17_project_status.html
├── 2026-04-17_project_status.md     ← ASCII counterpart, same snapshot
└── 2026-04-10_project_status.html
```

A snapshot may be rendered in both ASCII and HTML from the same inputs. They are the same dashboard in two media; neither is canonical.

---

## What Goes In

The criteria are unchanged from `Dashboard.md`: **relevance, recency, compression, honesty**.

HTML adds one concern: **restraint**. The medium permits more than it should use. A dashboard that exploits every available visual affordance is not more useful — it is harder to read. The default is a plain document with clear hierarchy. Charts and interactivity enter only when they earn their place.

The anti-pattern is the dashboard that looks like a product demo. The target is the dashboard that looks like a well-typeset report.

---

## Interactivity — Where the Line Is

Client-side interactivity is allowed when it helps the reader explore the same snapshot from different angles. It is not allowed to fetch new data, mutate the artifact, or communicate with anything external.

Acceptable:

- Collapsible sections, tabs, sort/filter on a rendered table
- Toggling between a chart and its underlying numbers
- Highlighting related rows on hover

Not acceptable:

- `fetch()`, `XMLHttpRequest`, WebSockets
- Local-storage writes that alter what the next visitor sees
- Embedded iframes pointing at third-party content

The dashboard is a snapshot. Interactivity that changes what the snapshot *is* violates the contract.

---

## Principles

**Same contract, richer medium.** HTML does not earn new privileges. It still produces a file, still snapshots a moment, still lives in the tree, still diffs in Git.

**Self-contained or not a dashboard.** The network-disabled test is absolute. External dependencies turn an artifact into an application.

**Two renderings, one truth.** ASCII and HTML may coexist for the same snapshot. The ASCII version remains the baseline — readable in any context, diffable in plain text, safe under every future toolchain.

**Restraint over capability.** The medium permits visual richness; the dashboard uses only what it needs. Density serves comprehension, not impression.

**Interactivity is exploration, not mutation.** A reader may rearrange what they see. They may not change what the file is.

---

> ASCII is the dashboard you can trust.
> HTML is the dashboard you can show.
> Both are files. Neither is a service.
