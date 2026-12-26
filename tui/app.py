"""Textual TUI for TidyC."""
from __future__ import annotations

from threading import Event
from time import monotonic
from datetime import datetime
from rich.text import Text
from core.files import scan_large
from pathlib import Path
from typing import Optional

from textual.app import App, ComposeResult
from textual.binding import Binding
from tui.motion import ActionTable, Activity, Control, FAST, SETTLE, EASE, paint, reduced_motion, settle
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Header, Static, TabbedContent, TabPane

from core.analyzer import RuleAnalyzer
from core.artifacts import artifact_path
from core.audit import AuditLog, finish_cleanup
from core.cleaner import Cleaner
from core.doctor import analyze_doctor, report_to_json, scan_doctor_raw
from core.plan import build_plan, write_plan
from core.scanner import scan_system
from core.reporter import get_c_drive_free_mb
from core.safety import create_restore_point
from llm.client import LLMClient
from tui.state import TuiState
from core import history, language
from tui.i18n import BUTTONS, COMPACT, COLUMNS, FILE_LABELS, LABELS, TABS, action_text, doctor_text


class ConfirmExecuteScreen(ModalScreen[bool]):
    """Confirmation modal before real execution."""

    CSS = """
    ConfirmExecuteScreen {
        align: center middle;
    }

    #dialog {
        width: 72;
        max-width: 100%;
        max-height: 100%;
        overflow-y: auto;
        height: auto;
        padding: 1 2;
        border: thick $error;
        background: $surface;
    }

    #dialog-buttons Button { width: auto; min-width: 8; }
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
            yield Static(self.app.t(
                f"[bold red]确认执行清理？[/]\n\n已选 {self.selected_count} 项，预计处理 {self.selected_mb:.1f} MiB。\n\n"
                "将先保存计划和审计。文件移入回收站，工具命令可能无法撤销。",
                "[bold red]Execute selected cleanup actions?[/]\n\n"
                f"Selected: {self.selected_count} actions\n"
                f"Estimated reclaim: {self.selected_mb:.0f} MB\n\n"
                "A plan and audit log will be written first. File removals use the Recycle Bin. Tool commands may be irreversible."),
            )
            with Horizontal(id="dialog-buttons"):
                yield Control(self.app.t("取消", "Cancel"), id="cancel", variant="default")
                yield Control(self.app.t("确认执行", "Execute"), id="execute", variant="error")

    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def on_mount(self):
        self.closing = False
        self.query_one("#cancel", Button).focus()
        settle(self.query_one("#dialog"), SETTLE)

    def action_cancel(self):
        if self.closing:
            return
        self.closing = True
        if self.app.animation_level == "full":
            self.query_one("#dialog").styles.animate(
                "opacity", 0.7, duration=FAST, easing=EASE,
                on_complete=lambda: self.dismiss(False),
            )
        else:
            self.dismiss(False)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel":
            self.action_cancel()
        elif not self.closing:
            self.closing = True
            self.dismiss(True)


class DiskCleanerTUI(App):
    """A conservative TUI shell around the existing cleanup engine."""

    TITLE = "TidyC"
    CSS = """
    TabbedContent, ContentSwitcher, TabPane { height: 1fr; }
    #shortcuts { height: 1; dock: bottom; background: $panel; padding: 0 1; }
    #doctor-details, #details { overflow-y: auto; }
    Screen {
        layout: vertical;
    }

    #toolbar, #history-buttons { height: 3; }
    #activity { width: 3; height: 3; content-align: center middle; background: $panel; color: $accent; }
    #activity.failed { color: $error; }
    #activity.done { color: $success; }
    Screen.motion Button { transition: background 90ms out_cubic, color 90ms out_cubic; }
    Screen.motion Tab { transition: color 90ms out_cubic; }
    #large-status, #doctor-summary { height: 2; overflow-y: auto; }
    #history-status { overflow-y: auto; }
    Screen.narrow #main, Screen.narrow #doctor-main { layout: vertical; }
    Screen.narrow #actions, Screen.narrow #doctor-findings { width: 100%; height: 3fr; }
    Screen.narrow #details, Screen.narrow #doctor-details { width: 100%; height: 2fr; padding: 0 1; }
    Screen.narrow Tab { padding: 0 1; }
    Screen.narrow #buttons, Screen.narrow #history-buttons, Screen.narrow #doctor-buttons,
    Screen.narrow #large-buttons { layout: grid; grid-size: 4 2; height: 4; grid-rows: 1 1; grid-gutter: 1 0; }
    Screen.narrow #doctor-buttons { grid-size: 3 1; height: 2; }
    Screen.narrow #large-buttons { grid-size: 2 1; height: 2; }
    Screen.narrow #history-buttons { grid-size: 5 1; height: 2; }
    Screen.narrow #buttons Button, Screen.narrow #history-buttons Button,
    Screen.narrow #large-buttons Button, Screen.narrow #doctor-buttons Button {
        width: 1fr; min-width: 0; height: 1; border: none; padding: 0;
    }
    Screen.narrow #summary { height: 2; border: none; padding: 0 1; overflow-y: auto; }
    Screen.narrow #history-status { height: 3; }
    Screen.narrow #history-caption, Screen.narrow #history-note { height: 1; overflow-y: auto; }
    Screen.narrow #toolbar, Screen.narrow #activity, Screen.narrow #titlebar { height: 1; }
    Screen.narrow #language { height: 1; border: none; }
    Screen.narrow #shortcuts { height: 1; }
    #history-data, #history-growth { min-height: 3; }
    #history-tab, #cleanup-tab, #doctor-tab, #large-tab { overflow-y: auto; }
    #main, #doctor-main { min-height: 6; }
    Screen.short #toolbar, Screen.short #activity, Screen.short #titlebar { height: 1; }
    Screen.short #language { height: 1; border: none; }
    Screen.short #history-caption, Screen.short #history-note { height: 1; overflow-y: auto; }
    Screen.short #history-status { height: 2; }
    Screen.short #buttons, Screen.short #history-buttons, Screen.short #doctor-buttons,
    Screen.short #large-buttons { height: 2; }
    Screen.short Button { height: 1; border: none; }
    Screen.narrow.short #buttons { height: 2; grid-gutter: 0; }
    Screen.narrow.short #history-buttons, Screen.narrow.short #doctor-buttons,
    Screen.narrow.short #large-buttons { height: 1; }
    #toolbar Button, #history-buttons Button, #buttons Button { width: auto; min-width: 8; }
    #history-status { height: 3; padding: 0 1; }
    #history-data { height: 2fr; }
    #history-growth { height: 3fr; }
    #history-caption, #history-note { color: $text-muted; height: auto; }
    #titlebar {
        text-wrap: nowrap;
        text-overflow: ellipsis;
        width: 1fr;
        height: 3;
        padding: 0 1;
        content-align: left middle;
        background: $panel;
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

    #large-buttons, #doctor-buttons {
        height: 3;
        align: center middle;
    }
    """

    BINDINGS = [
        Binding("l", "language", "中文 / English"),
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
        self._motion_level = self.animation_level
        if reduced_motion(self.config):
            self.animation_level = "none"
        self._operations = {}
        self._doctor_busy = False
        self._history_seq = 0
        self._history_report = None
        self._history_read_error = ""
        self._compact = False
        self.lang = self.config.get("language") or language.preferred()
        self.days = 7
        self.auto_save = (self.config.get("history") or {}).get("auto_save", True)
        self._capturing = False
        self._history_error = ""
        self._large_report = None
        self._large_error = ""
        self._large_running = False
        self.min_size = min_size
        self.restore_point = restore_point
        self.state = TuiState()
        self._tidyc_shutting_down = False
        self._cancel_event = Event()
        self._large_cancel = Event()
        self._busy = False

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True, icon="☰")
        with Horizontal(id="toolbar"):
            yield Activity(id="activity")
            yield Static(id="titlebar", markup=False)
            yield Control("中文 / English", id="language")
        with TabbedContent(initial="cleanup-tab"):
            with TabPane("Cleanup", id="cleanup-tab"):
                yield Static("Press r to scan.", id="summary")
                with Horizontal(id="main"):
                    yield ActionTable(self.state, id="actions")
                    yield Static("No action selected.", id="details")
                with Horizontal(id="buttons"):
                    yield Control("Rescan", id="btn_rescan", variant="primary")
                    yield Control("Select row", id="btn_select")
                    yield Control("Select safe", id="btn_safe")
                    yield Control("Deselect row", id="btn_deselect")
                    yield Control("Deselect all", id="btn_clear")
                    yield Control("Dry-run selected", id="btn_dry")
                    yield Control("Execute selected", id="btn_exec", variant="error")
            with TabPane("大文件 / Large files", id="large-tab"):
                yield Static("只读检查 C 盘 ≥ 500 MiB 的文件，最多展示 200 项，不会加入清理计划。",
                             id="large-status", markup=False)
                yield DataTable(id="large-results")
                with Horizontal(id="large-buttons"):
                    yield Control("扫描大文件", id="large-start", variant="primary")
                    yield Control("取消扫描", id="large-cancel", disabled=True)
            with TabPane("Disk history", id="history-tab"):
                with Horizontal(id="history-buttons"):
                    for name in ("week", "month", "quarter", "save", "reload"):
                        yield Control(id="history-" + name)
                yield Static(id="history-status", markup=False)
                yield DataTable(id="history-data")
                yield Static(id="history-caption")
                yield DataTable(id="history-growth")
                yield Static(id="history-note")
            with TabPane("Doctor", id="doctor-tab"):
                yield Static(self.t("按 F5 或点击运行体检，检查当前工作站。", "Press F5 or Run doctor to assess this workstation."), id="doctor-summary")
                with Horizontal(id="doctor-main"):
                    yield DataTable(id="doctor-findings")
                    yield Static(self.t("尚无体检报告。", "No doctor report yet."), id="doctor-details")
                with Horizontal(id="doctor-buttons"):
                    yield Control("Run doctor", id="btn_doctor", variant="primary")
                    yield Control("Save JSON", id="btn_doctor_save", disabled=True)
                    yield Control("Open Cleanup", id="btn_open_cleanup")
        yield Static(id="shortcuts")

    def t(self, zh, en):
        return zh if self.lang == "zh" else en

    def label(self, code):
        return LABELS.get(code, code) if self.lang == "zh" else code.replace("_", " ")

    def on_mount(self):
        self.screen_stack[0].set_class(self.animation_level == "full", "motion")
        self._localize()
        self._load_history()
        self.action_rescan()

    def on_app_focus(self):
        if not self.is_running or not self.query("#activity"):
            return
        self.animation_level = "none" if reduced_motion(self.config) else self._motion_level
        self.screen_stack[0].set_class(self.animation_level == "full", "motion")
        self._toolbar()

    def on_resize(self, event):
        if not self.query("#activity"):
            return
        changed = self._compact != (event.size.width < 78)
        self._compact = event.size.width < 78
        self.screen_stack[0].set_class(self._compact, "narrow")
        self.screen_stack[0].set_class(event.size.height < 23, "short")
        if changed:
            self._labels()
        self._toolbar()

    def _toolbar(self):
        active = self.query_one(TabbedContent).active
        state = self._operations.get(active)
        if not state or not state[0]:
            state = next((s for s in self._operations.values() if s[0]), state)
        indicator = self.query_one("#activity", Activity)
        busy, symbol, zh, en = state or (False, "·", "R 扫描   空格 选择   X 预演   Ctrl+X 执行",
                                        "R Scan   Space Select   X Preview   Ctrl+X Execute")
        indicator.set_class(symbol == "!", "failed")
        indicator.set_class(symbol == "✓", "done")
        indicator.show_state(busy, symbol)
        if not state and self._compact:
            zh, en = "R 扫描 · X 预演", "R Scan · X Preview"
        paint(self.query_one("#titlebar", Static), self.t(zh, en))

    def _phase(self, pane, symbol, zh, en):
        self._operations[pane] = (symbol == "…", symbol, zh, en)
        self._toolbar()
        settle(self.query_one("#titlebar"), SETTLE)

    def on_tabbed_content_tab_activated(self, event):
        self._toolbar()
        target = {"cleanup-tab": "#summary", "large-tab": "#large-status",
                  "history-tab": "#history-status", "doctor-tab": "#doctor-summary"}
        settle(self.query_one(target[event.pane.id]), SETTLE)


    def action_language(self):
        if isinstance(self.screen, ConfirmExecuteScreen):
            return
        self.lang = self.t("en", "zh")
        self._localize()
        settle(self.query_one("#language"))
        try:
            language.remember(self.lang)
        except OSError as exc:
            self.notify(self.t("无法记住语言设置：", "Cannot save language: ") + str(exc), severity="warning")

    def _localize(self):
        self.query_one("#language", Button).label = self.t("English · L", "中文 · L")
        self._toolbar()
        self._labels()
        cursors = {}
        for name, labels in COLUMNS.items():
            table = self.query_one("#" + name, DataTable)
            cursors[name] = table.cursor_row
            table.clear(columns=True)
            table.cursor_type = "row"
            table.add_columns(*self.t(*labels).split())
        self._refresh_table()
        self._refresh_summary()
        self._refresh_doctor()
        for pane, target in (("doctor-tab", "#doctor-summary"), ("cleanup-tab", "#summary")):
            phase = self._operations.get(pane)
            if phase and phase[0]:
                self.query_one(target, Static).update(self.t(*phase[2:]) + "…")
        self._render_large()
        self._render_history()
        for name, row in cursors.items():
            self.query_one("#" + name, DataTable).move_cursor(row=row, animate=False)
        self._refresh_details()
        self._refresh_doctor_details()

    def _labels(self):
        shortcuts = [
            ("s", "select_current", "选中", "Select"), ("a", "select_safe", "安全项", "Safe"),
            ("d", "deselect_current", "取消", "Deselect"), ("n", "clear_selection", "清空", "Clear"),
            ("F5", "run_doctor", "体检", "Doctor"), ("L", "language", "语言", "Language"),
            ("Q", "quit", "退出", "Quit"),
        ]
        self.query_one("#shortcuts", Static).update("  ".join(
            f"[@click=app.{action}][b]{key}[/b] {self.t(zh, en)}[/]" for key, action, zh, en in shortcuts
        ))
        tabs = self.query_one(TabbedContent)
        for name, pair in TABS.items():
            tabs.get_tab(name).label = self.t(*pair)
        for name, pair in BUTTONS.items():
            self.query_one("#" + name, Button).label = self.t(*pair)
        if self._compact:
            for name, label in zip(TABS, self.t(("清理", "大文件", "趋势", "体检"),
                                                ("Clean", "Files", "Trend", "Doctor"))):
                tabs.get_tab(name).label = label
            for name, pair in COMPACT.items():
                self.query_one("#" + name, Button).label = self.t(*pair)
            self.query_one("#shortcuts", Static).update(self.t("空格 选择 · L 语言 · Q 退出",
                                                               "Space Select · L Lang · Q Quit"))

    def _load_history(self):
        # Ignore stale reads if the user switches the period again mid-load.
        self._history_seq += 1
        token, days = self._history_seq, self.days
        self._phase("history-tab", "…", "读取空间趋势", "Reading disk history")
        self._period_buttons()

        def load():
            try:
                report, error = history.growth(days), ""
            except OSError as exc:
                report, error = None, str(exc)
            if not self._tidyc_shutting_down:
                self.call_from_thread(self._history_ready, token, report, error)

        return self.run_worker(load, thread=True, group="history-read", exclusive=True)

    def _history_ready(self, token, report, error):
        if token != self._history_seq or self._tidyc_shutting_down:
            return
        self._history_report, self._history_read_error = report, error
        self._render_history()
        if not self._capturing:
            if error or self._history_error:
                self._phase("history-tab", "!", "快照或历史读取失败", "Snapshot or history failed")
            else:
                self._phase("history-tab", "✓", f"最近 {self.days} 天", f"Last {self.days} days")
            settle(self.query_one("#history-status"), SETTLE)

    def _period_buttons(self):
        for days, name in ((7, "week"), (30, "month"), (90, "quarter")):
            self.query_one("#history-" + name, Button).variant = "primary" if self.days == days else "default"
    def _render_history(self):
        self._period_buttons()
        timeline = self.query_one("#history-data", DataTable)
        changes = self.query_one("#history-growth", DataTable)
        timeline.clear()
        changes.clear()
        status = self.query_one("#history-status", Static)
        self.query_one("#history-caption", Static).update(self.t(
            "目录大小变化（估算）· 仅比较首尾都有记录的目录，结果不可相加",
            "Directory estimates · Only paths present at both endpoints. Do not sum overlapping paths."))
        self.query_one("#history-save", Button).disabled = self._capturing
        self.query_one("#history-note", Static).update("")
        report = self._history_report
        if self._history_read_error:
            status.update(self.t("无法读取历史，请检查权限。", "Cannot read history. Check permissions. ") + self._history_read_error)
            return
        if report is None:
            status.update(self.t("正在读取历史…", "Loading history…"))
            return
        points = report["trend"]
        text = history.summary(report, self.lang)
        if len(points) > 1:
            text += "\n" + self.t("已用空间（按采集顺序） ", "Used space by scan ") + history.sparkline(points)
        if report["invalid"]:
            text += self.t(" · 无效快照 ", " · Invalid snapshots skipped: ") + str(report["invalid"])
        if self._history_error:
            text += "\n" + self.t("快照保存失败：", "Snapshot failed: ") + self._history_error
        status.update(text)
        for i in reversed(range(len(points))):
            point = points[i]
            delta = point["used_gib"] - points[i-1]["used_gib"] if i else None
            timeline.add_row(point["timestamp"][:19].replace("T", " "), f"{point['used_gib']:.2f}",
                             f"{point['free_gib']:.2f}", "—" if delta is None else f"{delta:+.2f}")
        for item in report["changes"]:
            delta = item["delta_mib"]
            changes.add_row(Text(f"{delta:+,.1f}", style="yellow" if delta > 0 else "green"),
                            f"{item['before_mib']:,.1f}", f"{item['after_mib']:,.1f}", Text(item["path"]))
        note = self.t("仅保存在本机", "Local snapshots only")
        if len(points) >= 2:
            note += self.t(" · 单次出现，未比较 ", " · Unmatched paths excluded: ") + str(report["unmatched"])
            if not report["changes"]:
                note += self.t(" · 可比目录无变化", " · No changes in comparable directories")
        if not self.auto_save:
            note += self.t(" · 自动记录已关闭", " · Auto-save off")
        self.query_one("#history-note", Static).update(note)

    def _capture(self):
        if self._capturing:
            return
        self._capturing = True
        self.query_one("#history-save", Button).disabled = True
        self._phase("history-tab", "…", "采集磁盘快照", "Capturing snapshot")
        self.run_worker(self._capture_worker, thread=True)

    def _capture_worker(self):
        try:
            result = scan_system(min_size_mb=0, cancel_event=self._cancel_event)
            if self._cancel_event.is_set():
                return
            history.save(result)
            error = ""
        except (OSError, ValueError) as exc:
            error = str(exc)
        if not self._tidyc_shutting_down:
            self.call_from_thread(self._captured, error)

    def _captured(self, error):
        self._capturing = False
        self._history_error = error
        self._load_history()
        if not error:
            self.notify(self.t("快照已保存", "Snapshot saved"))

    def check_action(self, action, parameters):
        if action in {"toggle", "select_current", "select_safe", "deselect_current",
                      "clear_selection", "execute_dry_run", "execute_real"}:
            return self.query_one(TabbedContent).active == "cleanup-tab" and not self._busy
        return super().check_action(action, parameters)

    def _start_large(self):
        if self._large_running:
            return
        self._large_running = True
        self._phase("large-tab", "…", "扫描大文件", "Scanning large files")
        self._large_report = None
        self._large_error = ""
        self._large_cancel.clear()
        self.query_one("#large-results", DataTable).clear()
        self.query_one("#large-start", Button).disabled = True
        self.query_one("#large-cancel", Button).disabled = False
        self.query_one("#large-status", Static).update(self.t("正在扫描 C 盘，可随时取消…", "Scanning C: · Cancel anytime…"))
        self.run_worker(self._scan_large, thread=True)

    def _scan_large(self):
        started = monotonic()

        def progress(count, folder):
            if not self._tidyc_shutting_down:
                self.call_from_thread(self._large_status,
                                      f"{monotonic()-started:.0f}s · {count} {self.t('个文件', 'files')} · {folder}")

        try:
            report = scan_large("C:/", cancel=self._large_cancel, progress=progress)
        except OSError as exc:
            if not self._tidyc_shutting_down:
                self.call_from_thread(self._finish_large, None, str(exc))
            return
        if not self._tidyc_shutting_down:
            self.call_from_thread(self._finish_large, report, "")

    def _cancel_large(self):
        if self._large_running:
            self._large_cancel.set()
            self.query_one("#large-cancel", Button).disabled = True
            self._phase("large-tab", "…", "正在取消扫描", "Cancelling scan")

    def _large_status(self, message):
        self.query_one("#large-status", Static).update(message)

    def _finish_large(self, report, error):
        self.query_one("#large-start", Button).disabled = False
        self.query_one("#large-cancel", Button).disabled = True
        self._large_running = False
        self._large_report, self._large_error = report, error
        self._render_large()
        if error:
            self._phase("large-tab", "!", "大文件扫描失败", "Large file scan failed")
        elif report.coverage.cancelled:
            self._phase("large-tab", "·", "已取消，保留已扫描结果", "Cancelled · Partial results")
        elif report.coverage.denied or report.coverage.errors:
            self._phase("large-tab", "!", "扫描部分完成", "Scan incomplete")
        else:
            self._phase("large-tab", "✓", f"找到 {report.matches} 个大文件", f"{report.matches} large files")
        settle(self.query_one("#large-status"), SETTLE)

    def _render_large(self):
        report = self._large_report
        if self._large_running:
            self._large_status(self.t("扫描中…", "Scanning…"))
            return
        if self._large_error:
            self._large_status(self.t("扫描失败，请检查权限。", "Scan failed. Check access. ") + self._large_error)
            return
        if report is None:
            self._large_status(self.t("只读检查 C 盘 ≥ 500 MiB 的文件，最多展示 200 项，不会加入清理计划。",
                                      "Read only · Largest 200 files ≥ 500 MiB on C: · Excluded from cleanup."))
            return
        table = self.query_one("#large-results", DataTable)
        for row in report.files:
            try:
                date = datetime.fromtimestamp(row["modified"]).strftime("%Y-%m-%d")
            except (OSError, OverflowError, ValueError):
                date = "未知"
            kind, advice = row["kind"], row["advice"]
            if self.lang == "en":
                kind, advice = FILE_LABELS.get(kind, (kind, advice))
            table.add_row(f"{row['size_bytes']/1024**2:,.1f}", kind,
                          Text(Path(row["path"]).name), advice, date, Text(row["path"]))
        c = report.coverage
        if self.lang == "en":
            status = "Cancelled" if c.cancelled else ("Partial" if c.denied or c.errors else "Complete")
            self._large_status(f"{status} · {c.inspected} checked · {report.matches} found · "
                               f"{len(report.files)} shown · {c.denied} denied · {c.errors} errors · "
                               f"{c.links} links skipped · Read only")
            return
        status = "已取消" if c.cancelled else ("部分完成" if c.denied or c.errors else "完成")
        self._large_status(f"{status} · 检查 {c.inspected} 个文件，找到 {report.matches} 个 ≥ 500 MiB，"
                           f"显示 {len(report.files)} 个。权限不足 {c.denied}，读取失败 {c.errors}，"
                           f"跳过链接 {c.links}。只读，不可删除。")

    def action_quit(self) -> None:
        self._request_shutdown()
        self.exit()

    def on_unmount(self) -> None:
        self._tidyc_shutting_down = True
        self._cancel_event.set()
        self._large_cancel.set()

    def _request_shutdown(self) -> None:
        self._tidyc_shutting_down = True
        self._cancel_event.set()
        self._large_cancel.set()

    def action_rescan(self) -> None:
        if self._tidyc_shutting_down or self._busy:
            return
        self._busy = True
        self._phase("cleanup-tab", "…", "扫描磁盘", "Scanning disk")
        self.query_one("#summary", Static).update(self.t("正在扫描，请稍候…", "Scanning and analyzing... this may take a minute."))
        self.run_worker(self._scan_and_analyze, thread=True)

    def _scan_and_analyze(self) -> None:
        try:
            scan = scan_system(min_size_mb=self.min_size, cancel_event=self._cancel_event)
        except OSError as exc:
            from core.models import ScanResult
            scan = ScanResult(scan_error=f"系统扫描失败：{exc}")
        if self._tidyc_shutting_down or self._cancel_event.is_set():
            return
        if not scan.scan_error:
            self.call_from_thread(lambda: self.query_one("#summary", Static).update(self.t("正在匹配应用规则与临时文件…", "Checking rules and temporary files…")))
        try:
            actions = [] if scan.scan_error else self._make_analyzer().analyze(scan)
        except (OSError, ValueError) as exc:
            scan.scan_error = f"规则分析失败：{exc}"
            actions = []
        if self._tidyc_shutting_down or self._cancel_event.is_set():
            return
        error = ""
        if self.auto_save and not scan.scan_error:
            try:
                history.save(scan)
            except (OSError, ValueError) as exc:
                error = str(exc)
        if not self._tidyc_shutting_down:
            self.call_from_thread(self._apply_results, scan, actions, error)

    def _make_analyzer(self) -> RuleAnalyzer:
        llm_cfg = self.config.get("llm") or {}
        llm = LLMClient(llm_cfg) if llm_cfg else None
        target = (self.config.get("migration") or {}).get("target_drive", "D:")
        return RuleAnalyzer(llm_client=llm, target_drive=target)

    def _apply_results(self, scan, actions, error="") -> None:
        if self._tidyc_shutting_down:
            return
        self._busy = False
        for button_id in ("#btn_exec", "#btn_dry"):
            self.query_one(button_id, Button).disabled = bool(scan.scan_error)
        self.state.scan = scan
        if self.auto_save and not scan.scan_error:
            self._history_error = error
            self._load_history()
        if scan.scan_error:
            self._phase("cleanup-tab", "!", "扫描失败，按 R 重试", "Scan failed · R to retry")
        else:
            self._phase("cleanup-tab", "✓", f"扫描完成 · {len(actions)} 项", f"Scan complete · {len(actions)} items")
        self.state.actions = actions
        self.state.clear_selection()
        self._refresh_table()
        self._refresh_summary()
        self._refresh_details()

    def _refresh_table(self) -> None:
        table = self.query_one("#actions", DataTable)
        table.clear()
        for index, action in enumerate(self.state.actions):
            selected = "□"
            risk = self._risk_markup(action.risk)
            name, hint = action_text(action, self.lang)
            table.add_row(
                selected,
                risk,
                f"{action.size_mb:.0f} MB",
                self.label(action.action),
                self.label(action.source),
                Text(name),
                Text(hint[:60]),
                key=str(index),
            )

    def _refresh_summary(self) -> None:
        # Only selection methods add indices, after checking policy. Don't repeat
        # filesystem checks for every selected row on every keypress. Both
        # confirmation and execution independently validate the current policy.
        selected = self.state.selected
        size = round(sum(self.state.actions[i].size_mb for i in selected), 1)
        c_disk = next((d for d in self.state.scan.disks if d.drive.upper().startswith("C")), None)
        disk_text = self.t("C 盘未知", "C: unknown")
        if c_disk:
            disk_text = self.t(f"C 盘可用 {c_disk.free_gb:.2f} GiB", f"C: {c_disk.free_gb:.2f} GiB free")
        text = self.t(
            f"{disk_text} · 共 {len(self.state.actions)} 项 · 已选 {len(selected)} 项",
            f"{disk_text} · {len(self.state.actions)} actions · {len(selected)} selected")
        text += f" · {size} MiB"
        if self.state.last_plan_file:
            text += self.t(" · 计划 ", " · Plan ") + self.state.last_plan_file
        if self.state.last_audit_file:
            text += self.t(" · 审计 ", " · Audit ") + self.state.last_audit_file
        if self.state.scan.scan_error:
            text = self.t(self.state.scan.scan_error, "Scan failed. Check PowerShell, permissions and timeouts.")
        summary_line = self.query_one("#summary", Static)
        if self._compact:
            summary_line.update(Text(text))
        else:
            paint(summary_line, Text(text))

    def _selection_title(self):
        row = self.query_one("#actions", DataTable).cursor_row
        title = ""
        if self.state.is_selectable(row):
            title = self.t("已选", "Selected") if row in self.state.selected else self.t("未选", "Not selected")
        self.query_one("#details", Static).border_title = title

    def _refresh_details(self) -> None:
        details = self.query_one("#details", Static)
        self._selection_title()
        action = self._current_action()
        if not action:
            details.update(self.t("扫描失败，修复后请重新扫描。", "Resolve the scan error and retry.")
                           if self.state.scan.scan_error else self.t("暂无清理建议。", "No cleanup suggestions."))
            return
        name, hint = action_text(action, self.lang)
        warning = ""
        if not self.state.is_selectable(self.query_one("#actions", DataTable).cursor_row):
            warning = self.t("仅供查看，受清理策略保护\n", "Review only · Protected by policy\n")
        details.update(Text(
            f"{name}\n\n{warning}{action.size_mb:.1f} MiB\n"
            f"{self.t('风险', 'Risk')}: {self.label(action.risk)}\n"
            f"{self.t('操作', 'Action')}: {self.label(action.action)}\n"
            f"{self.t('来源', 'Source')}: {self.label(action.source)} · {action.rule_id or '-'}\n\n"
            f"{action.path}\n\n{hint}"
        ))

    def doc(self, text):
        return doctor_text(text, self.lang)

    def _doctor_score(self, report):
        self.query_one("#doctor-summary", Static).update(
            f"{self.t('评分', 'Score')}: [bold]{report.score}/100[/] | {self.doc(report.verdict)} | "
            f"{self.t('保存位置', 'Saved')}: {self.state.last_doctor_file or '-'}"
        )

    def _refresh_doctor(self) -> None:
        report = self.state.doctor_report
        table = self.query_one("#doctor-findings", DataTable)
        table.clear()
        if not report:
            phase = self._operations.get("doctor-tab")
            prompt = self.t("按 F5 运行体检，完成后可保存。", "Press F5 to run doctor before saving.")
            if phase and phase[1] == "!":
                prompt = self.t("体检失败，请检查 PowerShell 和系统权限，按 F5 重试。",
                                "Doctor failed. Check PowerShell and permissions. F5 to retry.")
            self.query_one("#doctor-summary", Static).update(prompt)
            self.query_one("#doctor-details", Static).update(self.t("尚无体检报告。", "No doctor report yet."))
            return

        self._doctor_score(report)
        for index, finding in enumerate(report.findings):
            table.add_row(
                self._severity_markup(finding.severity),
                self.label(finding.category),
                self.doc(finding.title),
                Text(self.doc(finding.evidence)[:80]),
                key=str(index),
            )
        self._refresh_doctor_details()

    def _refresh_doctor_details(self) -> None:
        details = self.query_one("#doctor-details", Static)
        report = self.state.doctor_report
        if not report:
            details.update(self.t("尚无体检报告。", "No doctor report yet."))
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
            f"[bold]{self.t('关键依据', 'Key evidence')}[/]\n"
            f"{self.t('设备', 'Machine')}: {machine.get('manufacturer', '')} {machine.get('model', '')}\n"
            f"{self.t('主板', 'Board')}: {machine.get('baseboard', '-')}\n"
            f"CPU: {cpu.get('name', '-')} ({cpu.get('cores', 0)}C/{cpu.get('logical_processors', 0)}T)\n"
            f"{self.t('内存', 'Memory')}: {memory.get('total_gb', 0)} GB, {self.t('可用', 'free')} {memory.get('free_gb', 0)} GB, "
            f"{self.t('插槽', 'slots')} {memory.get('slots_used', 0)}/{memory.get('slots_total', 0)}\n"
            f"C: {c_drive.get('free_gb', 0)} GB {self.t('可用，已用', 'free, used')} {c_drive.get('used_pct', 0)}%\n"
            f"NVMe: {self.t('已检测到', 'yes') if facts.get('has_nvme') else self.t('未检测到', 'not detected')}\n"
        )
        if finding:
            current = (
                f"\n[bold]{self.t('当前项目', 'Selected finding')}[/]\n"
                f"{self.label(finding.severity)} | {self.label(finding.category)}\n"
                f"{self.doc(finding.title)}\n\n"
                f"{self.t('依据', 'Evidence')}:\n{self.doc(finding.evidence)}\n\n"
                f"{self.t('建议', 'Recommendation')}:\n{self.doc(finding.recommendation)}\n"
            )
        else:
            current = self.t("\n未选择体检项。\n", "\nNo finding selected.\n")

        next_steps = self._numbered_section(self.t("优先处理", "Next steps"), report.priority_plan)
        budget = self._numbered_section(self.t("预算建议", "Budget ladder"), report.budget_plan)
        checks = self._numbered_section(self.t("购买前核实", "Verify before buying"), report.verification_needed)
        avoid = self._numbered_section(self.t("暂不建议", "Avoid for now"), report.not_recommended)
        software = self._numbered_section(self.t("软件优化", "Software plan"), report.software_plan)
        hardware = self._numbered_section(self.t("硬件升级", "Hardware plan"), report.upgrade_plan)
        details.update(header + current + next_steps + budget + checks + avoid + software + hardware)

    def _numbered_section(self, title: str, items: list[str]) -> str:
        if not items:
            return ""
        body = "\n".join(f"{i}. {self.doc(item)}" for i, item in enumerate(items, 1))
        return f"\n[bold]{title}[/]\n{body}\n"

    def _current_action(self):
        table = self.query_one("#actions", DataTable)
        if table.cursor_row < 0 or table.cursor_row >= len(self.state.actions):
            return None
        return self.state.actions[table.cursor_row]

    def _risk_markup(self, risk: str) -> str:
        colors = {"safe": "green", "low": "cyan", "medium": "yellow", "high": "red"}
        return f"[{colors.get(risk, 'white')}]{self.label(risk)}[/]"

    def _severity_markup(self, severity: str) -> str:
        colors = {
            "critical": "red",
            "high": "red",
            "medium": "yellow",
            "low": "cyan",
            "info": "green",
        }
        return f"[{colors.get(severity, 'white')}]{self.label(severity)}[/]"

    def _change_selection(self, operation):
        if self._busy or self.query_one(TabbedContent).active != "cleanup-tab":
            return
        table = self.query_one("#actions", DataTable)
        if operation in ("safe", "clear"):
            before = self.state.selected.copy()
            if operation == "safe":
                self.state.auto_select_safe()
            else:
                self.state.clear_selection()
            changed = before ^ self.state.selected
        else:
            row = table.cursor_row
            if not self.state.is_selectable(row):
                self.notify(self.t("当前项目受清理策略保护，仅供查看。", "Review only · Protected by policy"),
                            severity="warning")
                return
            if not operation(row):
                return
            changed = (row,)
        if not changed:
            return
        table.refresh_marks(changed)
        self._refresh_summary()
        settle(self.query_one("#summary"))
        if table.cursor_row in changed:
            self._selection_title()

    def action_toggle(self) -> None:
        self._change_selection(self.state.toggle)

    def action_select_current(self) -> None:
        self._change_selection(self.state.select)

    def action_select_safe(self) -> None:
        self._change_selection("safe")

    def action_deselect_current(self) -> None:
        self._change_selection(self.state.deselect)

    def action_clear_selection(self) -> None:
        self._change_selection("clear")

    def action_execute_dry_run(self) -> None:
        self._execute_selected(dry_run=True)

    def action_execute_real(self) -> None:
        if isinstance(self.screen, ConfirmExecuteScreen):
            return
        if self._busy or self.query_one(TabbedContent).active != "cleanup-tab":
            return
        selected = self.state.selected_actions()
        if not selected:
            self.notify(self.t("尚未选择可执行的清理项。", "No executable actions selected."), severity="warning")
            return
        self.push_screen(
            ConfirmExecuteScreen(len(selected), sum(a.size_mb for a in selected)),
            lambda confirmed: self._execute_selected(dry_run=False) if confirmed else None,
        )

    def action_run_doctor(self) -> None:
        if self._tidyc_shutting_down or self._doctor_busy:
            return
        self._doctor_busy = True
        self.query_one("#btn_doctor", Button).disabled = True
        self.query_one("#btn_doctor_save", Button).disabled = True
        self._phase("doctor-tab", "…", "采集硬件和性能信息", "Checking workstation")
        self.query_one("#doctor-summary", Static).update(
            self.t("正在采集硬件和性能信息…", "Collecting workstation hardware and performance signals...")
        )
        self.run_worker(self._doctor_worker, thread=True)

    def _doctor_worker(self) -> None:
        try:
            raw = scan_doctor_raw(cancel_event=self._cancel_event)
            report = analyze_doctor(raw) if raw else None
        except (OSError, ValueError):
            report = None
        if self._tidyc_shutting_down or self._cancel_event.is_set():
            return
        self.call_from_thread(self._apply_doctor_report, report)

    def _apply_doctor_report(self, report) -> None:
        if self._tidyc_shutting_down:
            return
        self._doctor_busy = False
        self.query_one("#btn_doctor", Button).disabled = False
        self.query_one("#btn_doctor_save", Button).disabled = report is None
        self.state.last_doctor_file = ""
        self.state.doctor_report = report
        if report is None:
            self._phase("doctor-tab", "!", "体检失败", "Doctor failed")
        self._refresh_doctor()
        if report is None:
            self.notify(self.t("体检失败，按 F5 重试。", "Doctor failed. F5 to retry."), severity="error", timeout=8)
        else:
            self._phase("doctor-tab", "✓", f"体检完成 · {report.score}/100", f"Doctor · {report.score}/100")
            settle(self.query_one("#doctor-summary"), SETTLE)

    def action_save_doctor(self) -> None:
        if self._doctor_busy or not self.state.doctor_report:
            self.notify(self.t("请先运行体检。", "Run doctor first."), severity="warning")
            return
        try:
            path = artifact_path("plans", "doctor-report", "json")
            Path(path).write_text(report_to_json(self.state.doctor_report), encoding="utf-8")
        except OSError as exc:
            self._phase("doctor-tab", "!", "保存失败", "Save failed")
            self.notify(str(exc), severity="error")
            return
        self._phase("doctor-tab", "✓", "体检报告已保存", "Report saved")
        self.state.last_doctor_file = path
        self._doctor_score(self.state.doctor_report)
        settle(self.query_one("#doctor-summary"))
        self.notify(self.t("体检报告已保存：", "Doctor report saved: ") + str(path), timeout=8)

    def action_open_cleanup(self) -> None:
        try:
            self.query_one(TabbedContent).active = "cleanup-tab"
        except Exception:
            pass

    def _execute_selected(self, dry_run: bool) -> None:
        if self._tidyc_shutting_down:
            return
        if self._busy or self.query_one(TabbedContent).active != "cleanup-tab":
            return
        if self.state.scan.scan_error:
            self.notify(self.state.scan.scan_error, severity="error")
            return
        selected_indices = [
            index for index in sorted(self.state.selected)
            if self.state.is_selectable(index)
        ]
        selected = [self.state.actions[index] for index in selected_indices]
        if not selected:
            self.notify(self.t("尚未选择可执行的清理项。", "No executable actions selected."), severity="warning")
            return
        self._busy = True
        self._phase("cleanup-tab", "…", "正在预演" if dry_run else "正在执行清理",
                    "Previewing" if dry_run else "Cleaning")
        self.query_one("#summary", Static).update(self.t("正在处理所选项目…", "Executing selected actions..."))
        self.run_worker(lambda: self._execute_worker(selected, selected_indices, dry_run), thread=True)

    def _execute_worker(self, selected, selected_indices: list[int], dry_run: bool) -> None:
        if self._tidyc_shutting_down:
            return
        plan = build_plan(self.state.scan, selected)
        try:
            plan_file = artifact_path("plans", "tui-plan", "json")
            audit_file = artifact_path("audits", "tui-audit", "jsonl")
            write_plan(plan, plan_file)
            audit = AuditLog(audit_file, "tui-clean")
            audit.event("plan_written", plan_file=plan_file, selected_count=len(selected), dry_run=dry_run)
        except OSError as exc:
            self.call_from_thread(self._preflight_failed, str(exc))
            return
        if not dry_run and self.restore_point:
            create_restore_point("TidyC TUI execution")
        before = None if dry_run else get_c_drive_free_mb()
        stats = Cleaner(dry_run=dry_run, audit=audit).execute(selected)
        if not dry_run:
            after = get_c_drive_free_mb()
            if before is not None and after is not None:
                stats["free_delta_mb"] = after - before
        finish_cleanup(audit, stats, plan_file)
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

    def _preflight_failed(self, message):
        self._busy = False
        self._phase("cleanup-tab", "!", "准备失败，未执行", "Preflight failed")
        self._refresh_summary()
        self.notify(self.t("无法保存计划或审计，未执行清理。", "Cannot save plan or audit. Cleanup cancelled. ") + message,
                    severity="error")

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
        self._busy = False
        if stats.get("audit_error") or stats["failed"]:
            self._phase("cleanup-tab", "!", "执行异常，请核对结果", "Check execution results")
        else:
            self._phase("cleanup-tab", "✓", "预演完成" if dry_run else "清理完成",
                        "Preview complete" if dry_run else "Cleanup complete")
        self.state.last_plan_file = plan_file
        self.state.last_audit_file = None if stats.get("audit_error") else audit_file
        removed_count = 0
        if not dry_run:
            completed_paths = set(stats.get("completed_paths", []))
            remove_indices = [
                index for index in selected_indices
                if index < len(self.state.actions)
                and self.state.actions[index].path in completed_paths
            ]
            table = self.query_one("#actions", DataTable)
            row = table.cursor_row
            removed_count = self.state.remove_indices(remove_indices)
            if removed_count:
                self._refresh_table()
                if table.row_count:
                    row -= sum(index < row for index in remove_indices)
                    table.move_cursor(row=min(row, table.row_count - 1), animate=False)
        self._refresh_summary()
        self._refresh_details()
        if stats.get("audit_error"):
            self.notify(
                self.t(f"审计中断，成功 {stats['success']}，失败 {stats['failed']}，"
                       f"未开始 {stats.get('not_started', 0)}。请核对结果，勿重复执行。",
                       f"Audit interrupted. Succeeded {stats['success']}, failed {stats['failed']}, "
                       f"not started {stats.get('not_started', 0)}. Check results before retrying. ")
                + stats["audit_error"],
                severity="error", timeout=30,
            )
            return
        if stats.get("changed_files"):
            self.notify(self.t(f"已保留 {stats['changed_files']} 个变化或无法核实的文件。",
                               f"Kept {stats['changed_files']} changed or unverifiable files."))
        remove_text = self.t(f" · 列表移除 {removed_count}", f" removed={removed_count}") if removed_count else ""
        if not dry_run:
            delta = stats.get("free_delta_mb")
            remove_text += self.t(" · C 盘净变化 ", " · Free space Δ ")
            remove_text += f"{delta:+.1f} MiB" if delta is not None else self.t("未知", "unknown")
        self.notify(
            self.t(f"完成 · 成功 {stats['success']} · 失败 {stats['failed']} · 跳过 {stats['skipped']}",
                   f"Done: success={stats['success']} failed={stats['failed']} skipped={stats['skipped']}") + remove_text,
            timeout=8,
        )

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.data_table.id == "doctor-findings":
            self._refresh_doctor_details()
        elif event.data_table.id == "actions":
            self.action_toggle()

    def on_data_table_row_highlighted(self, _event: DataTable.RowHighlighted) -> None:
        if _event.data_table.id == "doctor-findings":
            self._refresh_doctor_details()
            settle(self.query_one("#doctor-details"))
        elif _event.data_table.id == "actions":
            self._refresh_details()
            settle(self.query_one("#details"))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        periods = {"history-week": 7, "history-month": 30, "history-quarter": 90}
        if event.button.id in periods:
            self.days = periods[event.button.id]
            self._load_history()
            return
        mapping = {
            "language": self.action_language,
            "history-save": self._capture,
            "history-reload": self._load_history,
            "large-start": self._start_large,
            "large-cancel": self._cancel_large,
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
