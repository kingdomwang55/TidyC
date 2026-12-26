"""迁移模块：把大目录从 C 盘移到他盘，原位置建符号链接。"""
from __future__ import annotations

import os
import shutil
import glob
from pathlib import Path
from typing import List, Optional

from . import safety
from .safety import logger
from .analyzer import load_rules, _expand
from .utils import dir_size_mb
from .audit import AuditLog, record_outcome


class Migrator:
    """目录迁移器：复制 → 校验 → 建符号链接 → 删原目录，全程可回滚。"""

    def __init__(self, target_drive: str = "D:", dry_run: bool = False, audit: AuditLog | None = None):
        self.target_drive = target_drive
        self.dry_run = dry_run
        self.audit = audit
        self.audit_error = None

    def list_candidates(self) -> List[dict]:
        """列出所有迁移候选规则（含源路径是否存在、大小）。"""
        candidates = []
        for rule in load_rules("migration_candidates.yaml"):
            source = _expand(rule.get("source", ""), self.target_drive)
            matches = glob.glob(source) if "*" in source or "?" in source else []
            if matches:
                for match in matches:
                    candidates.append({
                        "rule": rule,
                        "source": match,
                        "exists": True,
                        "size_mb": dir_size_mb(match),
                    })
            else:
                exists = os.path.exists(source)
                candidates.append({
                    "rule": rule,
                    "source": source,
                    "exists": exists,
                    "size_mb": dir_size_mb(source) if exists else 0.0,
                })
        return candidates

    def migrate(self, source: str, target: Optional[str] = None,
                require_app_closed: Optional[str | list[str]] = None) -> bool:
        """迁移单个目录。返回是否成功。"""
        if not os.path.exists(source):
            logger.error(f"源路径不存在: {source}")
            self._audit("migration_failed", source=source, target=target, reason="source_missing")
            return False

        # 检查目标是否已在其他盘（已是符号链接则跳过）
        if os.path.islink(source):
            logger.info(f"已是符号链接，跳过: {source}")
            self._audit("migration_skipped", source=source, target=target, reason="already_symlink")
            return True

        if target is None:
            target = self._default_target(source)

        # 校验目标盘与源不同盘
        if os.path.splitdrive(source)[0].lower() == os.path.splitdrive(target)[0].lower():
            logger.error(f"源与目标在同一盘，无法迁移: {source}")
            self._audit("migration_failed", source=source, target=target, reason="same_drive")
            return False

        logger.info(f"开始迁移: {source} → {target}")
        self._audit("migration_started", source=source, target=target, dry_run=self.dry_run)

        if self.dry_run:
            logger.info(f"[DRY-RUN] 本应迁移 {source} → {target} 并建符号链接")
            self._audit("migration_dry_run", source=source, target=target)
            return True

        # 检查依赖软件是否运行
        for process in self._normalize_process_list(require_app_closed):
            if self._is_process_running(process):
                logger.error(f"进程 {process} 正在运行，请先关闭再迁移")
                self._audit("migration_failed", source=source, target=target,
                            reason="process_running", process=process)
                return False

        # 步骤 1：复制
        if not self._copy_tree(source, target):
            self._audit("migration_failed", source=source, target=target, reason="copy_failed")
            return False

        # 步骤 2：校验
        if not self._verify(source, target):
            logger.error("校验失败，回滚：删除目标副本")
            shutil.rmtree(target, ignore_errors=True)
            self._audit("migration_failed", source=source, target=target, reason="verify_failed")
            return False

        # 步骤 3：删原目录
        backup = source + ".migrating_backup"
        try:
            os.rename(source, backup)
        except OSError as e:
            logger.error(f"无法重命名源目录: {e}")
            shutil.rmtree(target, ignore_errors=True)
            self._audit("migration_failed", source=source, target=target,
                        reason="rename_failed", error=str(e))
            return False

        # 步骤 4：建符号链接
        if not safety.create_symlink(target, source):
            # 回滚：恢复原目录
            logger.error("建符号链接失败，回滚")
            os.rename(backup, source)
            shutil.rmtree(target, ignore_errors=True)
            self._audit("migration_failed", source=source, target=target, reason="symlink_failed")
            return False

        # 步骤 5：清理备份
        shutil.rmtree(backup, ignore_errors=True)
        logger.info(f"迁移成功: {source} → {target}")
        self._audit(
            "migration_success",
            source=source,
            target=target,
            link=source,
            backup_removed=backup,
            recovery={
                "type": "manual_migration_undo",
                "hint": "To undo: close the app, remove the symlink at source, move target back to source.",
                "source_link": source,
                "target_path": target,
            },
        )
        return True

    def _copy_tree(self, source: str, target: str) -> bool:
        """复制目录树。"""
        try:
            if os.path.exists(target):
                logger.error(f"目标已存在: {target}")
                return False
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copytree(source, target)
            logger.info(f"复制完成: {target}")
            return True
        except Exception as e:
            logger.error(f"复制失败: {e}")
            return False

    def _verify(self, source: str, target: str) -> bool:
        """校验源与目标文件的相对路径和大小一致。"""
        src_files = self._file_manifest(source)
        dst_files = self._file_manifest(target)
        if src_files != dst_files:
            src_only = sorted(set(src_files) - set(dst_files))[:5]
            dst_only = sorted(set(dst_files) - set(src_files))[:5]
            size_mismatch = [
                rel for rel in sorted(set(src_files) & set(dst_files))
                if src_files[rel] != dst_files[rel]
            ][:5]
            logger.error(
                "迁移校验失败: "
                f"源独有={src_only}, 目标独有={dst_only}, 大小不一致={size_mismatch}"
            )
            return False
        logger.info(f"校验通过: {len(src_files)} 个文件")
        return True

    def _file_manifest(self, root_path: str) -> dict:
        """返回 {相对路径: 文件大小}，用于迁移后校验。"""
        manifest = {}
        for path in self._walk_files(root_path):
            rel = os.path.relpath(path, root_path)
            try:
                manifest[os.path.normcase(rel)] = os.path.getsize(path)
            except OSError:
                manifest[os.path.normcase(rel)] = -1
        return manifest

    @staticmethod
    def _walk_files(path: str):
        for root, _dirs, files in os.walk(path):
            for f in files:
                yield os.path.join(root, f)

    def _default_target(self, source: str) -> str:
        """根据源路径生成默认目标路径。"""
        # C:\Users\xxx\AppData\Roaming\Tencent\xwechat → D:\Migrated\Tencent\xwechat
        norm_source = os.path.normpath(source).lower()
        rel = source
        for prefix in (os.environ.get("APPDATA", ""), os.environ.get("LOCALAPPDATA", ""),
                       os.environ.get("USERPROFILE", ""), "C:\\"):
            if prefix and norm_source.startswith(os.path.normpath(prefix).lower()):
                rel = source[len(prefix):].lstrip("\\/")
                break
        return os.path.join(self.target_drive + "/", "Migrated", rel)

    @staticmethod
    def _is_process_running(name: str) -> bool:
        """检查进程是否在运行。"""
        import subprocess
        try:
            proc = subprocess.run(
                ["tasklist", "/FI", f"IMAGENAME eq {name}", "/NH"],
                capture_output=True, text=True, timeout=10,
            )
            return name.lower() in proc.stdout.lower()
        except Exception:
            return False

    @staticmethod
    def _normalize_process_list(value: Optional[str | list[str]]) -> list[str]:
        if not value:
            return []
        if isinstance(value, str):
            return [value]
        return [str(v) for v in value if v]

    def _audit(self, event_type: str, **fields) -> None:
        if self.audit:
            if event_type == "migration_started":
                self.audit.event(event_type, **fields)
            else:
                self.audit_error = record_outcome(self.audit, event_type, **fields)
