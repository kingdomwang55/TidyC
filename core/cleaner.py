"""清理执行模块：按 CleanupAction 列表执行，支持 dry-run。"""
from __future__ import annotations

import os
from typing import List

from .models import CleanupAction
from .files import unchanged
from .policy import effective_risk
from . import safety
from .safety import logger
from .audit import AuditLog, record_outcome


class Cleaner:
    """清理执行器。"""

    def __init__(self, dry_run: bool = False, audit: AuditLog | None = None):
        self.dry_run = dry_run
        self.audit = audit

    def execute(self, actions: List[CleanupAction]) -> dict:
        """执行清理，返回统计 {success, failed, skipped, freed_mb, completed_paths}。"""
        stats = {"success": 0, "failed": 0, "skipped": 0, "freed_mb": 0.0, "completed_paths": []}

        self.changed_files = 0
        self.audit_error = None
        for index, action in enumerate(actions):
            if self.audit_error:
                stats["not_started"] = len(actions) - index
                break
            # 安全校验
            if safety.is_whitelisted(action.path):
                logger.warning(f"跳过白名单路径: {action.path}")
                self._audit("action_skipped", action, reason="whitelisted")
                stats["skipped"] += 1
                continue

            if effective_risk(action) == "high":
                logger.warning(f"跳过高风险项（需人工处理）: {action.path}")
                self._audit("action_skipped", action, reason="high_risk")
                stats["skipped"] += 1
                continue

            status, freed_mb, completed = self._execute_one(action)
            if status == "success":
                stats["success"] += 1
                stats["freed_mb"] += freed_mb
            elif status == "skipped":
                stats["skipped"] += 1
            else:
                stats["failed"] += 1
            if completed:
                stats["completed_paths"].append(action.path)

        stats["changed_files"] = self.changed_files
        if self.audit_error:
            stats["audit_error"] = self.audit_error
            logger.error("审计中断，已停止后续操作: %s", self.audit_error)
        logger.info(f"清理完成: 成功 {stats['success']} / 失败 {stats['failed']} / "
                    f"跳过 {stats['skipped']} / 处理量估计 {stats['freed_mb']:.0f} MB")
        return stats

    def _execute_one(self, action: CleanupAction) -> tuple[str, float, bool]:
        """执行单条 action，返回 (status, freed_mb, completed_for_tui_refresh)。"""
        if action.action == "skip":
            logger.info(f"跳过不可执行项: {action.path}")
            self._audit("action_skipped", action, reason="skip_action")
            return "skipped", 0.0, False

        logger.info(f"处理: {action.name} ({action.action}) → {action.path}")

        if self.dry_run:
            logger.info(f"[DRY-RUN] 本应执行 {action.action}: {action.path}")
            self._audit("action_dry_run", action)
            return "success", action.size_mb, True

        try:
            if action.action == "delete_dir":
                if not os.path.exists(action.path):
                    logger.info(f"路径不存在，跳过: {action.path}")
                    self._audit("action_skipped", action, reason="path_missing")
                    return "skipped", 0.0, True
                if safety.send_to_trash(action.path):
                    self._audit(
                        "action_success", action,
                        recovery={
                            "type": "recycle_bin",
                            "original_path": action.path,
                            "hint": "Open Windows Recycle Bin and restore this original path.",
                        },
                    )
                    return "success", action.size_mb, True
                self._audit("action_failed", action, reason="send_to_trash_failed")
                return "failed", 0.0, False

            elif action.action == "delete_contents":
                if not os.path.exists(action.path):
                    logger.info(f"路径不存在，跳过: {action.path}")
                    self._audit("action_skipped", action, reason="path_missing")
                    return "skipped", 0.0, True
                moved_mb = action.size_mb
                if action.candidates is not None:
                    deleted, failed, changed = [], [], []
                    moved_mb = 0.0
                    for item in action.candidates:
                        if not unchanged(action.path, item):
                            changed.append(item.path)
                        elif safety.send_to_trash(item.path):
                            deleted.append(item.path)
                            moved_mb += item.size / 1024**2
                        else:
                            failed.append(item.path)
                    if changed:
                        self.changed_files += len(changed)
                        logger.warning("已跳过 %d 个变化或无法核实的文件", len(changed))
                elif action.rule_id == "user_temp":
                    self._audit("action_skipped", action, reason="missing_snapshot")
                    return "skipped", 0.0, False
                else:
                    changed = []
                    deleted, failed = safety.delete_contents(action.path)
                if failed:
                    logger.error(
                        f"部分或全部子项无法移入回收站: {action.path}（失败 {len(failed)} 项）"
                    )
                    self._audit(
                        "action_failed", action, reason="delete_contents_failed",
                        deleted_items=deleted, failed_items=failed, changed_items=changed,
                    )
                    return "failed", 0.0, False
                if not deleted:
                    if changed:
                        self._audit("action_skipped", action, reason="changed", changed_items=changed)
                        return "skipped", 0.0, True
                    logger.info(f"目录为空，无需清理: {action.path}")
                    self._audit("action_skipped", action, reason="empty_dir")
                    return "skipped", 0.0, True
                self._audit(
                    "action_success", action,
                    deleted_items=deleted, changed_items=changed,
                    recovery={
                        "type": "recycle_bin",
                        "original_paths": deleted,
                        "hint": "Open Windows Recycle Bin and restore the deleted child items.",
                    },
                )
                return "success", moved_mb, True

            elif action.action == "shell_cmd":
                if not action.cmd:
                    self._audit("action_failed", action, reason="missing_cmd")
                    return "failed", 0.0, False
                rc, out = safety.run_shell_cmd(action.cmd)
                if rc == 0:
                    self._audit("action_success", action, command=action.cmd, output=out)
                    return "success", action.size_mb, True
                logger.error(f"命令失败: {out}")
                self._audit("action_failed", action, command=action.cmd, output=out)
                return "failed", 0.0, False

            else:
                logger.warning(f"未知动作类型: {action.action}")
                self._audit("action_failed", action, reason="unknown_action")
                return "failed", 0.0, False
        except Exception as e:
            logger.error(f"执行异常 {action.path}: {e}")
            self._audit("action_failed", action, error=str(e))
            return "failed", 0.0, False

    def _audit(self, event_type: str, action: CleanupAction, **fields) -> None:
        if not self.audit:
            return
        self.audit_error = record_outcome(
            self.audit, event_type,
            action=action.to_dict(),
            dry_run=self.dry_run,
            **fields,
        )
