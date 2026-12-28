# TUI user guide

TUI 是 TidyC 的默认用户界面。下载 release zip 后，双击 `tidyc.exe`
即可打开；在命令行里直接运行 `tidyc` 也会进入同一个界面。

The TUI is the default user interface for TidyC. In the Windows release zip,
double-click `tidyc.exe` to open it. From a terminal, running `tidyc` without
arguments opens the same interface.

Windows Terminal is recommended. The traditional Windows console is also
supported: it uses compatible `≡` / `√` markers and an ASCII activity spinner.
The interface keeps the same controls and selection behavior in both terminals.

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

## 第一次使用

1. **先看**　启动后自动扫描。上方显示 C 盘可用空间和可选项目合计。点项目名称或按上下键看建议、路径与风险。带横线的项目仅供查看。
2. **再选**　点方框或在列表按空格。蓝色行表示当前查看的位置，只有带勾的行会加入计划。选错了再点一次即可取消。
3. **先预演**　按 `X` 或点击“预演清理”。预演会写入本地计划和审计记录，保留文件和勾选。“暂无记录”会变为“查看记录”，按 `F2` 可核对结果。
4. **核对后清理**　按 `Ctrl+X` 或点击“清理…”。先看清每一项的路径或命令。默认焦点在“取消”，按 `Esc` 可回列表。只有选择“确认清理”才会执行。
5. **看结果**　预计处理量只表示项目大小。文件移入回收站后，可用空间可能不会立即增加。工具命令可能无法撤销。如果出现审计中断或失败，先核对记录，再决定是否重试。

按 `1` 到 `4` 切换清理、大文件、空间趋势和工作站体检。大文件扫描只读，按 `Esc` 取消并保留已找到的结果。空间趋势中，“采集”会重新扫描，“刷新”只重读本机记录。至少两次快照才能显示增减。按 `F5` 运行体检后，可查看按优先级排列的建议并保存报告。

窄窗口下，说明会移到列表下方。按 `Tab` 把焦点移到说明区，再用方向键或翻页键查看长路径。按 `L` 切换中英文，不会丢失勾选。

## First use

Cleanup scans on startup. Nothing is checked initially. Click a name to read
its advice, path and risk. A dash means the item is protected. Click a box to
select it. The highlighted row is the item you are inspecting. Only checked
items enter the plan.

Use **Preview** to simulate the selected actions and write the local plan
and audit log. Your files and selections are kept. **View log** becomes
available after the first preview or cleanup. **Clean…** opens the review.
Inspect each path or command before you choose **Clean**. Cancel has initial
focus. Escape returns you to the list.

The estimate is the combined size of selected items. The result shows the
measured C: free space change when available. Files in the Recycle Bin can
still occupy space. Tool commands can be irreversible. If the audit stops
or an operation fails, check the last result before retrying.

## Views and shortcuts

| Key | Action |
|---|---|
| `1` / `2` / `3` / `4` | Cleanup / Large files / Disk history / Doctor |
| `Tab` / `Shift+Tab` | Move focus. Use arrows or Page Up and Page Down to scroll long details |
| `L` | Switch language and remember the choice locally |
| `R` | Rescan Cleanup and reset selections |
| `Space` / `Enter` | Toggle the current row when the cleanup table has focus |
| `S` / `D` | Select / deselect the current item |
| `A` | Replace the selection with safe items only, when available |
| `N` | Clear the selection |
| `X` | Preview selected items |
| `Ctrl+X` | Review before cleaning |
| `Esc` | Close the review or result, or cancel a Large files scan on its page |
| `F2` | View the last preview or cleanup result from Cleanup |
| `F5` | Run Doctor |
| `Q` | Quit |

The upper-left menu opens the command palette. The bottom line shows shortcuts
for the active page. Details move below the list in narrow terminals. Use
`tidyc --lang en tui` or `tidyc --lang zh tui` for a one-session language choice.

- **Large files** scans C: on demand. Cancel to keep partial results. It lists up to 200 files of at least 500 MiB. Permission errors indicate partial coverage. Results stay out of the cleanup plan.
- **Disk history** compares 7, 30 or 90 days ending at the latest snapshot. Capture runs a fresh scan. Refresh reads local records. The graph runs from oldest to newest, while the table starts with the latest sample. Positive growth means more space used. Only folders seen at both endpoints can be compared.
- **Doctor** shows the score, priority recommendations, evidence, software and hardware options. Use **Save JSON** to keep a report.

## Safety notes

- `high` and `skip` rows cannot be selected.
- Preview and real execution both require a writable plan and audit log.
- The Windows animation setting and `reduce_motion` option can turn off animated emphasis.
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
