"""Artifact path helpers for plans and audit logs."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from .paths import output_root


def timestamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def artifact_path(kind: str, name: str, suffix: str, base_dir: str | Path | None = None) -> str:
    root = Path(base_dir) if base_dir else output_root()
    base = root / kind
    base.mkdir(parents=True, exist_ok=True)
    return str(base / f"{name}-{timestamp()}.{suffix}")
