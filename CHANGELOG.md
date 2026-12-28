# Changelog

All notable changes to this project will be documented here.

This project follows a pragmatic pre-1.0 changelog. Dates use ISO format.

## 0.4.3 - 2026-12-28

### Windows x64

- **下载新版**　下载 `tidyc-0.4.3-windows-x64.zip`，完整解压后双击 `tidyc.exe`。确认框按钮保持标准矩形，不再出现长横线。
- **清理不遮挡界面**　执行日志继续写入本地文件，不再直接覆盖 TUI；标题旁的闪烁终端光标会在界面运行期间隐藏，退出后恢复。
- **新版图标**　Windows 可执行文件和发布包启用 Teddy 图标与 mascot。
- **可选的扫描对比**　单独下载 `TidyC-Scan-Compare-Windows-x64.zip`，解压后双击 `Start.cmd`。工具只读运行，不执行清理。

### Fixed

- Keep confirmation and other focused controls rectangular by removing
  underlines from their padding. Focus remains visible through bold text and
  background changes.
- Suspend non-file console log handlers while the TUI runs so cleanup messages
  cannot overwrite the interface. File logs remain active and CLI console
  handlers are restored on exit.
- Hide the Windows console caret through `SetConsoleCursorInfo` while the TUI
  is active, reassert it after frames, and restore its original state on exit.

## 0.4.2 - 2026-12-28

### Windows x64

- **下载新版**　下载 `tidyc-0.4.2-windows-x64.zip`，完整解压后双击 `tidyc.exe`，无需安装 Python。本版修复真实 Windows 终端中的颜色、字符、错行和缩放残留。
- **实机验收**　传统 conhost 与 Windows Terminal 均已实际截图验证；中英文、勾选、预演、回执、确认框和 80×24 缩放保持可用。
- **可选的扫描对比**　单独下载 `TidyC-Scan-Compare-Windows-x64.zip`，解压后双击 `Start.cmd`。工具只读运行，不执行清理。

### Fixed

- Preserve the truecolor theme in a fresh Windows console instead of letting
  Textual classify it as 256 colors before its Windows driver enables VT.
- Use menu/completion glyphs covered by common Windows console fonts and an
  ASCII spinner. Keep ambiguous-width ellipsis and en-dash marks out of the
  conhost bottom row so full-screen updates cannot scroll the first row out of
  view.
- Repaint once after console resizing settles to remove stale details while
  preserving incremental updates for selection and other frequent input.
- Pin the Windows release build to the real-terminal-verified Textual 8.2.8 and
  Rich 15.0.0 runtime. Add real conhost and Windows Terminal acceptance captures.

## 0.4.1 - 2026-12-28

### Windows x64

- **体验新版**　下载 `tidyc-0.4.1-windows-x64.zip`，完整解压后双击 `tidyc.exe`，无需安装 Python。压缩包内附中英文使用指南。
- **先试一次预演**　点名称看详情，点方框勾选，按 `X` 预演，按 `F2` 看结果。预演不会删除文件。按 `Ctrl+X` 核对清单，按 `Esc` 取消。
- **可选的扫描对比**　单独下载 `TidyC-Scan-Compare-Windows-x64.zip`，解压后双击 `Start.cmd`。它对比 v0.2.1 与 v0.4.1 的扫描结果和耗时，只读运行。

### Added

- See C: free space and the size of checked items separately. Press 1–4 to switch views and F2 to revisit the last preview or cleanup result.
- Review each selected path or tool command before cleanup. Cancel has initial focus. The result shows the observed change in free space when available and flags retained files and interrupted audits.

### Improved

- Keep the selected rows in view while switching languages and resizing the terminal. The four views adapt to narrow windows and respect reduced motion.
- Show immediate feedback when pressing a checkbox. Release on the same box to select it. Dragging away cancels the press.
- Update selection totals incrementally and format visible rows on demand for long lists.

### Fixed

- Wait for the result sheet to render before checking its contents in Windows tests. All original assertions remain in place.
- Keep confirmation buttons in place from the first frame and prevent rapid input or quitting during dialog setup from triggering cleanup.
- Distinguish empty scans, read errors and partial results. Keep protected items visible and unselectable.

## 0.4.0 - 2026-12-28

The Windows build stopped before packaging because two tests read the result sheet before it mounted. The v0.4.0 tag remains available for source reference. The full interface update ships in v0.4.1.

## 0.3.0 - 2026-12-27

### Windows x64

- **日常清理**　下载 `tidyc-0.3.0-windows-x64.zip`，完整解压后双击 `tidyc.exe`。建议先预演，再确认执行。
- **性能对比**　下载 `TidyC-Scan-Compare-Windows-x64.zip`，完整解压后双击 `Start.cmd`。工具自带两个版本和 Python，无需安装。默认按 A → B → B → A 扫描四次，只读，不执行清理。
- A 为 v0.2.1，B 为 v0.3.0。测试结束后在 `Results` 下查看 `report.html`。反馈时只需附上 `summary.json`。如果目录、动作或候选文件不同，报告会标明差异并保留耗时。

### Added

- Compare the v0.2.1 and v0.3.0 scanners offline. Extract the comparison ZIP and run `Start.cmd` to generate local HTML and JSON reports. The tool never runs cleanup.
- Adapt controls to narrow terminals and respect the Windows animation preference. Set `reduce_motion: true` to disable motion explicitly.

### Performance

- Reuse successful Local Temp measurements within a scan and avoid redundant rule checks. Recheck potentially inactive IDE versions before recommending removal.
- Check ancestor paths during deduplication and update visible selection marks without rebuilding the cleanup table.

### Fixed

- Preserve the cursor when toggling selections and prevent stale history reads from overwriting newer results.
- Show clear completion, cancellation and error states for background tasks.

## 0.2.1 - 2026-12-26

### Fixed

- Run Windows tests in a dedicated release step so a later command cannot mask a test failure.
- Use native path separators in the heuristic test and isolate the migration filesystem mock from Windows internals.

## 0.2.0 - 2026-12-26

### Added

- Switch the terminal interface between English and Chinese with L.
- Inspect large files without adding them to cleanup. List supported targets with `tidyc targets` and scan individual rules with `tidyc scan --target user_temp`.
- Capture local C: usage with `tidyc snapshot` and compare measurements with `tidyc growth --days 7`. Full scans record directory sizes and paths locally by default. Set `history.auto_save` to false for manual snapshots only.
- Review Codex, Claude Code, Maven, Gradle, NuGet, Ollama and Hugging Face storage.

### Changed

- User Temp cleanup only considers files at least one day old. Files changed since preview are skipped.
- Audit failures preserve completed cleanup results and stop subsequent actions.

### Fixed

- Preserve existing files during output checks, package runtime resources for standard installs and reject missing or empty rule sets.
- Report the correct sign for free-space changes and block cleanup after a failed system scan.

## Earlier releases

### Added

- CLI commands for scan, analyze, clean, migrate, run, TUI, and rule validation.
- Rule ecosystem with built-in rules, contributed rule directory, and schema docs.
- JSON analysis plans via `analyze --json` and `--plan-file`.
- Execution plans and JSONL audit logs for cleanup and migration.
- Textual TUI for selecting and dry-running/executing cleanup actions.
- Optional Windows restore point creation before real execution.
- Migration candidate process checks.
- Tests for rule validation, JSON purity, migration verification, audit logs, and TUI state.
- `tidyc` console command and `--version` support.
- Windows release packaging with PyInstaller spec, build script, and release documentation.
- `doctor` command for AI coding workstation assessment, hardware upgrade planning, and optional LLM summary.
- No-argument `tidyc` / `tidyc.exe` startup opens the TUI for lower-friction use.
- Release smoke test probe for the no-argument packaged TUI entry point.

### Changed

- README and user docs now position TidyC as an AI coding workstation doctor plus C drive governance tool.
- Deletion refuses to run if `send2trash` is unavailable.
- Backup directories are classified as `medium` risk.
- Shell command execution avoids `shell=True`.
- README discoverability improved: bilingual README, FAQ, badges, and broader GitHub/search-engine keyword coverage.

### Fixed

- Double-click startup no longer tries to write `cleanup.log` under `C:\Windows\System32`; relative logs, plans, and audits fall back to a per-user writable TidyC directory when the current directory is unsafe.
- Packaged exe startup failures opened by double-click now pause with an error message instead of closing immediately.

### Security

- Added recovery hints to audit logs.
- Added `.gitignore` entries for local logs, config, plans, and audit artifacts.

