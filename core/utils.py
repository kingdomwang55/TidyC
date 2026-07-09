"""共享工具函数。"""
from __future__ import annotations

import os


def dir_size_mb(path: str) -> float:
    """获取目录大小(MB)。"""
    if not os.path.exists(path):
        return 0.0
    total = 0
    try:
        for root, _dirs, files in os.walk(path):
            for f in files:
                try:
                    total += os.path.getsize(os.path.join(root, f))
                except OSError:
                    pass
    except OSError:
        pass
    return total / (1024 * 1024)


def children_of(path: str) -> list:
    """快速列出直接子目录名称（不递归）。"""
    try:
        return [e.name for e in os.scandir(path) if e.is_dir()]
    except OSError:
        return []
