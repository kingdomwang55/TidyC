"""Runtime path helpers for source, editable install, and frozen releases."""
from __future__ import annotations

import sys
from pathlib import Path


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


def output_root() -> Path:
    """Default writable output root for plans, audits, and logs."""
    return Path.cwd()
