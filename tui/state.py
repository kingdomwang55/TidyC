"""TUI state helpers."""
from __future__ import annotations

from dataclasses import dataclass, field

from core.doctor import DoctorReport
from core.models import CleanupAction, ScanResult


@dataclass
class TuiState:
    scan: ScanResult = field(default_factory=ScanResult)
    actions: list[CleanupAction] = field(default_factory=list)
    selected: set[int] = field(default_factory=set)
    last_plan_file: str = ""
    last_audit_file: str = ""
    doctor_report: DoctorReport | None = None
    last_doctor_file: str = ""

    def auto_select_safe(self) -> None:
        self.selected = {
            i for i, action in enumerate(self.actions)
            if action.risk == "safe" and action.action != "skip"
        }

    def selected_actions(self) -> list[CleanupAction]:
        return [
            action for i, action in enumerate(self.actions)
            if i in self.selected and action.risk != "high" and action.action != "skip"
        ]

    def is_selectable(self, index: int) -> bool:
        if index < 0 or index >= len(self.actions):
            return False
        action = self.actions[index]
        return action.risk != "high" and action.action != "skip"

    def toggle(self, index: int) -> bool:
        if not self.is_selectable(index):
            return False
        if index in self.selected:
            self.selected.remove(index)
        else:
            self.selected.add(index)
        return True

    def select(self, index: int) -> bool:
        if not self.is_selectable(index):
            return False
        if index in self.selected:
            return False
        self.selected.add(index)
        return True

    def deselect(self, index: int) -> bool:
        if index not in self.selected:
            return False
        self.selected.remove(index)
        return True

    def clear_selection(self) -> bool:
        if not self.selected:
            return False
        self.selected.clear()
        return True

    def remove_indices(self, indices: list[int] | set[int]) -> int:
        remove_set = {
            index for index in indices
            if 0 <= index < len(self.actions)
        }
        if not remove_set:
            return 0

        self.actions = [
            action for index, action in enumerate(self.actions)
            if index not in remove_set
        ]

        remapped = set()
        for index in self.selected:
            if index in remove_set:
                continue
            shift = sum(1 for removed in remove_set if removed < index)
            remapped.add(index - shift)
        self.selected = remapped
        return len(remove_set)

    def summary(self) -> dict:
        selected = self.selected_actions()
        return {
            "action_count": len(self.actions),
            "selected_count": len(selected),
            "selected_mb": round(sum(a.size_mb for a in selected), 1),
        }
