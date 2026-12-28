"""安全层：风险分级、白名单、回收站删除、dry-run、操作日志。"""
from __future__ import annotations

import logging
import ntpath
import os
import subprocess
import sys
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

# 永不触碰的系统目录白名单（前缀匹配，不区分大小写）
WHITELIST_PREFIXES = (
    r"C:\Windows",
    r"C:\Program Files",
    r"C:\Program Files (x86)",
    r"C:\ProgramData",
    r"C:\Boot",
    r"C:\Recovery",
    r"C:\System Volume Information",
    r"C:\$Recycle.Bin",
)

# 高风险关键词（出现即升级为 high）
HIGH_RISK_KEYWORDS = (
    "system32", "drivers", "registry", "sam", "security",
    "config", "profile", "desktop", "documents", "pictures",
)

logger = logging.getLogger("tidyc")


def setup_logging(log_file: str = "cleanup.log") -> None:
    """配置日志，同时输出到文件和控制台。"""
    log_path = Path(log_file)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler(log_path, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )


@contextmanager
def suspend_console_logging(logger=None):
    """Keep file/audit logging active without writing over a running TUI.

    StreamHandler retains the original stdout/stderr object, so Textual's own
    redirection cannot intercept it. Suspend only non-file stream handlers and
    restore those exact handlers on exit; CLI logging remains unchanged.
    """
    target = logger if logger is not None else logging.getLogger()
    suspended = [
        handler for handler in target.handlers
        if isinstance(handler, logging.StreamHandler)
        and not isinstance(handler, logging.FileHandler)
    ]
    for handler in suspended:
        target.removeHandler(handler)
    try:
        yield
    finally:
        for handler in suspended:
            if handler not in target.handlers:
                target.addHandler(handler)


@lru_cache(maxsize=1)
def _protected_roots(prefixes: tuple[str, ...]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """只复用保护目录和子目录前缀，不缓存候选路径或判断结果。"""
    roots = tuple(ntpath.normcase(ntpath.normpath(p)) for p in prefixes)
    return roots, tuple(root + ntpath.sep for root in roots)


def is_whitelisted(path: str) -> bool:
    """路径是否在白名单内（永不触碰）。"""
    norm = ntpath.normcase(ntpath.normpath(path))
    roots, children = _protected_roots(tuple(WHITELIST_PREFIXES))
    return norm in roots or norm.startswith(children)


def assess_risk(path: str, base_risk: str) -> str:
    """根据路径特征升级风险等级。"""
    norm = os.path.normpath(path).lower()
    if is_whitelisted(path):
        return "high"
    if any(k in norm for k in HIGH_RISK_KEYWORDS):
        return "high"
    return base_risk


def send_to_trash(path: str) -> bool:
    """删除到回收站（可恢复）。缺少 send2trash 时拒绝删除。"""
    try:
        from send2trash import send2trash
        send2trash(path)
        logger.info(f"已移至回收站: {path}")
        return True
    except ImportError:
        logger.error("未安装 send2trash，已拒绝删除。请先运行: pip install send2trash")
        return False
    except Exception as e:
        logger.error(f"移至回收站失败 {path}: {e}")
        return False


def delete_contents(path: str) -> tuple[list[str], list[str]]:
    """清空目录内容（保留目录本身），返回 (已移入回收站路径, 失败路径)。"""
    p = Path(path)
    if not p.exists():
        return [], []
    try:
        items = list(p.iterdir())
    except OSError as e:
        logger.error(f"读取目录失败 {path}: {e}")
        return [], [path]
    deleted = []
    failed = []
    for item in items:
        if send_to_trash(str(item)):
            deleted.append(str(item))
        else:
            failed.append(str(item))
    return deleted, failed


def run_shell_cmd(cmd: str) -> tuple:
    """运行 shell 命令，返回 (returncode, output)。"""
    logger.info(f"执行命令: {cmd}")
    try:
        proc = subprocess.run(["cmd.exe", "/c", cmd], capture_output=True,
                              text=True, timeout=300)
        return proc.returncode, (proc.stdout + proc.stderr).strip()
    except subprocess.TimeoutExpired:
        return 1, "命令超时"
    except Exception as e:
        return 1, str(e)


def create_symlink(target: str, link: str) -> bool:
    """创建目录符号链接 link -> target（需管理员权限）。"""
    # mklink /D 需要管理员或开发者模式
    cmd = f'mklink /D "{link}" "{target}"'
    rc, out = run_shell_cmd(cmd)
    if rc == 0:
        logger.info(f"已创建符号链接: {link} -> {target}")
        return True
    logger.error(f"创建符号链接失败: {out}")
    return False


def create_restore_point(description: str = "TidyC before execution") -> bool:
    """Try to create a Windows restore point. Requires admin and System Restore enabled."""
    cmd = [
        "powershell",
        "-NoProfile",
        "-ExecutionPolicy", "Bypass",
        "-Command",
        f"Checkpoint-Computer -Description {description!r} -RestorePointType MODIFY_SETTINGS",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except Exception as e:
        logger.error(f"创建系统还原点失败: {e}")
        return False
    if proc.returncode == 0:
        logger.info("系统还原点创建成功")
        return True
    logger.error(f"创建系统还原点失败: {(proc.stdout + proc.stderr).strip()}")
    return False


class DryRun:
    """dry-run 上下文管理器：记录本应执行的操作而不真正执行。"""
    def __init__(self):
        self.actions = []

    def record(self, description: str) -> None:
        self.actions.append(description)
        logger.info(f"[DRY-RUN] {description}")
