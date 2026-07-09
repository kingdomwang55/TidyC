"""清理执行模块：按 CleanupAction 列表执行，支持 dry-run。"""
from __future__ import annotations

import os
from typing import List

from .models import CleanupAction
from . import safety
from .safety import logger
from .audit import AuditLog


class Cleaner:
    """清理执行器。"""

    def __init__(self, dry_run: bool = False, audit: AuditLog | None = None):
        self.dry_run = dry_run
        self.audit = audit

    def execute(self, actions: List[CleanupAction]) -> dict:
        """执行清理，返回统计 {success, failed, skipped, freed_mb}。"""
        stats = {"success": 0, "failed": 0, "skipped": 0, "freed_mb": 0.0, "completed_paths": []}

        for action in actions:
            # 安全校验
            if safety.is_whitelisted(action.path):
                logger.warning(f"跳过白名单路径: {action.path}")
                self._audit("action_skipped", action, reason="whitelisted")
                stats["skipped"] += 1
                continue

            if action.risk == "high":
                logger.warning(f"跳过高风险项（需人工处理）: {action.path}")
                self._audit("action_skipped", action, reason="high_risk")
                stats["skipped"] += 1
                continue

            ok = self._execute_one(action)
            if ok:
                stats["success"] += 1
                stats["freed_mb"] += action.size_mb
                stats["completed_paths"].append(action.path)
            else:
                stats["failed"] += 1

        logger.info(f"清理完成: 成功 {stats['success']} / 失败 {stats['failed']} / "
                    f"跳过 {stats['skipped']} / 释放 {stats['freed_mb']:.0f} MB")
        return stats

    def _execute_one(self, action: CleanupAction) -> bool:
        """执行单条 action。"""
        logger.info(f"处理: {action.name} ({action.action}) → {action.path}")

        if self.dry_run:
            logger.info(f"[DRY-RUN] 本应执行 {action.action}: {action.path}")
            self._audit("action_dry_run", action)
            return True

        try:
            if action.action == "delete_dir":
                if os.path.exists(action.path):
                    ok = safety.send_to_trash(action.path)
                    if ok:
                        self._audit(
                            "action_success", action,
                            recovery={
                                "type": "recycle_bin",
                                "original_path": action.path,
                                "hint": "Open Windows Recycle Bin and restore this original path.",
                            },
                        )
                    return ok
                logger.info(f"路径不存在，跳过: {action.path}")
                self._audit("action_skipped", action, reason="path_missing")
                return True

            elif action.action == "delete_contents":
                if os.path.exists(action.path):
                    deleted = safety.delete_contents(action.path)
                    self._audit(
                        "action_success", action,
                        deleted_items=deleted,
                        recovery={
                            "type": "recycle_bin",
                            "original_paths": deleted,
                            "hint": "Open Windows Recycle Bin and restore the deleted child items.",
                        },
                    )
                    return True
                logger.info(f"路径不存在，跳过: {action.path}")
                self._audit("action_skipped", action, reason="path_missing")
                return True

            elif action.action == "shell_cmd":
                if not action.cmd:
                    self._audit("action_failed", action, reason="missing_cmd")
                    return False
                rc, out = safety.run_shell_cmd(action.cmd)
                if rc == 0:
                    self._audit("action_success", action, command=action.cmd, output=out)
                    return True
                logger.error(f"命令失败: {out}")
                self._audit("action_failed", action, command=action.cmd, output=out)
                return False

            elif action.action == "skip":
                self._audit("action_skipped", action, reason="skip_action")
                return True

            else:
                logger.warning(f"未知动作类型: {action.action}")
                self._audit("action_failed", action, reason="unknown_action")
                return False
        except Exception as e:
            logger.error(f"执行异常 {action.path}: {e}")
            self._audit("action_failed", action, error=str(e))
            return False

    def _audit(self, event_type: str, action: CleanupAction, **fields) -> None:
        if not self.audit:
            return
        self.audit.event(
            event_type,
            action=action.to_dict(),
            dry_run=self.dry_run,
            **fields,
        )
