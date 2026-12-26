"""共享工具函数。"""
from __future__ import annotations

import os


def dir_size_mb(path: str) -> float:
    """获取目录大小(MB)。"""
    return dir_size_and_activity(path)[0]


def dir_size_and_activity(path: str, since: float | None = None) -> tuple[float, bool]:
    """Measure size and flag recent writes observed on the root or its files.

    A negative result does not certify inactivity of child directories.
    """
    try:
        root_info = os.stat(path)
    except (OSError, ValueError):
        return 0.0, False
    active = since is not None and root_info.st_mtime >= since
    total = 0
    try:
        for root, _dirs, files in os.walk(path):
            for f in files:
                try:
                    info = os.stat(os.path.join(root, f))
                    total += info.st_size
                    if since is not None and not active:
                        active = info.st_mtime >= since
                except OSError:
                    pass
    except OSError:
        pass
    return total / (1024 * 1024), active


def children_of(path: str) -> list:
    """快速列出直接子目录名称（不递归）。"""
    try:
        return [e.name for e in os.scandir(path) if e.is_dir()]
    except OSError:
        return []
