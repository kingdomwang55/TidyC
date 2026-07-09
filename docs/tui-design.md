# TUI design

## Goal

The Textual TUI is a safety cockpit for `TidyC`. It should make the
cleanup flow and workstation doctor report easier to inspect, without
duplicating business logic.

The TUI is intentionally advisor-first:

- scan and analyze first;
- show every proposed action with risk and reason;
- select actions explicitly;
- write a plan and audit log before/after execution;
- show workstation bottlenecks from `core.doctor`;
- keep real execution behind a deliberate shortcut.

## Technology

| Layer | Choice |
|---|---|
| Language | Python |
| TUI framework | Textual |
| Existing CLI | Click remains the primary automation surface |
| Business logic | Reuse `core.scanner`, `core.analyzer`, `core.cleaner`, `core.plan`, `core.audit`, `core.doctor` |

`tui/` must stay a presentation layer. If a behavior needs to be shared with the
CLI, implement it in `core/` first.

## Layout

```text
Visible Header menu plus title/action bar
TabbedContent:
  Cleanup tab:
    Summary panel: disk state, action count, selected count, selected reclaim MB, plan/audit paths
    Main area:
      left: action DataTable
      right: selected action detail panel
    Buttons: Rescan, Select row, Select safe, Deselect row, Deselect all, Dry-run selected, Execute selected
  Doctor tab:
    Summary panel: score, verdict, saved report path
    Main area:
      left: finding DataTable
      right: key evidence, selected finding, software plan, hardware plan
    Buttons: Run doctor, Save JSON, Open Cleanup
Footer: keyboard shortcuts
```

Action table columns:

- selected marker
- risk
- size
- action
- source
- name
- reason

## Selection rules

- Nothing is selected automatically after scanning.
- `safe` actions are selected only when the user invokes `Select safe`.
- `Select row` adds the current row to the selection.
- Current row selection can be toggled with Space/Enter.
- `Deselect row` removes only the current row from the selection.
- `Deselect all` clears the whole selection.
- `low` and `medium` require explicit selection.
- `high` and `skip` actions cannot be selected.
- Dry-run uses the same execution path as real execution, with `Cleaner(dry_run=True)`.

## Execution rules

Execution writes:

- `plans/tui-plan-YYYYMMDD-HHMMSS.json`
- `audits/tui-audit-YYYYMMDD-HHMMSS.jsonl`
- `plans/doctor-report-YYYYMMDD-HHMMSS.json`

Real execution can optionally create a Windows restore point when launched with:

```bash
tidyc tui --restore-point
```

The TUI currently executes cleanup actions only. Migration remains available in
the CLI because it has more preconditions and path-specific decisions.

## Non-goals for MVP

- rule editor;
- LLM configuration UI;
- automatic undo;
- disk treemap;
- full GUI packaging;
- migration execution UI.

## Future directions

- add a migration tab with process status checks;
- add audit log viewer;
- add rule source/filter controls;
- add plan import/export review;
- add optional LLM summary button for Doctor;
- add app-level settings panel.

