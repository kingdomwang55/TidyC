# TUI user guide

TUI 是 TidyC 的默认用户界面。下载 release zip 后，双击 `tidyc.exe`
即可打开；在命令行里直接运行 `tidyc` 也会进入同一个界面。

The TUI is the default user interface for TidyC. In the Windows release zip,
double-click `tidyc.exe` to open it. From a terminal, running `tidyc` without
arguments opens the same interface.

Start the TUI from a terminal:

```bash
tidyc
tidyc tui
```

Optional:

```bash
tidyc tui --min-size 200
tidyc tui --restore-point
```

## First screen

The app has four tabs. Press L or use the top-right language button. Launch with tidyc --lang en tui or tidyc --lang zh tui for a one-session override.

- **Disk history** shows C: usage and directory changes. Choose 7, 30 or 90 days ending at the latest snapshot. Capture runs a fresh scan. Refresh reloads local history without scanning. The chart follows sample order, with the newest point on the right. The table shows the latest sample first. A positive change means more space used.
- **空间趋势** 按采集顺序显示 C 盘用量。点击“采集快照”会重新扫描，点击“刷新历史”只重读本地记录。至少两次快照后才显示增减。只有首尾均出现的目录参与比较。

- **Large files** scans C: on demand. Cancel at any time. Results are read-only and show up to 200 files of at least 500 MiB. Permission errors indicate partial coverage.

- **Cleanup**: scan C drive/AppData, review cleanup actions, dry-run or execute.
- **Doctor**: assess whether the workstation is suitable for intensive AI coding.

The Cleanup tab scans and analyzes your system on startup. This can take a
minute on a large C drive.

The upper-left menu opens the command palette. The toolbar and bottom row show keyboard shortcuts.

After analysis, the table shows:

- whether the row is selected;
- risk (`safe`, `low`, `medium`, `high`);
- estimated size;
- planned operation;
- source (`rule`, `heuristic`, or `llm`);
- name and reason.

The summary bar shows the selected action count and **Selected reclaim**, which
is the estimated space that selected executable cleanup actions would release.
Rows are not selected automatically after scanning. Even `safe` rows require an
explicit user action such as **Select safe**.

## Keyboard shortcuts

| Key | Action |
|---|---|
| `r` | Rescan Cleanup |
| `F5` | Run Doctor |
| `s` | Select current row |
| `Space` / `Enter` | Toggle current row |
| `a` | Select safe rows |
| `d` | Deselect current row |
| `n` | Deselect all rows |
| `x` | Dry-run selected rows |
| `Ctrl+X` | Execute selected rows |
| `q` | Quit |

## Buttons

- **Rescan**: scan and analyze again.
- **Select row**: add the current row to the selection.
- **Select safe**: select safe cleanup rows.
- **Deselect row**: remove the current row from the selection.
- **Deselect all**: clear every selected row.
- **Dry-run selected**: write plan/audit and simulate execution.
- **Execute selected**: execute selected rows for real.

Doctor tab buttons:

- **Run doctor**: collect hardware/performance signals and build a workstation report.
- **Save JSON**: write the doctor report to `plans/doctor-report-YYYYMMDD-HHMMSS.json`.
- **Open Cleanup**: switch back to the Cleanup tab.

Doctor shows:

- score and verdict;
- key evidence such as machine model, CPU, memory, C drive, and NVMe status;
- bottleneck findings with severity, evidence, and recommendation;
- software optimization plan;
- hardware upgrade plan.

## Safety notes

- `high` and `skip` rows cannot be selected.
- Real execution writes a plan file and audit log.
- Deleted files go through the Windows Recycle Bin via `send2trash`.
- If `send2trash` is missing, deletion is refused.
- If launched with `--restore-point`, the TUI will try to create a Windows
  restore point before real execution.

## Output files

The TUI writes:

- `plans/tui-plan-YYYYMMDD-HHMMSS.json`
- `audits/tui-audit-YYYYMMDD-HHMMSS.jsonl`
- `plans/doctor-report-YYYYMMDD-HHMMSS.json`

使用审计日志可以查看本次尝试了什么、哪些操作成功，以及如何从 Windows 回收站恢复删除项。完整恢复步骤，包括迁移回滚和 Windows 系统还原，见 [恢复指南 / Recovery guide](recovery.md)。

Use the audit log to see what was attempted, what succeeded, and how to restore
deleted items from the Recycle Bin. For full recovery steps, including migration
rollback and Windows System Restore, see [恢复指南 / Recovery guide](recovery.md).
