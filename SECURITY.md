# Security policy

`TidyC` is a local disk cleanup advisor. It scans local directories and
can move files to the Windows Recycle Bin or migrate directories when explicitly
executed by the user.

## Supported versions

This project is currently pre-1.0. Security fixes are handled on the main branch
until versioned releases exist.

## Reporting a security or data-loss issue

Please report issues that could cause:

- deletion outside the selected path;
- permanent deletion instead of Recycle Bin deletion;
- execution of unexpected commands;
- unsafe migration, symlink, or rollback behavior;
- accidental upload of sensitive local paths/data;
- misleading risk classification that could cause user data loss.

If this is hosted on GitHub, please use a private security advisory when
available. Otherwise, open a minimal public issue that avoids including sensitive
paths, usernames, tokens, logs, or personal data.

Include:

- OS and Python version;
- exact command or TUI action;
- relevant rule id if applicable;
- dry-run / execute mode;
- plan file and audit log excerpts with sensitive paths redacted;
- expected vs actual behavior.

报告数据丢失问题前，请先查看
[恢复指南 / Recovery guide](docs/recovery.md) 中的恢复路径：

- 清理删除项应优先从 Windows 回收站恢复；
- 迁移项应按审计日志里的 source/target 路径手工回滚；
- `--restore-point` 使用 Windows System Restore / VSS，需要通过 Windows
  系统还原界面或 `rstrui.exe` 恢复。

Before reporting data loss, check the recovery paths in
[恢复指南 / Recovery guide](docs/recovery.md):

- cleanup deletion should be restorable from Windows Recycle Bin;
- migration should be manually reversible from the audit log source/target paths;
- `--restore-point` uses Windows System Restore / VSS and must be restored with
  Windows' own System Restore UI or `rstrui.exe`.

## Privacy model

- By default, the tool runs locally and does not make network calls.
- LLM support is optional and disabled unless configured.
- If LLM is enabled, directory names, paths, sizes, and limited child names may be
  sent to the configured model provider.
- Do not paste audit logs or plan files publicly without redacting usernames,
  paths, and app-specific data.

## Safety guarantees and limits

- Real cleanup requires explicit execution (`--execute` or TUI confirmation).
- Deletion uses `send2trash`; if unavailable, deletion is refused.
- Medium/high-risk data should require manual confirmation.
- System Restore creation is best-effort and depends on Windows configuration;
  TidyC cannot choose the restore point storage drive.
- Audit logs provide recovery hints but are not a full automatic undo system.

