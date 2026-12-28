# TUI design

## Goal

TidyC opens on a read-only scan. A first-time user should be able to inspect
an item, select it deliberately, preview the effect and cancel a cleanup
without needing to learn shortcuts. Keyboard and pointer input go through
the same policy and execution logic.

## Technology

| Layer | Choice |
|---|---|
| Language | Python |
| TUI framework | Textual |
| Existing CLI | Click remains the primary automation surface |
| Business logic | Reuse `core.scanner`, `core.analyzer`, `core.cleaner`, `core.plan`, `core.audit`, `core.doctor` |

`tui/` must stay a presentation layer. If a behavior needs to be shared with the
CLI, implement it in `core/` first.

## Layout and feedback

The header reports the active task and opens the command menu. Four numbered
shortcuts switch views. The bottom line lists shortcuts for the current view.

| View | First decision | Inspect without acting |
|---|---|---|
| Cleanup | Check a box or use Safe only | Click the item name for advice, path, command and rule |
| Large files | Start a read-only scan, Esc to cancel | Select a name for the full path, advice and coverage |
| Disk history | Capture or choose 7, 30 or 90 days | Review sample dates and the first-to-last folder changes |
| Doctor | Run the check with F5 | Read the recommendation, supporting evidence and hardware information |

Use one flexible name column, fixed risk and size columns and a reserved
scrollbar gutter. Below 78 columns details move under the list. Below 50
columns shorter labels leave room for values. Below 29 rows the wide layout
condenses the header and capacity line to make more room for paths. Keep
three-row buttons at 80 columns by 24 rows. Switch to one-row controls below 23 rows or
in the narrow layout. Scroll long details independently of the list. Show loading,
empty, error and partial states explicitly.

Selection changes update the affected marks and totals immediately. Pointer
press feedback ends on release or leave. Only release on the same checkbox
can toggle it. Full motion adds 90 ms of emphasis to frequent actions and
150 ms to view or task changes. Keep sizes, positions and reported values
exact. The app respects the Windows animation setting, the reduce_motion
configuration and TEXTUAL_ANIMATIONS=none.

The three selection-dependent buttons reuse Textual's stylesheet matches for
their idle states. Hover and focus use normal button handling. An external
style update invalidates the matches, including after a theme or layout
change. Hover colors apply only to enabled controls.

The review list formats only visible items. It keeps the current path or
command in view as the list scrolls. Compose both sheets with their initial
content and final dimensions. Set focus to Cancel or Back before the first
paint. The buttons must stay in place while the sheet opens. A quick quit
can safely interrupt mounting.

## Windows real-terminal compatibility

`tui/terminal.py` configures truecolor before importing Textual. Otherwise a
fresh conhost is classified from its console mode before `WindowsDriver` has
enabled VT output, reducing the theme to 256 colors. An explicit
`TEXTUAL_COLOR_SYSTEM` choice is preserved. Windows release builds pin the
verified Textual and Rich versions through the `release` extra.

Windows uses `≡` for the menu, `√` for completion and checked items, and an
ASCII spinner because the default NSimSun console font lacks the original
menu, check and Braille glyphs. The footer uses `1-4` and omits ellipses from
shortcut labels. Ambiguous-width characters in a full-width bottom row can
make a Chinese conhost scroll and discard the first row. Do not restore `1–4`
or `清理…` there without a real-console regression check.

Ordinary selection and status updates remain incremental. A window resize
schedules one full compositor paint 200 ms after the latest size event, since
conhost can otherwise retain cells from the previous arrangement. Headless
`run_test` checks do not validate this path; visual acceptance requires real
Windows console captures, console-queue keyboard and SGR mouse input, and both
wide and 80×24 windows.

Focused controls use bold text and background changes, never underlined
padding: underlining alignment spaces produces full-width rules above and below
buttons. `run_tui` suspends non-file `StreamHandler` instances so cleanup logs
continue to reach their file without writing over the alternate screen, then
restores the same handlers for CLI use. The Windows console caret is hidden via
`SetConsoleCursorInfo`, reasserted after real frames, and restored with its
original size and visibility when the TUI exits.

## Selection rules

- Start each new scan with nothing selected. Only eligible items count toward the available total.
- Keep the focused row independent of the checked rows. Space and Enter toggle a row in the table. S adds and D removes.
- A replaces the selection with eligible safe items when any exist. N clears it.
- Low and medium risk items need explicit selection. Protected items have no checkbox.
- X uses the same plan and audit path with `Cleaner(dry_run=True)`. Keep the selection after preview.
- Ctrl+X opens a scrollable review with Cancel focused. Esc restores the selected row. Recheck eligibility and selection before dispatch.
- Remove only confirmed completed items. F2 opens the last result, observed free space change when available, and plan and audit locations. Flag retained files, partial failures and interrupted audits.

## Execution rules

Cleanup attempts and saved reports use these paths under the output root.

- `plans/tui-plan-YYYYMMDD-HHMMSS.json`
- `audits/tui-audit-YYYYMMDD-HHMMSS.jsonl`
- `plans/doctor-report-YYYYMMDD-HHMMSS.json`

To request a Windows restore point before real execution, run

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
- add a viewer for individual audit events;
- add rule source/filter controls;
- add plan import/export review;
- add optional LLM summary button for Doctor;
- add app-level settings panel.

