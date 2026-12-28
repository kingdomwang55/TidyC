<p align="center">
  <img src="assets/branding/tidyc-deluxe.png" alt="TidyC teddy bear mascot" width="160">
</p>

# TidyC

[![License: MIT](https://img.shields.io/github/license/kingdomwang55/TidyC?label=license)](LICENSE)
[![Latest release](https://img.shields.io/github/v/release/kingdomwang55/TidyC)](https://github.com/kingdomwang55/TidyC/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/kingdomwang55/TidyC/total)](https://github.com/kingdomwang55/TidyC/releases)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)](pyproject.toml)
![Platform: Windows](https://img.shields.io/badge/platform-Windows-0078D4)

[简体中文](README.md) | English

> Open-source Windows C drive cleanup and AI coding workstation doctor: dry-run by default, recycle-bin deletion, audit logs, and hardware upgrade guidance.

After downloading the Windows release, double-click `tidyc.exe` to open the TUI. The CLI entry point is `tidyc`; running it with no arguments also opens the TUI. Advanced users can still use subcommands such as `scan`, `analyze`, `doctor`, `clean`, and `migrate`.

## Positioning

TidyC started from a simple observation: many Windows machines are not slow because they are old, but because intensive vibe coding / AI coding workloads run Cursor, VS Code, JetBrains, Chrome, Docker, WSL, package managers, and model tooling at the same time. New machines keep getting more expensive for AI work, so the practical path is to diagnose the current one first: which problems are C drive space and cache issues, which are memory, disk, GPU, power, or system-setting bottlenecks, which optimizations are worth doing, and which hardware upgrades need verification before buying.

TidyC is an **advisor-first** local workstation governance tool: it scans, explains, and generates plans by default instead of deleting anything on its own. It has two core areas:

- **Cleanup**: explain suspicious large directories, caches, logs, upgrade packages, and developer tool leftovers on the C drive, then produce a risk-graded action plan.
- **Doctor**: assess whether the machine is ready for intensive AI coding, prioritize software optimizations and hardware upgrades, and list the evidence to verify before buying RAM, NVMe, GPU, or PSU upgrades.

Default behavior:

- `scan` / `analyze` are read-only and do not modify the system.
- `doctor` is read-only and does not modify the system.
- `clean` defaults to dry-run; nothing is deleted without `--execute`.
- `low` / `medium` / `high` risk items are not auto-executed by `clean -y --execute`.
- LLM is off by default; without an API key TidyC does not go online or upload paths or directory structure.

## Core design: three-layer analysis

Unlike traditional cleanup tools built around hard-coded path matching, TidyC uses **data-driven scanning plus pattern discovery**:

```
Scan and discover large directories (ground truth)
  ↓
1. System path rules (Windows Temp/Prefetch and other common system paths)
  ↓
2. Application signature detectors (old JetBrains versions, npm/pip caches, multi-profile browser scanning)
  ↓
3. Heuristic pattern matching (any cache/temp/log/upgrade/backup subdirectory under any app)
  ↓
4. LLM fallback (optional AI analysis for large directories that still do not match)
```

> **Even if TidyC does not recognize an application, any subdirectory named `cache`/`log`/`upgrade`/`backup` can still be discovered automatically.**

## Features

- **Data-driven, not hard-coded paths**: scan, discover, and classify by generic patterns instead of knowing every vendor in advance
- **Safety first**: dry-run by default, recycle-bin deletion (recoverable), system-directory allowlist, four risk levels
- **Workstation checkup**: identify memory, C drive, NVMe, Docker/WSL, browser, and IDE load bottlenecks for AI coding
- **Pre-upgrade verification**: never guesses M.2 slots, RAM limits, GPU clearance, or PSU wattage; points you to motherboard/system manuals
- **LLM fallback**: optional AI review for completely unknown large directories (pure rule mode without a key)
- **End-to-end visibility**: TUI for Cleanup, Large files, Disk history and Doctor; rich CLI reports for scans, recommendations, and before/after comparisons

## Installation

Download `tidyc-<version>-windows-x64.zip` from [GitHub Releases](https://github.com/kingdomwang55/TidyC/releases/latest). Extract the entire archive and double-click `tidyc.exe` or start it from a terminal.

```powershell
.\tidyc.exe          # opens the TUI directly; double-clicking tidyc.exe does the same
.\tidyc.exe --help
.\tidyc.exe doctor
.\tidyc.exe scan
```

No Python installation is required. Maintainers can build the zip by following [release packaging](docs/release.md).

To compare scan performance, extract the separate `TidyC-Scan-Compare-Windows-x64.zip` and double-click `Start.cmd`. It runs four read-only scans. Reports appear under `Results`. To share feedback, attach only `summary.json`.

Source / development installation:

```powershell
cd TidyC

# Recommended: isolated virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
tidyc                 # start the TUI
tidyc --help          # list CLI subcommands
```

If you do not use a virtual environment, install into the user directory on Windows to avoid permission errors when writing to the system Python `Scripts` folder:

```powershell
python -m pip install --user -e .
& "$env:APPDATA\Python\Python310\Scripts\tidyc.exe" --help
```

To run from source without installing the project, install the dependencies:

```bash
python -m pip install -r requirements.txt
```

Optional LLM enhancement (pure rule mode without it):

```bash
# Copy the config template
copy config.example.yaml config.yaml
# Edit config.yaml and fill in api_key, or use environment variables
set LLM_API_KEY=sk-xxxx
set LLM_BASE_URL=https://api.deepseek.com
set LLM_MODEL=deepseek-chat
```

TidyC is compatible with the OpenAI API format and supports DeepSeek, Qwen (Tongyi Qianwen), local Ollama, and similar services.

## Usage

```bash
# Start the TUI directly: Cleanup, Large files, Disk history and Doctor pages
tidyc

# 0. AI coding workstation checkup: bottlenecks and upgrade priorities
tidyc doctor

# Output a JSON report for archiving or sharing with an LLM / reviewer
tidyc doctor --json > doctor-report.json

# If an LLM is configured, generate a comprehensive summary from local evidence
tidyc doctor --with-llm

# 1. Scan the system and show an occupancy report
tidyc scan
tidyc targets
tidyc scan --target user_temp --target maven_repository
tidyc large-files --root D:/ --min-size 1024 --limit 50 --json

# 2. Scan + analyze and show cleanup recommendations (dry-run, no execution)
tidyc analyze

# Output a JSON plan for auditing, archiving, or tooling integration
tidyc analyze --json > plan.json

# Keep the human-readable report and write the plan to a file
tidyc analyze --plan-file plan.json

# 3. Interactively confirm cleanup (dry-run by default)
tidyc clean
# Actually execute:
tidyc clean --execute
# Save plans and audit logs automatically before execution (custom paths supported):
tidyc clean --execute --plan-file plans/today.json --audit-file audits/today.jsonl
# Try to create a Windows System Restore point first:
tidyc clean --execute --restore-point

# 4. Move large directories to drive D
tidyc migrate                      # list candidates
tidyc migrate --source "C:\..." --execute
tidyc migrate --source "C:\..." --execute --restore-point

# 5. Run the full workflow
tidyc run --execute

# 6. Validate rule files (run before contributing rules)
tidyc validate-rules

# 7. Start the TUI safety cockpit
tidyc tui
```

## Safety mechanisms

| Mechanism | Description |
|---|---|
| **Dry-run by default** | Without `--execute`, TidyC only previews and never deletes |
| **Recycle-bin deletion** | Uses `send2trash`; accidentally deleted items can be restored from the Recycle Bin |
| **System allowlist** | `C:\Windows`, `Program Files`, `ProgramData`, and similar locations are never touched |
| **Risk levels** | safe / low / medium / high; safe means a controllable cleanup command, not zero risk |
| **Operation log** | Full run recorded in `cleanup.log` |
| **Execution plans** | `clean` / `run` / `migrate --source` save a JSON plan before execution |
| **Audit logs** | JSONL files saved after execution, recording every action, result, and recovery hint |
| **Reversible migration** | Copy → verify → create link → delete source; automatic rollback if any step fails |
| **Process checks before migration** | Rules can declare `processes`; running VS Code, WeChat, Docker, WSL, etc. block the migration |
| **System Restore point** | `--restore-point` attempts to call Windows `Checkpoint-Computer` |

## Plan files

`analyze --json`, `analyze --plan-file`, and `--plan-file` on execution commands produce JSON plans containing:

- `summary`: number of recommendations, estimated space savings, risk distribution, source distribution
- `scan`: system, disks, directories, and process summary from this scan
- `actions`: path, size, risk, action, source, and explanation for each recommendation

Plan files are used for auditing and reproducing analysis results. The current version does not execute cleanup directly from a plan file; execution rescans first to avoid acting on stale paths.

If `--plan-file` is omitted, execution commands automatically write:

- `plans/clean-plan-YYYYMMDD-HHMMSS.json`
- `plans/run-plan-YYYYMMDD-HHMMSS.json`
- `plans/migrate-plan-YYYYMMDD-HHMMSS.json`

## Audit logs and recovery clues

`clean`, `run`, and `migrate --source` write JSONL audit logs. If `--audit-file` is not specified, they are written to:

- `audits/clean-audit-YYYYMMDD-HHMMSS.jsonl`
- `audits/run-audit-YYYYMMDD-HHMMSS.jsonl`
- `audits/migrate-audit-YYYYMMDD-HHMMSS.jsonl`

Audit logs record:

- The plan file path used before execution
- Success, failure, skipped, or dry-run result for every action
- Original paths of deleted items and hints for restoring from the Recycle Bin
- Source link, target path, and manual undo hints after a successful migration
- Execution summary

The current version has no automatic `undo` command, but the logs preserve recovery clues:

- Cleanup deletion: open the Windows Recycle Bin and restore by `original_path` / `original_paths` from the audit log.
- Migration recovery: close related software, remove the symbolic link at the source location, and move the target directory back to the source.

See the [Recovery guide](docs/recovery.md) for detailed steps.

Default output locations:

- From a normal command line, `cleanup.log`, `plans/`, and `audits/` are written to the current directory.
- When `tidyc.exe` is double-clicked, or the current directory is not writable / is a Windows system directory, output defaults to `%LOCALAPPDATA%\TidyC`.
- Set the `TIDYC_OUTPUT_DIR` environment variable to choose the default output directory; explicit `--plan-file` / `--audit-file` arguments take precedence.

## TUI

The TUI is the primary entry point for regular users. After downloading the release, double-click `tidyc.exe` or run `tidyc` from the command line:

```bash
tidyc
tidyc tui
tidyc tui --min-size 200
tidyc tui --restore-point
```

Press `1` to `4` to switch between Cleanup, Large files, Disk history and Doctor. Press `L` or click the language button to change languages without losing selections. TidyC remembers the choice locally.

- **Cleanup** starts with nothing checked. Click a name to review its path, risk and reason. Click a box or press Space to select it. Press `A` for safe items only, `N` to clear, or `X` to preview without deleting files.
- **Large files** scans C: on demand. It displays up to 200 files of at least 500 MiB and never adds them to cleanup. Press `Esc` to cancel and keep partial results.
- **Disk history** compares C: snapshots over 7, 30 or 90 days. Capture starts a new scan. Refresh reads saved snapshots.
- **Doctor** runs with `F5`. Read recommendations first, then scroll for evidence, budget options and upgrade plans. You can save the report as JSON.

Press `Ctrl+X` to review the items before cleaning. Press `Esc` to return to the list. The estimate is the size of checked items. Files in the Recycle Bin can still occupy space. Tool commands may be irreversible. Press `F2` in Cleanup for the last result and log locations.

![Real Windows Terminal cleanup view with sample data](assets/windows-2026-12-28/06-windows-terminal-en.png)

This is a direct Windows Terminal capture, not a macOS-rendered mock-up. See the [Windows real-terminal acceptance record](docs/windows-ui-acceptance-2026-12-28.md) for conhost, 80×24 resizing and packaged-exe checks.

### Disk history

Full CLI scans and Cleanup scans save snapshots automatically unless `history.auto_save` is false. No background service runs.

~~~powershell
tidyc --lang en tui
tidyc snapshot
tidyc growth --days 7
tidyc growth --days 30 --json
~~~

Snapshots under `%LOCALAPPDATA%\TidyC\history` contain timestamps, disk capacity, free space and directory paths and sizes. They stay local until removed. Review paths before sharing reports. The window ends at the latest sample. Only directories seen at both endpoints are compared. Daily averages require at least 24 hours of observations.

- [TUI design](docs/tui-design.md)
- [TUI user guide](docs/tui-user-guide.md)

## System Restore point

Before a real execution, add:

```bash
tidyc clean --execute --restore-point
tidyc run --execute --restore-point
tidyc migrate --source "C:\..." --execute --restore-point
```

This attempts to call Windows `Checkpoint-Computer`. It usually requires administrator rights and enabled System Protection. If creation fails, TidyC records the error but does not change System Protection settings for you.

System Restore points are managed by Windows System Restore / VSS, and the tool cannot choose which disk they are stored on. They are a fallback for system settings, driver, registry, or installed-program issues. If you only deleted an item by mistake, restore it from the Windows Recycle Bin using the audit log first. See the [Recovery guide](docs/recovery.md) for full steps.

## Privacy and network access

- Local-only by default; no network access.
- PowerShell scan results stay in memory on the local machine.
- The LLM fallback is enabled only after configuring `config.yaml` or `LLM_API_KEY`.
- Before enabling the LLM, make sure you accept sending directory paths, sizes, and limited subdirectory names to the configured model service.
- For open-source use, keep LLM off by default.

## Project structure

```
TidyC/
├── main.py                 # CLI entry point
├── config.example.yaml     # Configuration template
├── requirements.txt
├── core/
│   ├── scanner.py          # Scanning (PowerShell, JSON via file to avoid GBK issues)
│   ├── analyzer.py         # Three-layer analysis: rules + heuristics + LLM
│   ├── cleaner.py          # Cleanup execution (dry-run + Recycle Bin)
│   ├── migrator.py         # Migration (copy → verify → symlink → rollback)
│   ├── reporter.py         # Rich terminal reports
│   ├── safety.py           # Risk levels + allowlist + logging
│   └── models.py           # Data models
├── llm/
│   ├── client.py           # OpenAI-compatible client (falls back without a key)
│   └── prompts.py          # Prompt templates
├── rules/
│   ├── safe_cleanup.yaml   # System path rules (Windows Temp, etc.)
│   ├── app_signatures.yaml # Application signature detectors (JetBrains/npm/browsers)
│   ├── heuristic_patterns.yaml  # Generic patterns (cache/temp/log/upgrade/backup)
│   └── migration_candidates.yaml  # Migration candidate suggestions
├── scripts/powershell/     # Windows scanning engine
│   ├── scan_system.ps1
│   └── scan_app.ps1
└── tests/
    └── test_rules.py       # 8 unit tests
```

## Extending rules

See [docs/rule-schema.md](docs/rule-schema.md) for the rule schema.

Suggested workflow for contributing rules:

1. First check whether a generic pattern in `heuristic_patterns.yaml` can solve it.
2. Add app-specific entries to `app_signatures.yaml` or `migration_candidates.yaml` only when needed.
3. Put community / experimental rules in `rules/contrib/` first.
4. Run `tidyc validate-rules`.
5. Add tests when detector logic changes.

**Add a generic pattern** (recommended; applies to all apps) — edit `rules/heuristic_patterns.yaml`:

```yaml
- id: thumbnail_cache
  name: "Thumbnail cache"
  name_regex: "^(?i).*(thumbcache|iconcache).*$"
  risk: low
  action: delete_contents
  suggestion: "Thumbnail cache; usually rebuildable. Verify before cleaning."
```

**Add an application signature** (special cleanup logic for a specific app) — edit `rules/app_signatures.yaml`:

```yaml
- id: my_app_old_data
  name: "MyApp old data"
  detector: path_exists
  path: "${LOCALAPPDATA}/MyApp/old_data"
  action: delete_dir
  risk: low
  suggestion: "Old data left by a MyApp upgrade"
```

Variables: `${LOCALAPPDATA}` `${APPDATA}` `${USERPROFILE}` `${WINDIR}` `${TEMP}`

## Covered software / scenarios

| Category | Coverage |
|---|---|
| IDE / editors | Old JetBrains versions, VS Code, Cursor |
| Browsers | Chrome, Edge, Brave, Firefox profile caches |
| Chat / collaboration | WeChat and WeCom update caches; WeChat/WeCom migration candidates |
| Containers / Linux | Docker Desktop and WSL distro migration candidates |
| JS package managers | npm, pnpm |
| Python package managers | pip, uv, Poetry |
| Go | Go build cache, GOPATH migration candidates |
| Rust | Cargo registry/git cache, rustup downloads, Cargo/rustup migration candidates |

## Frequently asked questions (FAQ)

**Can TidyC clean up my C drive? How is it different from other cleaners?**

Yes. TidyC targets Windows C drive cleanup: it scans large directories, application caches, old versions, logs, and upgrade packages, then produces a risk-graded cleanup plan. It is not a one-click deleter — it is advisor-first: it explains what each directory is and why it takes space before you decide whether to execute. Cleanup is dry-run by default; real deletions go to the Recycle Bin and are recorded in an audit log.

**Does cleanup delete files immediately? Is it safe?**

No. Without `--execute`, TidyC only produces a plan. Even `clean -y --execute` does not auto-execute `low` / `medium` / `high` risk items. Deletions use `send2trash` and go to the Recycle Bin, system directories are protected by an allowlist, a JSON plan is saved before execution, and a JSONL audit log is written afterwards.

**Does it support Windows 11? Do I need Python?**

It supports Windows 10 / 11 (PowerShell is required). Regular users can download the Windows release zip, extract it, and double-click `tidyc.exe` with no Python installation. Running from source requires Python 3.10+.

**Can Doctor diagnose AI coding workstation bottlenecks?**

Yes. `tidyc doctor` evaluates Cursor, VS Code, JetBrains, Docker, WSL, browsers, and package managers under intensive AI coding workloads, prioritizes software optimizations and RAM / NVMe / GPU / PSU upgrades, and lists motherboard, slot, and system details to verify before buying.

**How do I move Docker Desktop, WSL, Cargo, Go, or WeChat data to drive D?**

Run `tidyc migrate` to list candidates, then confirm with `tidyc migrate --source "C:\..." --execute`. The migration flow is copy → verify → create symbolic link → rollback on failure, and it checks whether related processes are running first. Creating symbolic links usually requires administrator rights. See the [Recovery guide](docs/recovery.md) for rollback steps.

**Does using the LLM send data over the network? Is an API key required?**

LLM features are off by default. Without `config.yaml` or `LLM_API_KEY`, TidyC runs entirely locally and does not upload paths or directory structure. When enabled, directory paths, sizes, and limited subdirectory names are sent to the OpenAI-compatible service you configure (DeepSeek, Qwen, Ollama, etc.).

**How do I recover from an accidental deletion or failed migration?**

Deleted items go to the Windows Recycle Bin; restore them by the `original_path` in the audit log. For migrations, close related software, remove the source symbolic link, and move the target directory back. See the [Recovery guide](docs/recovery.md) for details. You can also add `--restore-point` before execution to try creating a Windows System Restore point.

**Where are plan files, audit logs, and `cleanup.log` stored?**

From a normal command line they default to `plans/`, `audits/`, and `cleanup.log` in the current directory. When `tidyc.exe` is double-clicked, the current directory is not writable, or the current directory is a Windows system directory, they default to `%LOCALAPPDATA%\TidyC`. Set `TIDYC_OUTPUT_DIR` to override the output directory.

**How can I contribute rules or report issues?**

See [docs/rule-schema.md](docs/rule-schema.md) for the rule schema and run `tidyc validate-rules` before contributing. Issues and pull requests are welcome on [GitHub](https://github.com/kingdomwang55/TidyC). If TidyC helps you, please Star the repo and share it with other Windows developers.

## Notes

- Windows only (depends on PowerShell)
- Creating symbolic links requires administrator rights (migration)
- Close related software before migrating
- First-time users should run `scan` and `analyze` to preview before using `--execute`
- Backup directories such as `backup` / `bak` are marked `medium` and require case-by-case confirmation
- Deletion depends on `send2trash`; if the dependency is missing, TidyC refuses to delete instead of permanently deleting files
- `--restore-point` depends on Windows System Protection configuration; if it fails, create a restore point manually or continue using dry-run plan audits
