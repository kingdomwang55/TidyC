"""扫描模块：调用 PowerShell 脚本收集系统与磁盘信息。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Optional

from .models import (
    SystemInfo, DiskInfo, DirEntry, ProcessInfo, ScanResult,
)
from .paths import resource_path

# 脚本目录
_SCRIPTS_DIR = resource_path("scripts", "powershell")


def _run_powershell(script: Path, args: list, timeout: int = 300, cancel_event=None) -> dict:
    """运行 PowerShell 脚本并解析 JSON 输出。

    通过临时文件传递 JSON，规避中文 Windows 控制台 GBK 编码问题。
    """
    # 用临时文件接收 UTF-8 JSON
    fd, tmp_path = tempfile.mkstemp(suffix=".json", prefix="adc_scan_")
    os.close(fd)
    try:
        cmd = [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy", "Bypass",
            "-File", str(script),
        ] + args + ["-OutFile", tmp_path]
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,   # JSON 走文件，stdout 不需要
                stderr=subprocess.PIPE,
            )
            start = time.monotonic()
            while proc.poll() is None:
                if cancel_event is not None and cancel_event.is_set():
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=3)
                    return {}
                if time.monotonic() - start > timeout:
                    proc.kill()
                    proc.wait(timeout=3)
                    print(f"[!] 扫描超时: {script.name}", file=sys.stderr)
                    return {}
                time.sleep(0.1)
            stderr = proc.stderr.read() if proc.stderr else b""
        except FileNotFoundError:
            print("[!] 未找到 powershell，仅支持 Windows", file=sys.stderr)
            return {}

        # stderr 用容错解码（PowerShell 在中文系统输出 GBK）
        err = stderr.decode("utf-8", errors="replace") if stderr else ""

        # 优先看 JSON 文件是否生成（脚本可能返回非 0 但已写出文件）
        if os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 0:
            try:
                with open(tmp_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except json.JSONDecodeError as e:
                print(f"[!] JSON 解析失败 {script.name}: {e}", file=sys.stderr)
                return {}

        if proc.returncode != 0:
            print(f"[!] 脚本执行失败 {script.name}: {err[:500]}", file=sys.stderr)
        return {}
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def _parse_entries(raw: list) -> list:
    if isinstance(raw, dict):
        raw = [raw]  # PowerShell unwraps a single directory.
    return [DirEntry(
        name=e.get("name", ""),
        path=e.get("path", ""),
        size_mb=e.get("size_mb", 0.0),
        is_dir=e.get("is_dir", True),
        children=_parse_entries(e.get("children", [])),
    ) for e in (raw or [])]


def scan_system(min_size_mb: int = 50, deep: bool = False, cancel_event=None) -> ScanResult:
    """全系统扫描，返回 ScanResult。"""
    args = ["-MinSizeMB", str(min_size_mb)]
    if deep:
        args.append("-Deep")
    raw = _run_powershell(_SCRIPTS_DIR / "scan_system.ps1", args, cancel_event=cancel_event)

    if not raw:
        return ScanResult(scan_error="系统扫描不完整，请检查 PowerShell、权限或超时信息")

    sys_raw = raw.get("system", {})
    system = SystemInfo(
        os=sys_raw.get("os", ""),
        cpu=sys_raw.get("cpu", ""),
        cores=sys_raw.get("cores", 0),
        ram_total_gb=sys_raw.get("ram_total_gb", 0.0),
        ram_free_gb=sys_raw.get("ram_free_gb", 0.0),
        gpu=sys_raw.get("gpu", ""),
    )
    disks = [DiskInfo(**d) for d in raw.get("disks", [])]
    c_top = [DirEntry(name=d.get("name", ""), path=d.get("path", ""),
                      size_mb=d.get("size_mb", 0.0))
             for d in raw.get("c_top_dirs", [])]
    procs = [ProcessInfo(**p) for p in raw.get("top_processes", [])]

    return ScanResult(
        system=system,
        disks=disks,
        c_top_dirs=c_top,
        appdata_local=_parse_entries(raw.get("appdata_local", [])),
        appdata_roaming=_parse_entries(raw.get("appdata_roaming", [])),
        windows_cache=_parse_entries(raw.get("windows_cache", [])),
        top_processes=procs,
        generated_at=raw.get("generated_at", ""),
    )


def scan_app(base_path: str, min_size_mb: int = 10, depth: int = 2, cancel_event=None) -> Optional[DirEntry]:
    """对指定应用基目录深扫，返回带 children 的 DirEntry。"""
    raw = _run_powershell(_SCRIPTS_DIR / "scan_app.ps1",
                          ["-BasePath", base_path, "-MinSizeMB", str(min_size_mb),
                           "-Depth", str(depth)], cancel_event=cancel_event)
    if not raw:
        return None
    return DirEntry(
        name=Path(base_path).name,
        path=base_path,
        size_mb=raw.get("total_mb", 0.0),
        is_dir=True,
        children=_parse_entries(raw.get("entries", [])),
    )
