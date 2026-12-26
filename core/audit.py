"""Execution audit log helpers."""
from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional


class AuditLog:
    """Append-only JSONL audit log for cleanup/migration execution."""

    def __init__(self, path: str, operation: str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.operation = operation
        self.operation_id = str(uuid.uuid4())

    def event(self, event_type: str, **fields) -> None:
        record = {
            "schema_version": 1,
            "timestamp": datetime.now().astimezone().isoformat(),
            "operation_id": self.operation_id,
            "operation": self.operation,
            "event": event_type,
            **fields,
        }
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")


def record_outcome(audit, event_type: str, **fields) -> str | None:
    """After an operation, keep its result even if the audit device fails."""
    try:
        audit.event(event_type, **fields)
    except Exception as exc:
        return f"{event_type}: {exc}"
    return None


def finish_cleanup(audit, stats: dict, plan_file: str) -> None:
    if not stats.get("audit_error"):
        error = record_outcome(audit, "execution_summary", stats=stats, plan_file=plan_file)
        if error:
            stats["audit_error"] = error


def read_latest_event(path: str, event_type: Optional[str] = None) -> Optional[dict]:
    """Return the last event from an audit JSONL file, optionally filtered by type."""
    latest = None
    p = Path(path)
    if not p.exists():
        return None
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event_type is None or record.get("event") == event_type:
            latest = record
    return latest
