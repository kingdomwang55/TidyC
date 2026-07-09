"""Textual TUI for TidyC."""
from __future__ import annotations

from threading import Event
from pathlib import Path
from typing import Optional

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Footer, Header, Static, TabbedContent, TabPane

from core.analyzer import RuleAnalyzer
from core.artifacts import artifact_path
from core.audit import AuditLog
from core.cleaner import Cleaner
from core.doctor import analyze_doctor, report_to_json, scan_doctor_raw
from core.plan import build_plan, write_plan
from core.scanner import scan_system
from core.safety import create_restore_point
from llm.client import LLMClient
from tui.state import TuiState


class ConfirmExecuteScreen(ModalScreen[bool]):
    """Confirmation modal before real execution."""

    CSS = """
    ConfirmExecuteScreen {
        align: center middle;
    }

    #dialog {
        width: 72;
        height: auto;
        padding: 1 2;
        border: thick $error;
        background: $surface;
    }

    #dialog-buttons {
        height: 3;
        align: center middle;
    }
    """

    def __init__(self, selected_count: int, selected_mb: float):
        super().__init__()
        self.selected_count = selected_count
        self.selected_mb = selected_mb

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Static(
                "[bold red]Execute selected cleanup actions?[/]\n\n"
                f"Selected: {self.selected_count} actions\n"
                f"Estimated reclaim: {self.selected_mb:.0f} MB\n\n"
                "A plan and audit log will be written first. Deleted files go to the Recycle Bin.",
            )
            with Horizontal(id="dialog-buttons"):
                yield Button("Cancel", id="cancel", variant="default")
                yield Button("Execute", id="execute", variant="error")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "execute")


class DiskCleanerTUI(App):
    """A conservative TUI shell around the existing cleanup engine."""

    CSS = """
    Screen {
        layout: vertical;
    }

    #titlebar {
        height: 3;
        padding: 0 1;
        content-align: left middle;
        background: $accent;
        color: $text;
    }

    #summary {
        height: 3;
        padding: 0 1;
        border: solid $accent;
    }

    #main {
        height: 1fr;
    }

    #actions {
        width: 68%;
        height: 1fr;
    }

    #details {
        width: 32%;
        height: 1fr;
        padding: 1;
        border: solid $surface;
    }

    #buttons {
        height: 3;
        align: center middle;
    }

    #doctor-main {
        height: 1fr;
    }

    #doctor-findings {
        width: 62%;
        height: 1fr;
    }

    #doctor-details {
        width: 38%;
        height: 1fr;
        padding: 1;
        border: solid $surface;
    }

    #doctor-buttons {
        height: 3;
        align: center middle;
    }
    """

    BINDINGS = [
        Binding("r", "rescan", "Rescan"),
        Binding("f5", "run_doctor", "Run doctor"),
        Binding("space", "toggle", "Toggle"),
        Binding("s", "select_current", "Select row"),
        Binding("a", "select_safe", "Select safe"),
        Binding("d", "deselect_current", "Deselect row"),
        Binding("n", "clear_selection", "Deselect all"),
        Binding("x", "execute_dry_run", "Dry-run"),
        Binding("ctrl+x", "execute_real", "Execute"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, config: Optional[dict] = None, min_size: int = 50,
                 restore_point: bool = False):
        super().__init__()
        self.config = config or {}
        self.min_size = min_size
        self.restore_point = restore_point
        self.state = TuiState()
        self._tidyc_shutting_down = False
        self._cancel_event = Event()

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True, icon="MENU")
        yield Static(
            "[bold]TidyC Cockpit[/]  "
            "Tabs: Cleanup / Doctor  |  Top-left MENU opens app commands  |  "
            "R Rescan cleanup  |  F5 Run doctor  |  S Select row  |  Space Toggle",
            id="titlebar",
        )
        with TabbedContent(initial="cleanup-tab"):
            with TabPane("Cleanup", id="cleanup-tab"):
                yield Static("Press r to scan.", id="summary")
                with Horizontal(id="main"):
                    yield DataTable(id="actions")
                    yield Static("No action selected.", id="details")
                with Horizontal(id="buttons"):
                    yield Button("Rescan", id="btn_rescan", variant="primary")
                    yield Button("Select row", id="btn_select")
                    yield Button("Select safe", id="btn_safe")
                    yield Button("Deselect row", id="btn_deselect")
                    yield Button("Deselect all", id="btn_clear")
                    yield Button("Dry-run selected", id="btn_dry")
                    yield Button("Execute selected", id="btn_exec", variant="error")
            with TabPane("Doctor", id="doctor-tab"):
                yield Static("Press F5 or Run doctor to assess this workstation.", id="doctor-summary")
                with Horizontal(id="doctor-main"):
                    yield DataTable(id="doctor-findings")
                    yield Static("No doctor report yet.", id="doctor-details")
                with Horizontal(id="doctor-buttons"):
                    yield Button("Run doctor", id="btn_doctor", variant="primary")
                    yield Button("Save JSON", id="btn_doctor_save")
                    yield Button("Open Cleanup", id="btn_open_cleanup")
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#actions", DataTable)
        table.cursor_type = "row"
        table.add_columns("Sel", "Risk", "Size", "Action", "Source", "Name", "Reason")
        doctor_table = self.query_one("#doctor-findings", DataTable)
        doctor_table.cursor_type = "row"
        doctor_table.add_columns("Severity", "Category", "Title", "Evidence")
        self.action_rescan()

    def action_quit(self) -> None:
        self._request_shutdown()
        self.exit()

    def on_unmount(self) -> None:
        self._tidyc_shutting_down = True
        self._cancel_event.set()

    def _request_shutdown(self) -> None:
        self._tidyc_shutting_down = True
        self._cancel_event.set()

    def action_rescan(self) -> None:
        if self._tidyc_shutting_down:
            return
        self.query_one("#summary", Static).update("Scanning and analyzing... this may take a minute.")
        self.run_worker(self._scan_and_analyze, thread=True)

    def _scan_and_analyze(self) -> None:
        scan = scan_system(min_size_mb=self.min_size, cancel_event=self._cancel_event)
        if self._tidyc_shutting_down or self._cancel_event.is_set():
            return
        analyzer = self._make_analyzer()
        actions = analyzer.analyze(scan)
        if self._tidyc_shutting_down or self._cancel_event.is_set():
            return
        self.call_from_thread(self._apply_results, scan, actions)

    def _make_analyzer(self) -> RuleAnalyzer:
        llm_cfg = self.config.get("llm") or {}
        llm = LLMClient(llm_cfg) if llm_cfg else None
        target = (self.config.get("migration") or {}).get("target_drive", "D:")
        return RuleAnalyzer(llm_client=llm, target_drive=target)

    def _apply_results(self, scan, actions) -> None:
        if self._tidyc_shutting_down:
            return
        self.state.scan = scan
        self.state.actions = actions
        self.state.clear_selection()
        self._refresh_table()
        self._refresh_summary()
        self._refresh_details()

    def _refresh_table(self) -> None:
        table = self.query_one("#actions", DataTable)
        table.clear()
        for index, action in enumerate(self.state.actions):
            selected = "[green]✓[/]" if index in self.state.selected else "□"
            risk = self._risk_markup(action.risk)
            table.add_row(
                selected,
                risk,
                f"{action.size_mb:.0f} MB",
                action.action,
                action.source,
                action.name,
                action.suggestion[:60],
                key=str(index),
            )

    def _refresh_summary(self) -> None:
        summary = self.state.summary()
        c_disk = next((d for d in self.state.scan.disks if d.drive.upper().startswith("C")), None)
        disk_text = f"C: {c_disk.used_pct}% used / {c_disk.free_gb}GB free" if c_disk else "C: unknown"
        self.query_one("#summary", Static).update(
            f"{disk_text} | Actions: {summary['action_count']} | "
            f"Selected: {summary['selected_count']} | "
            f"[bold green]Selected reclaim: {summary['selected_mb']} MB[/] | "
            f"Plan: {self.state.last_plan_file or '-'} | Audit: {self.state.last_audit_file or '-'}"
        )

    def _refresh_details(self) -> None:
        details = self.query_one("#details", Static)
        table = self.query_one("#actions", DataTable)
        action = self._current_action()
        if not action:
            details.update("No action selected.")
            return
        selected_text = "yes" if table.cursor_row in self.state.selected else "no"
        details.update(
            f"[bold]{action.name}[/]\n\n"
            f"Risk: {self._risk_markup(action.risk)}\n"
            f"Size: {action.size_mb:.1f} MB\n"
            f"Action: {action.action}\n"
            f"Selected: {selected_text}\n"
            f"Source: {action.source}\n"
            f"Rule: {action.rule_id or '-'}\n\n"
            f"Path:\n{action.path}\n\n"
            f"Reason:\n{action.suggestion or '-'}\n\n"
            "Keys: S select row, Space/Enter toggle, D deselect row, N deselect all, X dry-run, Ctrl+X execute."
        )

    def _refresh_doctor(self) -> None:
        report = self.state.doctor_report
        table = self.query_one("#doctor-findings", DataTable)
        table.clear()
        if not report:
            self.query_one("#doctor-summary", Static).update(
                "Press F5 or Run doctor to assess this workstation."
            )
            self.query_one("#doctor-details", Static).update("No doctor report yet.")
            return

        self.query_one("#doctor-summary", Static).update(
            f"Score: [bold]{report.score}/100[/] | {report.verdict} | "
            f"Saved: {self.state.last_doctor_file or '-'}"
        )
        for index, finding in enumerate(report.findings):
            table.add_row(
                self._severity_markup(finding.severity),
                finding.category,
                finding.title,
                finding.evidence[:80],
                key=str(index),
            )
        self._refresh_doctor_details()

    def _refresh_doctor_details(self) -> None:
        details = self.query_one("#doctor-details", Static)
        report = self.state.doctor_report
        if not report:
            details.update("No doctor report yet.")
            return
        table = self.query_one("#doctor-findings", DataTable)
        finding = None
        if 0 <= table.cursor_row < len(report.findings):
            finding = report.findings[table.cursor_row]

        facts = report.facts
        machine = facts.get("machine", {})
        cpu = facts.get("cpu", {})
        memory = facts.get("memory", {})
        c_drive = facts.get("c_drive", {})
        header = (
            f"[bold]Key evidence[/]\n"
            f"Machine: {machine.get('manufacturer', '')} {machine.get('model', '')}\n"
            f"Board: {machine.get('baseboard', '-')}\n"
            f"CPU: {cpu.get('name', '-')} ({cpu.get('cores', 0)}C/{cpu.get('logical_processors', 0)}T)\n"
            f"Memory: {memory.get('total_gb', 0)} GB, free {memory.get('free_gb', 0)} GB, "
            f"slots {memory.get('slots_used', 0)}/{memory.get('slots_total', 0)}\n"
            f"C: {c_drive.get('free_gb', 0)} GB free, used {c_drive.get('used_pct', 0)}%\n"
            f"NVMe: {'yes' if facts.get('has_nvme') else 'not detected'}\n"
        )
        if finding:
            current = (
                f"\n[bold]Selected finding[/]\n"
                f"{finding.severity} | {finding.category}\n"
                f"{finding.title}\n\n"
                f"Evidence:\n{finding.evidence}\n\n"
                f"Recommendation:\n{finding.recommendation}\n"
            )
        else:
            current = "\nNo finding selected.\n"

        next_steps = self._numbered_section("Next steps", report.priority_plan)
        budget = self._numbered_section("Budget ladder", report.budget_plan)
        checks = self._numbered_section("Verify before buying", report.verification_needed)
        avoid = self._numbered_section("Avoid for now", report.not_recommended)
        software = self._numbered_section("Software plan", report.software_plan)
        hardware = self._numbered_section("Hardware plan", report.upgrade_plan)
        details.update(header + current + next_steps + budget + checks + avoid + software + hardware)

    def _numbered_section(self, title: str, items: list[str]) -> str:
        if not items:
            return ""
        body = "\n".join(f"{i}. {item}" for i, item in enumerate(items, 1))
        return f"\n[bold]{title}[/]\n{body}\n"

    def _current_action(self):
        table = self.query_one("#actions", DataTable)
        if table.cursor_row < 0 or table.cursor_row >= len(self.state.actions):
            return None
        return self.state.actions[table.cursor_row]

    def _risk_markup(self, risk: str) -> str:
        colors = {"safe": "green", "low": "cyan", "medium": "yellow", "high": "red"}
        return f"[{colors.get(risk, 'white')}]{risk}[/]"

    def _severity_markup(self, severity: str) -> str:
        colors = {
            "critical": "red",
            "high": "red",
            "medium": "yellow",
            "low": "cyan",
            "info": "green",
        }
        return f"[{colors.get(severity, 'white')}]{severity}[/]"

    def action_toggle(self) -> None:
        table = self.query_one("#actions", DataTable)
        if self.state.toggle(table.cursor_row):
            self._refresh_table()
            self._refresh_summary()
            self._refresh_details()
        elif not self.state.is_selectable(table.cursor_row):
            self.notify("This row cannot be selected.", severity="warning")

    def action_select_current(self) -> None:
        table = self.query_one("#actions", DataTable)
        if self.state.select(table.cursor_row):
            self._refresh_table()
            self._refresh_summary()
            self._refresh_details()
        elif not self.state.is_selectable(table.cursor_row):
            self.notify("This row cannot be selected.", severity="warning")

    def action_select_safe(self) -> None:
        self.state.auto_select_safe()
        self._refresh_table()
        self._refresh_summary()
        self._refresh_details()

    def action_deselect_current(self) -> None:
        table = self.query_one("#actions", DataTable)
        if self.state.deselect(table.cursor_row):
            self._refresh_table()
            self._refresh_summary()
            self._refresh_details()

    def action_clear_selection(self) -> None:
        if self.state.clear_selection():
            self._refresh_table()
            self._refresh_summary()
            self._refresh_details()

    def action_execute_dry_run(self) -> None:
        self._execute_selected(dry_run=True)

    def action_execute_real(self) -> None:
        selected = self.state.selected_actions()
        if not selected:
            self.notify("No executable actions selected.", severity="warning")
            return
        self.push_screen(
            ConfirmExecuteScreen(len(selected), sum(a.size_mb for a in selected)),
            lambda confirmed: self._execute_selected(dry_run=False) if confirmed else None,
        )

    def action_run_doctor(self) -> None:
        if self._tidyc_shutting_down:
            return
        self.query_one("#doctor-summary", Static).update(
            "Collecting workstation hardware and performance signals..."
        )
        self.run_worker(self._doctor_worker, thread=True)

    def _doctor_worker(self) -> None:
        raw = scan_doctor_raw(cancel_event=self._cancel_event)
        if self._tidyc_shutting_down or self._cancel_event.is_set():
            return
        if not raw:
            self.call_from_thread(
                lambda: self.notify("Doctor scan failed.", severity="error", timeout=8)
            )
            return
        report = analyze_doctor(raw)
        if self._tidyc_shutting_down or self._cancel_event.is_set():
            return
        self.call_from_thread(self._apply_doctor_report, report)

    def _apply_doctor_report(self, report) -> None:
        if self._tidyc_shutting_down:
            return
        self.state.doctor_report = report
        self._refresh_doctor()

    def action_save_doctor(self) -> None:
        if not self.state.doctor_report:
            self.notify("Run doctor first.", severity="warning")
            return
        path = artifact_path("plans", "doctor-report", "json")
        Path(path).write_text(report_to_json(self.state.doctor_report), encoding="utf-8")
        self.state.last_doctor_file = path
        self._refresh_doctor()
        self.notify(f"Doctor report saved: {path}", timeout=8)

    def action_open_cleanup(self) -> None:
        try:
            self.query_one(TabbedContent).active = "cleanup-tab"
        except Exception:
            pass

    def _execute_selected(self, dry_run: bool) -> None:
        if self._tidyc_shutting_down:
            return
        selected_indices = [
            index for index in sorted(self.state.selected)
            if self.state.is_selectable(index)
        ]
        selected = [self.state.actions[index] for index in selected_indices]
        if not selected:
            self.notify("No executable actions selected.", severity="warning")
            return
        self.query_one("#summary", Static).update("Executing selected actions...")
        self.run_worker(lambda: self._execute_worker(selected, selected_indices, dry_run), thread=True)

    def _execute_worker(self, selected, selected_indices: list[int], dry_run: bool) -> None:
        if self._tidyc_shutting_down:
            return
        if not dry_run and self.restore_point:
            create_restore_point("TidyC TUI execution")
        plan = build_plan(self.state.scan, selected)
        plan_file = artifact_path("plans", "tui-plan", "json")
        audit_file = artifact_path("audits", "tui-audit", "jsonl")
        write_plan(plan, plan_file)
        audit = AuditLog(audit_file, "tui-clean")
        audit.event("plan_written", plan_file=plan_file, selected_count=len(selected), dry_run=dry_run)
        stats = Cleaner(dry_run=dry_run, audit=audit).execute(selected)
        audit.event("execution_summary", stats=stats, plan_file=plan_file)
        if self._tidyc_shutting_down:
            return
        self.call_from_thread(
            self._execution_finished,
            plan_file,
            audit_file,
            stats,
            selected_indices,
            dry_run,
        )

    def _execution_finished(
        self,
        plan_file: str,
        audit_file: str,
        stats: dict,
        selected_indices: list[int],
        dry_run: bool,
    ) -> None:
        if self._tidyc_shutting_down:
            return
        self.state.last_plan_file = plan_file
        self.state.last_audit_file = audit_file
        removed_count = 0
        if not dry_run:
            completed_paths = set(stats.get("completed_paths", []))
            remove_indices = [
                index for index in selected_indices
                if index < len(self.state.actions)
                and self.state.actions[index].path in completed_paths
            ]
            removed_count = self.state.remove_indices(remove_indices)
            if removed_count:
                self._refresh_table()
        self._refresh_summary()
        self._refresh_details()
        remove_text = f" removed={removed_count}" if removed_count else ""
        self.notify(
            f"Done: success={stats['success']} failed={stats['failed']} skipped={stats['skipped']}{remove_text}",
            timeout=8,
        )

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.data_table.id == "doctor-findings":
            self._refresh_doctor_details()
        else:
            self.action_toggle()

    def on_data_table_row_highlighted(self, _event: DataTable.RowHighlighted) -> None:
        if _event.data_table.id == "doctor-findings":
            self._refresh_doctor_details()
        else:
            self._refresh_details()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        mapping = {
            "btn_rescan": self.action_rescan,
            "btn_select": self.action_select_current,
            "btn_safe": self.action_select_safe,
            "btn_deselect": self.action_deselect_current,
            "btn_clear": self.action_clear_selection,
            "btn_dry": self.action_execute_dry_run,
            "btn_exec": self.action_execute_real,
            "btn_doctor": self.action_run_doctor,
            "btn_doctor_save": self.action_save_doctor,
            "btn_open_cleanup": self.action_open_cleanup,
        }
        handler = mapping.get(event.button.id)
        if handler:
            handler()


def run_tui(config: Optional[dict] = None, min_size: int = 50, restore_point: bool = False) -> None:
    DiskCleanerTUI(config=config, min_size=min_size, restore_point=restore_point).run()
