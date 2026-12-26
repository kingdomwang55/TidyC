"""Read-only file discovery and checks for a confirmed temporary-file list."""
from __future__ import annotations

import heapq
import os
import stat
import time
from dataclasses import dataclass, field
from pathlib import Path


def _linked(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _plain_path(path):
    # On Windows a junction can redirect a parent even if the leaf looks ordinary.
    return all(not _linked(p.lstat()) for p in (*reversed(path.parents), path))


@dataclass
class Coverage:
    inspected: int = 0
    denied: int = 0
    errors: int = 0
    links: int = 0
    cancelled: bool = False


def walk_files(root, coverage, cancel=None, progress=None):
    root = Path(os.path.abspath(root))
    if not _plain_path(root) or not root.is_dir():
        raise OSError(f"请选择普通目录，不能扫描链接或重解析点：{root}")
    pending = [root]
    last = time.monotonic()
    while pending:
        if cancel and cancel.is_set():
            coverage.cancelled = True
            return
        current = pending.pop()
        try:
            if _linked(current.lstat()):
                coverage.links += 1
                continue
            with os.scandir(current) as entries:
                for item in entries:
                    if cancel and cancel.is_set():
                        coverage.cancelled = True
                        return
                    if progress and time.monotonic() - last >= 0.25:
                        progress(coverage.inspected, str(current))
                        last = time.monotonic()
                    try:
                        info = item.stat(follow_symlinks=False)
                        if _linked(info):
                            coverage.links += 1
                        elif stat.S_ISDIR(info.st_mode):
                            pending.append(Path(item.path))
                        elif stat.S_ISREG(info.st_mode):
                            coverage.inspected += 1
                            yield item.path, info
                    except PermissionError:
                        coverage.denied += 1
                    except OSError:
                        coverage.errors += 1
        except OSError as exc:
            if current == root:
                raise
            if isinstance(exc, PermissionError):
                coverage.denied += 1
            else:
                coverage.errors += 1


@dataclass(frozen=True)
class Candidate:
    path: str
    device: int
    inode: int
    size: int
    modified: int
    changed: int


def _snapshot(path):
    # DirEntry.stat on Windows may omit the file identifier.
    info = os.lstat(path)
    if _linked(info) or not stat.S_ISREG(info.st_mode) or not info.st_ino:
        return None
    return Candidate(path, info.st_dev, info.st_ino, info.st_size,
                     info.st_mtime_ns, info.st_ctime_ns)


def old_files(root, days):
    cutoff = time.time_ns() - days * 86400 * 10**9
    coverage = Coverage()
    files = []
    for path, info in walk_files(root, coverage):
        if info.st_mtime_ns <= cutoff:
            try:
                item = _snapshot(path)
                if item and item.modified <= cutoff:
                    files.append(item)
            except OSError:
                coverage.errors += 1
    return files, coverage


def unchanged(root, item):
    path = Path(item.path)
    try:
        return (path.is_absolute() and path.is_relative_to(Path(root).absolute())
                and ".." not in path.parts and _plain_path(path)
                and _snapshot(item.path) == item)
    except OSError:
        return False


def advice(path):
    p = Path(path)
    ext = p.suffix.lower()
    parts = {part.lower() for part in p.parts}
    if ext in {".vhd", ".vhdx", ".vmdk", ".qcow2"}:
        return "虚拟磁盘", "检查 Docker、WSL 或虚拟机的存储设置，勿直接删除"
    if ext in {".gguf", ".safetensors", ".onnx"} or ".ollama" in parts:
        return "模型", "核对使用情况和重新下载成本，优先考虑迁移"
    if ext in {".bak", ".old", ".pst", ".ost", ".db", ".sqlite", ".sql"}:
        return "数据或备份", "确认归属及其他副本，保留原件"
    if ext in {".sys", ".dll"} or "windows" in parts:
        return "系统组件", "保留，使用系统工具检查"
    if ".git" in parts or any(part.startswith("onedrive") for part in parts):
        return "版本库或同步数据", "检查版本历史和同步范围，勿直接删除"
    if ext in {".log", ".dmp"}:
        return "诊断资料", "确认应用是否正在写入、是否仍需排错"
    return "待核实", "打开所属应用核对用途"


@dataclass
class LargeReport:
    coverage: Coverage = field(default_factory=Coverage)
    matches: int = 0
    files: list = field(default_factory=list)


def scan_large(root, min_mb=500, limit=200, cancel=None, progress=None):
    report = LargeReport()
    largest = []
    for path, info in walk_files(root, report.coverage, cancel, progress):
        if info.st_size < min_mb * 1024**2:
            continue
        report.matches += 1
        row = (info.st_size, path, info.st_mtime)
        if len(largest) < limit:
            heapq.heappush(largest, row)
        else:
            heapq.heappushpop(largest, row)
    for size, path, modified in sorted(largest, reverse=True):
        kind, hint = advice(path)
        report.files.append(dict(path=path, size_bytes=size, modified=modified,
                                 kind=kind, advice=hint))
    return report
