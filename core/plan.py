"""Plan serialization helpers for scan/analyze results."""
from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Iterable

from .models import CleanupAction, ScanResult
from .policy import reclaimable_size_mb


def build_plan(scan: ScanResult, actions: Iterable[CleanupAction]) -> dict:
    """Build a stable, auditable cleanup plan."""
    action_list = list(actions)
    return {
        "schema_version": 1,
        "generated_at": datetime.now().astimezone().isoformat(),
        "summary": {
            "action_count": len(action_list),
            "estimated_reclaim_mb": reclaimable_size_mb(action_list),
            "risk_counts": _risk_counts(action_list),
            "source_counts": _source_counts(action_list),
        },
        "scan": asdict(scan),
        "actions": [asdict(a) for a in action_list],
    }


def write_plan(plan: dict, path: str) -> None:
    """Write a cleanup plan as UTF-8 JSON."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(plan_to_json(plan), encoding="utf-8")


def plan_to_json(plan: dict) -> str:
    return json.dumps(plan, ensure_ascii=False, indent=2)


def _risk_counts(actions: list[CleanupAction]) -> dict:
    counts = {}
    for action in actions:
        counts[action.risk] = counts.get(action.risk, 0) + 1
    return counts


def _source_counts(actions: list[CleanupAction]) -> dict:
    counts = {}
    for action in actions:
        counts[action.source] = counts.get(action.source, 0) + 1
    return counts
