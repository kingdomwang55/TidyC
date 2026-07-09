"""Runtime path helpers for source, editable install, and frozen releases."""
from __future__ import annotations

import sys
from pathlib import Path
import os


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def resource_root() -> Path:
    """Root containing bundled read-only resources such as rules and scripts."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS")).resolve()
    return Path(__file__).resolve().parent.parent


def app_root() -> Path:
    """Directory containing the executable in frozen mode, else project root."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def resource_path(*parts: str) -> Path:
    return resource_root().joinpath(*parts)


def app_path(*parts: str) -> Path:
    return app_root().joinpath(*parts)


def user_data_root() -> Path:
    """Writable per-user directory used when cwd is unsafe or read-only."""
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    if base:
        root = Path(base) / "TidyC"
    else:
        root = Path.home() / ".tidyc"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _is_windows_system_path(path: Path) -> bool:
    windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot")
    if not windir:
        return False
    try:
        resolved = path.resolve()
        windows_root = Path(windir).resolve()
    except OSError:
        return False
    system32 = windows_root / "System32"
    return resolved == windows_root or resolved == system32


def _can_write_directory(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".tidyc-write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def output_root() -> Path:
    """Default writable output root for plans, audits, and logs."""
    override = os.environ.get("TIDYC_OUTPUT_DIR")
    if override:
        root = Path(override)
        root.mkdir(parents=True, exist_ok=True)
        return root

    cwd = Path.cwd()
    if _is_windows_system_path(cwd) or not _can_write_directory(cwd):
        return user_data_root()
    return cwd
