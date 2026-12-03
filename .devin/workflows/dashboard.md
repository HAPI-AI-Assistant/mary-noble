---
description: Generate two markdown dashboards for the current project using an embedded template — a mini snapshot and a normal extended snapshot — and write them into that project's Dashboard/ folder.
---

# /generate-dashboard

Generate markdown dashboard snapshots for the current project. The workflow is self-contained: it includes the dashboard templates inline and does not depend on any external template file.

This workflow is intended for the project-level tree. It creates two files under the current project's `Dashboard/` folder: one mini dashboard and one normal extended dashboard.

---

## Inputs (ask the user — do NOT guess)

Ask the user for each of the following if it is not already clear from the current workspace:

1. **Current project root** — the project folder whose dashboards should be generated.
2. **Timestamp** — the timestamp to embed in the dashboard filename and header. If omitted, use the current local date in `YYYY-MM-DD` format.
3. **Scope note** — optional. If the user wants a narrower or broader dashboard than the default project view, capture that here.

If the current project root is already obvious from the active workspace and open file, you may use it, but only if it is unambiguous. If not, ask.

---

## Embedded template

Use these template structures. Replace placeholders with current project data only; do not invent facts.

```markdown
MINI TEMPLATE
┌──────────────────────────────────────────────────────────────────────────────┐
│ {{dashboard.title}}                                             {{dashboard.date}}     │
│ {{dashboard.owner}}                                   {{dashboard.mode}}     │
└──────────────────────────────────────────────────────────────────────────────┘

┌───────────────────────────────┬──────────────────────────────────────────────┐
│ NOW                           │ TOP 3                                        │
├───────────────────────────────┼──────────────────────────────────────────────┤
│ {{mini.now.title}}            │ {{mini.top_1.title}}                         │
│ {{mini.now.line_1}}           │ {{mini.top_1.bar}}                           │
│ {{mini.now.line_2}}           │ {{mini.top_1.note}}                          │
│ {{mini.now.line_3}}           │                                              │
│ {{mini.now.line_4}}           │ {{mini.top_2.title}}                         │
│ {{mini.now.line_5}}           │ {{mini.top_2.bar}}                           │
│ {{mini.now.line_6}}           │ {{mini.top_2.note}}                          │
│ {{mini.now.line_7}}           │                                              │
│ {{mini.now.line_8}}           │ {{mini.top_3.title}}                         │
│ {{mini.now.line_9}}           │ {{mini.top_3.bar}}                           │
│ {{mini.now.line_10}}          │ {{mini.top_3.note}}                          │
└───────────────────────────────┴──────────────────────────────────────────────┘

┌───────────────────────────────┬──────────────────────────────────────────────┐
│ DEADLINES                     │ WATCHLIST                                    │
├───────────────────────────────┼──────────────────────────────────────────────┤
│ {{mini.deadline_1}}           │ {{mini.watch_1.title}}                       │
│ {{mini.deadline_2}}           │ {{mini.watch_1.bar}}                         │
│ {{mini.deadline_3}}           │ {{mini.watch_1.note}}                        │
│ {{mini.deadline_4}}           │ {{mini.watch_2.title}}                       │
│ {{mini.deadline_5}}           │ {{mini.watch_2.bar}}                         │
│ {{mini.deadline_6}}           │ {{mini.watch_2.note}}                        │
└───────────────────────────────┴──────────────────────────────────────────────┘

┌──────────────────────────────────────────────────────────────────────────────┐
│ FOOTER                                                                       │
├──────────────────────────────────────────────────────────────────────────────┤
│ {{mini.footer.sources}}                                                     │
│ {{mini.footer.refresh}}                                                     │
│ {{mini.footer.note}}                                                        │
└──────────────────────────────────────────────────────────────────────────────┘
```

EXTENDED TEMPLATE
```markdown
┌─ {{dashboard.title}} ─────────────────────────────────── {{dashboard.date}} ─┐
│  {{dashboard.owner}}                                        {{dashboard.mode}} │
└───────────────────────────────────────────────────────────────────────────────┘

┌─ AT A GLANCE ────────────────────────────────────────────────────────────────┐
│                                                                               │
│   PROJECT              PHASE         HEAT   CLOCK        CONTRACT             │
│   ───────────────────  ───────────   ────   ──────────   ────────             │
│   {{project_1.name}}   {{project_1.phase}}   {{project_1.heat}}   {{project_1.clock}}   {{project_1.contract}} │
│   {{project_2.name}}   {{project_2.phase}}   {{project_2.heat}}   {{project_2.clock}}   {{project_2.contract}} │
│   {{project_3.name}}   {{project_3.phase}}   {{project_3.heat}}   {{project_3.clock}}   {{project_3.contract}} │
│   {{project_4.name}}   {{project_4.phase}}   {{project_4.heat}}   {{project_4.clock}}   {{project_4.contract}} │
│   {{project_5.name}}   {{project_5.phase}}   {{project_5.heat}}   {{project_5.clock}}   {{project_5.contract}} │
│   {{project_6.name}}   {{project_6.phase}}   {{project_6.heat}}   {{project_6.clock}}   {{project_6.contract}} │
│   {{project_7.name}}   {{project_7.phase}}   {{project_7.heat}}   {{project_7.clock}}   {{project_7.contract}} │
│                                                                               │
│   Heat  = {{legend.heat}}                                                     │
│   Clock = {{legend.clock}}                                                    │
│   ▲▲▲   = {{legend.urgent}}                                                   │
│                                                                               │
└───────────────────────────────────────────────────────────────────────────────┘

┌─ DEADLINE WALL ─────────────────────────────────────── {{deadline.project}} ─┐
│                                                                               │
│         now                 +2w                 +4w                 +6w       │
│   ──────┼───────────────────┼───────────────────┼───────────────────┼───      │
│         │                                                                     │
│   {{deadline_1.date}} {{deadline_1.bar}}  {{deadline_1.name}} {{deadline_1.note}} │
│   {{deadline_2.date}} {{deadline_2.bar}}  {{deadline_2.name}} {{deadline_2.note}} │
│   {{deadline_3.date}} {{deadline_3.bar}}  {{deadline_3.name}} {{deadline_3.note}} │
│   {{deadline_4.date}} {{deadline_4.bar}}  {{deadline_4.name}} {{deadline_4.note}} │
│   {{deadline_5.date}} {{deadline_5.bar}}  {{deadline_5.name}} {{deadline_5.note}} │
│                                                                               │
│   days-to-primary:   {{deadline.days_to_primary}}                             │
└───────────────────────────────────────────────────────────────────────────────┘

┌─ 1 · {{section_1.title}} ───────────────────────── phase: {{section_1.phase}} ─┐
│                                                                               │
│   NEXT STEP    {{section_1.next_step}}                                        │
│                                                                               │
│   BOTTLENECK   {{section_1.bottleneck_1}}                                     │
│                {{section_1.bottleneck_2}}                                     │
│                {{section_1.bottleneck_3}}                                     │
│                                                                               │
│   WHY          {{section_1.why_1}}                                            │
│                {{section_1.why_2}}                                            │
│                                                                               │
│   FILES        {{section_1.file_1}}                                           │
│                {{section_1.file_2}}                                           │
│                {{section_1.file_3}}                                           │
└───────────────────────────────────────────────────────────────────────────────┘

┌─ 2 · {{section_2.title}} ───────────────────────── phase: {{section_2.phase}} ─┐
│                                                                               │
│   NEXT STEP    {{section_2.next_step}}                                        │
│                                                                               │
│   BOTTLENECK   {{section_2.bottleneck_1}}                                     │
│                {{section_2.bottleneck_2}}                                     │
│                                                                               │
│   OPEN Q       {{section_2.open_question}}                                    │
│                                                                               │
│   WHY          {{section_2.why_1}}                                            │
│                {{section_2.why_2}}                                            │
│                                                                               │
│   FILES        {{section_2.file_1}}                                           │
└───────────────────────────────────────────────────────────────────────────────┘

┌─ 3 · {{section_3.title}} ─────────────────────── phase: {{section_3.phase}} ─┐
│                                                                               │
│   DEPLOYED     {{section_3.deployed_1}}                                       │
│                {{section_3.deployed_2}}                                       │
│                                                                               │
│   NEXT STEP    {{section_3.next_step_1}}                                      │
│                             {{section_3.next_step_2}}                          │
│                                                                               │
│   BOTTLENECK   {{section_3.bottleneck_1}}                                     │
│                {{section_3.bottleneck_2}}                                     │
│                                                                               │
│   WHY          {{section_3.why_1}}                                            │
│                                                                               │
│   FILES        {{section_3.file_1}}                                           │
│                {{section_3.file_2}}                                           │
└───────────────────────────────────────────────────────────────────────────────┘

┌─ 4 · {{section_4.title}} ─────────────────────── phase: {{section_4.phase}} ─┐
│                                                                               │
│   CURRENT      {{section_4.current_1}}                                        │
│                {{section_4.current_2}}                                        │
│                                                                               │
│   NEXT STEP    {{section_4.next_step_1}}                                      │
│                {{section_4.next_step_2}}                                      │
│                                                                               │
│   BOTTLENECK   {{section_4.bottleneck_1}}                                     │
│                {{section_4.bottleneck_2}}                                     │
│                                                                               │
│   WHY          {{section_4.why_1}}                                            │
│                {{section_4.why_2}}                                            │
│                                                                               │
│   FILES        {{section_4.file_1}}                                           │
└───────────────────────────────────────────────────────────────────────────────┘

┌─ 5 · {{section_5.title}} ─────────────── phase: {{section_5.phase}} ──────────┐
│                                                                               │
│   {{section_5.item_1_label}}         {{section_5.item_1_note_1}}              │
│                {{section_5.item_1_note_2}}                                    │
│                                                                               │
│   {{section_5.item_2_label}}         {{section_5.item_2_note_1}}              │
│                {{section_5.item_2_note_2}}                                    │
│                                                                               │
│   {{section_5.shared_bottleneck_1}}                                          │
│   {{section_5.shared_bottleneck_2}}                                          │
│                                                                               │
│   {{section_5.decision_1}}                                                   │
│   {{section_5.decision_2}}                                                   │
│                                                                               │
└───────────────────────────────────────────────────────────────────────────────┘

┌─ 6 · {{section_6.title}} ────────────────────────────────────────────────────┐
│                                                                               │
│   {{section_6.item_1}}                                                       │
│   {{section_6.item_2}}                                                       │
│   {{section_6.item_3}}                                                       │
│                                                                               │
└───────────────────────────────────────────────────────────────────────────────┘

┌─ PRESSURE MAP ──────────────────────────────────────────────────────────────┐
│                                                                               │
│   pulling NOW           {{pressure_1}}                                        │
│                         {{pressure_2}}                                        │
│                         {{pressure_3}}                                        │
│                                                                               │
│   should-pull, doesn't  {{pressure_4}}                                        │
│                         {{pressure_5}}                                        │
│                                                                               │
└───────────────────────────────────────────────────────────────────────────────┘

┌─ FOOTER ────────────────────────────────────────────────────────────────────┐
│  read:     {{footer.read}}                                                   │
│  omitted:  {{footer.omitted}}                                                │
│  refresh:  {{footer.refresh_1}}                                              │
│              {{footer.refresh_2}}                                             │
│              {{footer.refresh_3}}                                             │
└───────────────────────────────────────────────────────────────────────────────┘
```

---

## Steps

### 1. Resolve the current project

- Determine the current project root from the user's chosen scope or the active workspace.
- Read that project's `README.md`, `background.md`, `status.md`, and `roster.md` if they exist.
- If the scope is ambiguous, ask before writing.

### 2. Build the snapshots

- Fill both templates with current project facts only.
- Keep both dashboards honest about missing information.
- Leave fields blank or mark them as unknown if the project does not provide the data.
- Keep both outputs in markdown and preserve the ASCII layout.

### 3. Write the files

- Create the project's `Dashboard/` folder if needed.
- Write the mini snapshot as `YYYY-MM-DD_HHMM_mini.md`.
- Write the normal snapshot as `YYYY-MM-DD_HHMM.md`.
- If the user requests a different timestamp format, apply it consistently to both filenames and both headers.
- Use the timestamp in both dashboard headers too.

### 4. Report back

- Give the user both output paths.
- State which inputs were used.
- Call out any fields that were left blank because the project did not declare them.

---

## Constraints

1. Keep both dashboards as markdown files.
2. Do not depend on an external template file.
3. Do not invent facts or fill blanks with assumptions.
4. Do not write outside the current project's `Dashboard/` folder.
5. Do not convert the workflow into HTML or another rendering medium.
6. If the current project cannot be resolved, stop and ask for clarification.
