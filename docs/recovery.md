# 恢复指南 / Recovery guide

TidyC 有三种恢复路径。优先使用影响范围最小、最贴合问题的方式。

TidyC has three recovery paths. Use the narrowest one that matches what
happened.

## 1. 恢复清理删除项 / Restore deleted cleanup items

清理删除通过 `send2trash` 进入 Windows 回收站。

Cleanup deletion uses the Windows Recycle Bin through `send2trash`.

步骤：

1. 打开 Windows 回收站。
2. 打开本次命令写入的审计日志，例如
   `audits/clean-audit-YYYYMMDD-HHMMSS.jsonl`。
3. 搜索 `action_success` 事件。
4. 用审计日志里的 `original_path` 或 `original_paths` 对照回收站项目。
5. 从回收站恢复相关文件或目录。
6. 重新启动受影响的软件，确认它能正常重建缓存或继续运行。

Steps:

1. Open Windows Recycle Bin.
2. Open the audit log written by the command, for example
   `audits/clean-audit-YYYYMMDD-HHMMSS.jsonl`.
3. Search for `action_success` events.
4. Match `original_path` or `original_paths` from the audit log with Recycle Bin
   items.
5. Restore the relevant files or directories from Recycle Bin.
6. Restart the affected application and verify it can rebuild caches normally.

如果 `send2trash` 不可用，TidyC 会拒绝删除，不会改用永久删除。

If `send2trash` is unavailable, TidyC refuses deletion instead of permanently
deleting files.

## 2. 回滚迁移 / Undo a migration

迁移会把目录移动到另一个磁盘，并在原位置创建链接。审计日志会记录源路径和目标路径。

Migration moves a directory to another drive and creates a link at the original
location. The audit log records the source and target paths.

步骤：

1. 关闭受影响的软件。
2. 打开迁移审计日志，例如 `audits/migrate-audit-YYYYMMDD-HHMMSS.jsonl`。
3. 找到 `source`、`target` 和 symlink/link 信息。
4. 删除原 `source` 位置的链接。
5. 把迁移后的目录从 `target` 移回 `source`。
6. 启动软件，确认它能读取恢复后的目录。

Steps:

1. Close the affected application.
2. Open the migration audit log, for example
   `audits/migrate-audit-YYYYMMDD-HHMMSS.jsonl`.
3. Find the `source`, `target`, and symlink/link information.
4. Delete the link at the original `source` path.
5. Move the migrated directory from `target` back to `source`.
6. Start the application and verify it can read the restored directory.

在软件恢复正常前，不要删除目标目录。

Do not delete the target directory until the application works after
restoration.

## 3. 使用 Windows 系统还原 / Use Windows System Restore

`--restore-point` 会在真正执行前请求 Windows 创建系统还原点：

`--restore-point` asks Windows to create a restore point before real execution:

```powershell
Checkpoint-Computer -Description "TidyC before <operation>" -RestorePointType MODIFY_SETTINGS
```

这是 Windows System Restore / VSS 能力。TidyC 不决定还原点保存到哪里，也不会把还原点复制到其他磁盘；还原点存储由 Windows 系统保护管理。

This is a Windows System Restore / VSS feature. TidyC does not choose where the
restore point is stored and does not copy it to another drive. Windows manages
restore point storage through System Protection.

当清理或迁移疑似影响 Windows 设置、驱动、注册表状态或已安装程序时，再使用系统还原。它不是恢复误删缓存文件的首选方式；误删清理项优先从回收站恢复。

Use this path when a cleanup or migration appears to affect Windows settings,
drivers, registry state, or installed applications. It is not the preferred way
to recover a deleted cache file; use Recycle Bin first for deletion mistakes.

步骤：

1. 保存当前工作。
2. 打开开始菜单，搜索 `创建还原点` 或 `Create a restore point`。
3. 点击 **系统还原...** / **System Restore...**。
4. 选择名称类似 `TidyC before clean`、`TidyC before run`
   或 `TidyC before migrate` 的还原点。
5. 按 Windows 向导完成系统还原，并按提示重启。
6. Windows 启动后，检查已安装软件、安全工具和项目工作区是否正常。

Steps:

1. Save current work.
2. Open Start and search for `Create a restore point`.
3. Open **System Restore...**.
4. Select the restore point named like `TidyC before clean`,
   `TidyC before run`, or `TidyC before migrate`.
5. Follow the Windows restore wizard and restart when prompted.
6. After Windows starts again, verify installed apps, security tools, and project
   workspaces.

也可以直接运行：

Alternative command:

```powershell
rstrui.exe
```

限制：

- 如果系统保护未启用、命令没有管理员权限、VSS 状态异常，或 Windows 处于还原点创建节流窗口内，还原点创建可能失败。
- 系统还原是 best-effort 安全垫，不是完整备份，也不能替代回收站、计划文件、审计日志或应用自己的备份。
- 系统还原可能回滚所选还原点之后的 Windows 设置、驱动、已安装程序和安全更新。

Limits:

- Restore point creation can fail if System Protection is disabled, the command
  is not elevated, VSS is unhealthy, or Windows has already created a restore
  point within its throttling window.
- System Restore is best-effort. It is not a full backup and not a replacement
  for Recycle Bin, plan files, audit logs, or application-specific backups.
- Restoring the system may revert Windows settings, drivers, installed programs,
  and security updates made after the selected restore point.

## 报告数据丢失问题前 / Before reporting a data-loss issue

如果存在以下文件，请先收集并脱敏：

Collect these files if they exist, with private paths redacted:

- 执行过的命令，或点击过的 TUI 操作；
- `plans/` 下的计划文件；
- `audits/` 下的审计日志；
- 是否使用了 `--restore-point`；
- 相关项目是否仍在 Windows 回收站中。

- the command you ran or TUI action you clicked;
- the plan file under `plans/`;
- the audit log under `audits/`;
- whether `--restore-point` was used;
- whether the item is present in Windows Recycle Bin.

