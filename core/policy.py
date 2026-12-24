"""Central cleanup-action policy helpers.

Keep executable/auto-safe/reclaimable predicates in one place so the analyzer,
CLI, TUI, planner, reporter, and cleaner agree on the same rules.
"""
from __future__ import annotations

from .models import CleanupAction
from .safety import is_whitelisted

RAW_DELETE_ACTIONS = frozenset({"delete_dir", "delete_contents"})
EXECUTABLE_ACTIONS = frozenset({"delete_dir", "delete_contents", "shell_cmd"})
EXECUTABLE_RISKS = frozenset({"safe", "low", "medium"})


def normalize_risk(action_type: str, risk: str) -> str:
    """Raw directory deletion must never be marked safe."""
    if action_type in RAW_DELETE_ACTIONS and risk == "safe":
        return "low"
    return risk


def effective_risk(action: CleanupAction) -> str:
    return normalize_risk(action.action, action.risk)


def is_executable_action(action: CleanupAction) -> bool:
    if action.action not in EXECUTABLE_ACTIONS:
        return False
    if action.action == "shell_cmd" and not action.cmd:
        return False
    if effective_risk(action) not in EXECUTABLE_RISKS:
        return False
    if is_whitelisted(action.path):
        return False
    return True


def is_auto_safe_action(action: CleanupAction) -> bool:
    """Actions selected automatically by -y or TUI 'select safe'."""
    return is_executable_action(action) and effective_risk(action) == "safe"


def reclaimable_size_mb(actions) -> float:
    """Total size of actions that can actually be executed for cleanup."""
    return round(sum(a.size_mb for a in actions if is_executable_action(a)), 1)
