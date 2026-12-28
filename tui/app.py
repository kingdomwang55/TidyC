"""Textual TUI for TidyC."""
from __future__ import annotations

from threading import Event
from time import monotonic
from datetime import datetime
import ntpath
from rich.cells import cell_len
from rich.text import Text
from core.files import scan_large
from pathlib import Path
from typing import Optional

# This must run before importing Textual: its console capability constants are
# read once, before WindowsDriver enables virtual-terminal output.
from tui.terminal import (
    DONE_ICON, MENU_ICON, UNCHECKED_ICON, WINDOWS, configure_terminal_environment,
    hide_windows_console_cursor, preserve_windows_console_cursor,
)
configure_terminal_environment()

from textual.app import App, ComposeResult
from textual.binding import Binding
from tui.dialogs import ConfirmExecuteScreen, ReceiptScreen
from tui.motion import (
    ActionTable, Activity, Control, SelectionControl, SETTLE, ShortcutLine, paint, reduced_motion, settle,
)
from textual.containers import Horizontal
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Header, Static, TabbedContent, TabPane, Tabs

from core.analyzer import RuleAnalyzer
from core.artifacts import artifact_path
from core.audit import AuditLog, finish_cleanup
from core.cleaner import Cleaner
from core.doctor import analyze_doctor, report_to_json, scan_doctor_raw
from core.plan import build_plan, write_plan
from core.policy import effective_risk, is_auto_safe_action
from core.scanner import scan_system
from core.reporter import get_c_drive_free_mb
from core.safety import create_restore_point, suspend_console_logging
from llm.client import LLMClient
from tui.presentation import ActionName, Details, FitTable, LevelLabel, SnapshotTime, space
from tui.state import TuiState
from tui.styles import APP_CSS, apply_theme
from core import history, language
from tui.i18n import BUTTONS, COMPACT, COLUMNS, FILE_LABELS, LABELS, TABS, action_text, doctor_text


class StatusHeader(Header):
    def compose(self) -> ComposeResult:
        yield from super().compose()
        yield Activity(id="activity")
        yield Static(id="titlebar", markup=False)
        yield Control("中文 / English", id="language")


class DiskCleanerTUI(App):
    """A conservative TUI shell around the existing cleanup engine."""

    TITLE = "TidyC"
    AUTO_FOCUS = "#actions"
    CSS = APP_CSS

    BINDINGS = [
        Binding("1", "page(1)", "Cleanup"),
        Binding("2", "page(2)", "Large files"),
        Binding("3", "page(3)", "Disk history"),
        Binding("4", "page(4)", "Doctor"),
        Binding("escape", "cancel_large", "Cancel file scan"),
        Binding("l", "language", "中文 / English"),
        Binding("r", "rescan", "Rescan"),
        Binding("f2", "receipt", "Last result"),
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
        apply_theme(self)
        self.config = config or {}
        self._motion_level = self.animation_level
        if reduced_motion(self.config):
            self.animation_level = "none"
        self._operations = {}
        self._doctor_busy = False
        self._history_seq = 0
        self._history_report = None
        self._history_read_error = ""
        self._columns = 0
        self._compact = False
        self._tiny = False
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
        self._scanning = False
        self._has_safe = False
        self._available_count = 0
        self._available_mb = 0.0
        self._selected_mb = 0.0
        self._receipt = None
        self._save_blocked = False
        self._result_current = False
        self._measured_free = None
        self._windows_resize_timer = None

    def compose(self) -> ComposeResult:
        yield StatusHeader(show_clock=True, icon=MENU_ICON, id="toolbar")
        with TabbedContent(initial="cleanup-tab"):
            with TabPane("Cleanup", id="cleanup-tab"):
                with Horizontal(id="metrics"):
                    yield Static(id="capacity")
                    yield Static(id="summary", markup=False)
                with Horizontal(id="main"):
                    yield ActionTable(self.state, id="actions")
                    yield Details(id="details")
                with Horizontal(id="guide"):
                    yield Static(id="tip", markup=False)
                    yield Control(id="receipt", disabled=True)
                with Horizontal(id="buttons"):
                    yield Control("Rescan", id="btn_rescan")
                    yield Control("Select row", id="btn_select")
                    yield Control("Select safe", id="btn_safe")
                    yield SelectionControl("Deselect all", id="btn_clear")
                    yield SelectionControl("Dry-run selected", id="btn_dry", variant="primary")
                    yield SelectionControl("Execute selected", id="btn_exec", variant="error")
            with TabPane("大文件 / Large files", id="large-tab"):
                yield Static("只读检查 C 盘 ≥ 500 MiB 的文件，最多展示 200 项，不会加入清理计划。",
                             id="large-status", markup=False)
                with Horizontal(id="large-main"):
                    yield FitTable((0, 9), id="large-results")
                    yield Details(id="large-details")
                with Horizontal(id="large-buttons"):
                    yield Control("扫描大文件", id="large-start", variant="primary")
                    yield Control("取消扫描", id="large-cancel", disabled=True)
            with TabPane("Disk history", id="history-tab"):
                with Horizontal(id="history-buttons"):
                    for name in ("week", "month", "quarter", "save", "reload"):
                        yield Control(id="history-" + name)
                yield Static(id="history-status", markup=False)
                yield FitTable((0, 9, 9, 11), id="history-data")
                yield Static(id="history-caption")
                yield FitTable((0, 11), id="history-growth")
                yield Details(id="history-note")
            with TabPane("Doctor", id="doctor-tab"):
                yield Static(self.t("按 F5 或点击运行体检，检查当前工作站。", "Press F5 or Run doctor to assess this workstation."), id="doctor-summary")
                with Horizontal(id="doctor-main"):
                    yield FitTable((0, 8), id="doctor-findings")
                    yield Details(id="doctor-details")
                with Horizontal(id="doctor-buttons"):
                    yield Control("Run doctor", id="btn_doctor", variant="primary")
                    yield Control("Save JSON", id="btn_doctor_save", disabled=True)
                    yield Control("Open Cleanup", id="btn_open_cleanup")
        yield ShortcutLine(id="shortcuts")

    def t(self, zh, en):
        return zh if self.lang == "zh" else en

    def label(self, code):
        return LABELS.get(code, code) if self.lang == "zh" else code.replace("_", " ")

    def on_mount(self):
        self._columns = self.size.width
        self.screen_stack[0].set_class(self.animation_level == "full", "motion")
        self.watch(self.query_one(TabbedContent), "active", self._leave_hidden_pane, init=False)
        self._localize()
        self._load_history()
        self.action_rescan()

    def _leave_hidden_pane(self, active):
        # A hidden focused row can otherwise move focus to its sibling details
        # and reactivate the tab the user just left.
        root = self.screen_stack[0]
        if root.focused and any(isinstance(parent, TabPane) and parent.id != active
                                for parent in root.focused.ancestors):
            root.set_focus(root.query_one(Tabs))

    def post_display_hook(self):
        super().post_display_hook()
        # This TUI has no text-entry cursor. Reassert DECRST after each frame
        # because other console clients can change cursor visibility in-place.
        if WINDOWS and not self.is_headless and self._driver is not None and not self._closed:
            if not hide_windows_console_cursor():
                self._driver.write("\x1b[?25l")

    def on_app_focus(self):
        if not self.is_running or not self.query("#activity"):
            return
        self.animation_level = "none" if reduced_motion(self.config) else self._motion_level
        self.screen_stack[0].set_class(self.animation_level == "full", "motion")
        self._toolbar()

    def on_resize(self, event):
        if not self.query("#activity"):
            return
        # App.size can still refer to the previous terminal while this event runs.
        self._columns = event.size.width
        changed = self._compact != (event.size.width < 78) or self._tiny != (event.size.width < 50)
        self._compact = event.size.width < 78
        self._tiny = event.size.width < 50
        self.screen_stack[0].set_class(self._compact, "narrow")
        self.screen_stack[0].set_class(self._tiny, "tiny")
        self.screen_stack[0].set_class(event.size.height < 29 and not self._compact, "low")
        self.screen_stack[0].set_class(event.size.height < 23, "short")
        if changed:
            self._labels()
            self._render_history(reflow=True)
        else:
            self._shortcuts()
            if self._history_report:
                self._history_heading(self._history_report)
        self._refresh_capacity()
        if not self._busy:
            self._refresh_summary()
        self._toolbar()
        self._queue_windows_resize_repaint()

    def _queue_windows_resize_repaint(self):
        """Repaint once after conhost settles, without slowing down input."""
        if not WINDOWS or self.is_headless:
            return
        if self._windows_resize_timer is not None:
            self._windows_resize_timer.stop()
        self._windows_resize_timer = self.set_timer(0.2, self._repaint_windows_resize)

    def _repaint_windows_resize(self):
        self._windows_resize_timer = None
        if self._tidyc_shutting_down or self.is_headless or not self._screen_stack:
            return
        screen = self.screen
        update = screen._compositor.render_update(full=True)
        if update is not None:
            self._display(screen, update)

    def _toolbar(self):
        active = self.query_one(TabbedContent).active
        state = self._operations.get(active)
        if not state or not state[0]:
            state = next((s for s in self._operations.values() if s[0]), state)
        indicator = self.query_one("#activity", Activity)
        busy, symbol, zh, en = state or (False, "·", *TABS[active])
        indicator.set_class(symbol == "!", "failed")
        indicator.set_class(symbol == DONE_ICON, "done")
        indicator.show_state(busy, symbol)
        if self._tiny and state and not busy:
            zh, en = zh.split(" · ")[0], en.split(" · ")[0]
        paint(self.query_one("#titlebar", Static), self.t(zh, en))

    def _phase(self, pane, symbol, zh, en):
        self._operations[pane] = (symbol == "…", symbol, zh, en)
        self._toolbar()
        if pane == "cleanup-tab":
            self._sync_controls()
        if pane in ("large-tab", "cleanup-tab"):
            self._shortcuts()
        settle(self.query_one("#titlebar"), SETTLE)

    def on_tabbed_content_tab_activated(self, event):
        self._toolbar()
        self._shortcuts()
        target = {"cleanup-tab": "#summary", "large-tab": "#large-status",
                  "history-tab": "#history-status", "doctor-tab": "#doctor-summary"}
        settle(self.query_one(target[event.pane.id]), SETTLE)

    def _focus_pane(self, pane):
        if isinstance(self.screen, ModalScreen) or self.query_one(TabbedContent).active != pane:
            return
        first = {"cleanup-tab": "#actions", "history-tab": "#history-week",
                 "doctor-tab": "#doctor-findings", "large-tab": "#large-results"}[pane]
        widget = self.query_one(first)
        if isinstance(widget, DataTable) and not widget.display:
            fallback = {"large-tab": "#large-start", "doctor-tab": "#btn_doctor", "cleanup-tab": "#btn_rescan"}
            widget = self.query_one(fallback[pane])
        widget.focus()

    def action_page(self, number):
        pane = tuple(TABS)[number - 1]
        self.query_one(TabbedContent).active = pane
        self._focus_pane(pane)

    def action_language(self):
        if isinstance(self.screen, ModalScreen):
            return
        self.lang = self.t("en", "zh")
        self._localize()
        settle(self.query_one("#language"))
        try:
            language.remember(self.lang)
        except OSError as exc:
            self.notify(self.t("无法记住语言设置：", "Cannot save language: ") + str(exc), severity="warning")

    def _localize(self):
        self._toolbar()
        self._labels()
        cursors = {}
        for name, labels in COLUMNS.items():
            table = self.query_one("#" + name, FitTable)
            if name in ("doctor-findings", "large-results"):
                cursors[name] = table.cursor_row
            if name != "history-data":
                table.set_columns(self.t(*labels).split())
        self._refresh_capacity()
        self._refresh_summary()
        self._refresh_doctor()
        for pane, target in (("doctor-tab", "#doctor-summary"), ("cleanup-tab", "#summary")):
            phase = self._operations.get(pane)
            if phase and phase[0]:
                self.query_one(target, Static).update(self.t(*phase[2:]) + "…")
        self._render_large()
        self._render_history(reflow=True)
        for name, row in cursors.items():
            self.query_one("#" + name, DataTable).move_cursor(row=row, animate=False)
        self._refresh_details()
        self._refresh_doctor_details()

    def _shortcuts(self):
        active = self.query_one(TabbedContent).active
        # Ambiguous-width footer glyphs can wrap conhost's last row and scroll
        # the alternate buffer, discarding the first row of the interface.
        hints = [("1-4" if WINDOWS else "1–4", None, "切页", "Tabs")]
        if active == "cleanup-tab" and not self._busy and self.state.actions:
            hints += [("Space", "toggle", "勾选", "Select"), ("X", "execute_dry_run", "预演", "Preview"),
                      ("A", "select_safe", "安全项", "Safe only"), ("N", "clear_selection", "清空", "Clear"),
                      ("R", "rescan", "重扫", "Rescan"), ("Ctrl+X", "execute_real", "清理…", "Clean…")]
        elif active == "cleanup-tab" and not self._busy:
            hints.append(("R", "rescan", "重新扫描", "Rescan"))
        elif active == "large-tab" and self._large_running:
            hints.append(("Esc", "cancel_large", "取消扫描", "Cancel"))
        elif active == "doctor-tab":
            hints.append(("F5", "run_doctor", "体检", "Run doctor"))
        hints += [("Tab", None, "切换焦点", "Move focus"), ("L", "language", "语言", "Language")]
        footer = Text(no_wrap=True)
        quit_label = self.t("退出", "Quit")
        room = self._columns - 2 - cell_len(quit_label) - 4
        for key, action, zh, en in hints:
            label = self.t(zh, en)
            if WINDOWS:
                label = label.replace("…", "")
            width = cell_len(key + " " + label) + 2
            if width <= room:
                part = Text.assemble((key, "bold"), " " + label)
                if action:
                    part.on(click=f"app.{action}")
                footer.append(part)
                footer.append("  ")
                room -= width
        footer.append(Text.assemble(("Q", "bold"), " " + quit_label).on(click="app.quit"))
        paint(self.query_one("#shortcuts", Static), footer)

    def _labels(self):
        language_button = self.t("English", "中文")
        self.query_one("#language", Button).label = language_button if self._tiny else language_button + " · L"
        self._shortcuts()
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
        self._sync_controls()

    def _sync_controls(self):
        """Keep the available actions and their explanation in sync with the list."""
        row = self.query_one("#actions", DataTable).cursor_row
        picked = self.state.selected
        ready = not self._busy and not self.state.scan.scan_error
        selectable = self.state.is_selectable(row)
        receipt = self.query_one("#receipt", Button)
        receipt.disabled = not self._receipt or self._busy
        if self._busy and not self._scanning:
            label = self.t("记录中", "Saving") if self._tiny else self.t("正在记录", "Saving log…")
        elif not self._receipt:
            label = self.t("无记录", "No log") if self._tiny else self.t("暂无记录", "No log yet")
        else:
            label = self.t("记录", "Log") if self._tiny else self.t("查看记录 F2", "View log F2")
        if str(receipt.label) != label:
            receipt.label = label
        enabled = {
            "btn_rescan": not self._busy,
            "btn_select": ready and selectable,
            "btn_safe": ready and self._has_safe,
            "btn_clear": ready and bool(picked),
            "btn_dry": ready and bool(picked),
            "btn_exec": ready and bool(picked),
        }
        for key, active in enabled.items():
            button = self.query_one("#" + key, Button)
            if button.disabled == active:
                button.disabled = not active
        toggle = self.query_one("#btn_select", Button)
        label = self.t(*(COMPACT if self._compact else BUTTONS)["btn_select"])
        if row in picked:
            label = self.t("取消勾选", "Deselect")
        if str(toggle.label) != label:
            toggle.label = label
        if self._busy:
            hint = self.t("处理中，可以切换页面", "Working · Switch tabs")
        elif self._save_blocked:
            hint = self.t("未能保存，检查目录权限和空间", "Check write access and space")
        elif self._result_current:
            preview, stats = self._receipt
            if stats.get("audit_error"):
                hint = self.t("审计中断，先核对记录", "Audit error · Check log")
            elif stats.get("failed"):
                hint = self.t(f"失败 {stats['failed']} 项，请核对记录", f"{stats['failed']} failed · Check log")
            elif preview:
                hint = self.t("预演完成，未删除文件", "Preview · Files kept")
            elif stats.get("changed_files"):
                kept = stats["changed_files"]
                hint = self.t(f"保留 {kept} 个文件，请核对记录", f"{kept} kept · Check log")
            elif stats.get("free_delta_mb") is not None:
                delta = f"{stats['free_delta_mb']:+.1f} MiB"
                hint = self.t(f"可用空间 {delta}", f"Free {delta}")
                if not self._tiny:
                    hint += self.t(f"  ·  成功 {stats['success']}，跳过 {stats['skipped']}",
                                   f"  ·  {stats['success']} done, {stats['skipped']} skipped")
            else:
                hint = self.t(f"成功 {stats['success']} · 跳过 {stats['skipped']}",
                              f"{stats['success']} done · {stats['skipped']} skipped")
        elif self.state.scan.scan_error:
            hint = self.t("按 R 重新扫描", "Press R to retry")
        elif not self.state.actions:
            hint = self.t("无需清理，可稍后重新扫描", "No cleanup needed")
        elif not selectable:
            hint = self.t("此项受保护，仅供查看", "Protected · View only")
        elif picked:
            hint = self.t("先预演，不会删除文件", "Preview keeps all files")
        elif not self._has_safe:
            hint = self.t("没有安全项，请手动勾选", "No safe items · Pick one")
        elif self._tiny:
            hint = self.t("点方框勾选，再预演", "Tick a box to preview")
        elif self._compact:
            hint = self.t("点名称看详情，点方框勾选后预演", "Name for details · Box to select")
        else:
            hint = self.t("点名称查看详情，点方框勾选后预演", "Click a name for details. Tick a box to preview.")
        paint(self.query_one("#tip", Static), hint)

    def _load_history(self):
        # Ignore stale reads if the user switches the period again mid-load.
        self._history_seq += 1
        token, days = self._history_seq, self.days
        self._history_report, self._history_read_error = None, ""
        self._phase("history-tab", "…", "读取空间趋势", "Reading disk history")
        self._render_history()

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
                self._phase("history-tab", DONE_ICON, f"最近 {self.days} 天", f"Last {self.days} days")
            settle(self.query_one("#history-status"), SETTLE)

    def _period_buttons(self):
        for days, name in ((7, "week"), (30, "month"), (90, "quarter")):
            self.query_one("#history-" + name, Button).variant = "primary" if self.days == days else "default"

    def _history_heading(self, report):
        """Reserve the second line for the graph, even on a short terminal."""
        points = report["trend"]
        summary = history.summary(report, self.lang)
        if len(points) > 1:
            room = self._columns - 2
            if cell_len(summary) > room:
                used, free, daily = report["used_delta_gib"], report["free_delta_gib"], report["daily_gib"]
                summary = self.t(f"已用 {used:+.2f} GiB  可用 {free:+.2f} GiB",
                                 f"Used {used:+.2f} GiB  Free {free:+.2f} GiB")
                if daily is not None:
                    rate = self.t(f"  日均 {daily:+.2f} GiB", f"  {daily:+.2f} GiB/day")
                    if cell_len(summary + rate) <= room:
                        summary += rate
                if cell_len(summary) > room:
                    summary = self.t(f"已用 {used:+.2f} 可用 {free:+.2f} GiB",
                                     f"Used {used:+.2f} Free {free:+.2f} GiB")
                span = points[0]["timestamp"][:10] + " → " + points[-1]["timestamp"][:10] + "  "
                if cell_len(span + summary) <= room:
                    summary = span + summary
            label = self.t("已用空间 ", "Used ")
            summary += "\n" + label + history.sparkline(points, max(2, min(40, room - cell_len(label))))
        self.query_one("#history-status", Static).update(summary)

    def _render_history(self, *, reflow=False):
        self._period_buttons()
        t = self.t
        timeline = self.query_one("#history-data", FitTable)
        changes = self.query_one("#history-growth", FitTable)
        status = self.query_one("#history-status", Static)
        caption = self.query_one("#history-caption", Static)
        note = self.query_one("#history-note", Details)
        self.query_one("#history-save", Button).disabled = self._capturing
        report = self._history_report
        points = report["trend"] if report else []
        directories = report["changes"] if report else []
        # Language and width changes only affect headings and whether the
        # delta column fits. Keep the current folder and snapshot in view.
        last_row = timeline.cursor_row if reflow else 0
        widths = (0, 8, 8) if self._tiny else (0, 9, 9, 11)
        rebuild = not reflow or widths != timeline.widths
        if rebuild:
            timeline.clear(columns=True)
            timeline.widths = widths
        if not reflow:
            changes.clear()
        timeline.display = bool(points)
        caption.display = changes.display = bool(directories)
        note.set_class(not points, "placeholder")
        if self._history_read_error:
            status.update(t("无法读取历史，请检查权限。", "Cannot read history. Check access."))
            note.update(Text(t("检查权限后刷新历史。", "Check access, then refresh.") + "\n\n" + self._history_read_error))
            return
        if report is None:
            status.update(t(f"正在读取最近 {self.days} 天的记录…", f"Loading the last {self.days} days…"))
            note.update(t("正在读取本机快照…", "Reading local snapshots…"))
            return

        self._history_heading(report)
        if self._tiny:
            timeline.set_columns(t(("时间", "已用GiB", "可用GiB"), ("Time", "Used GiB", "Free GiB")))
        else:
            timeline.set_columns(t(*COLUMNS["history-data"]).split())
        if rebuild:
            for i in reversed(range(len(points))):
                point = points[i]
                cells = [SnapshotTime(point["timestamp"]), f"{point['used_gib']:.2f}", f"{point['free_gib']:.2f}"]
                if not self._tiny:
                    delta = point["used_gib"] - points[i-1]["used_gib"] if i else None
                    cells.append("—" if delta is None else f"{delta:+.2f}")
                timeline.add_row(*cells)
            if last_row:
                timeline.move_cursor(row=last_row, animate=False)
        caption.update(t("目录变化 · 首尾快照对比", "Folder changes · First vs last"))
        if not reflow:
            for item in directories:
                delta = item["delta_mib"]
                path = item["path"]
                name = ntpath.basename(path) or path
                changes.add_row(Text(name, overflow="ellipsis"), Text(f"{delta:+,.1f}", style="bold", justify="right"))
        self._history_details(timeline=timeline.has_focus)

    def _history_details(self, timeline=False):
        report = self._history_report
        if not report:
            return
        t = self.t
        points, changes = report["trend"], report["changes"]
        lines = []
        if self._history_error:
            lines.append(t("快照保存失败  ", "Snapshot failed  ") + self._history_error)
        if report["invalid"]:
            lines.append(t("已跳过无效快照 ", "Invalid snapshots skipped  ") + str(report["invalid"]))
        if not points:
            lines.append(t("先采集一次快照，稍后再采集一次就能看出变化。",
                           "Capture a snapshot now and another later to compare."))
        elif timeline or not changes:
            i = len(points) - 1 - self.query_one("#history-data", DataTable).cursor_row
            if 0 <= i < len(points):
                stamp = points[i]["timestamp"][:19].replace("T", " ")
                delta = points[i]["used_gib"] - points[i-1]["used_gib"] if i else None
                lines.append(stamp + (t(f"  较上次 {delta:+.2f} GiB", f"  Change {delta:+.2f} GiB")
                                      if delta is not None else ""))
            if not changes and len(points) >= 2:
                lines.append(t("可比目录无变化", "No changes in comparable folders"))
        else:
            row = self.query_one("#history-growth", DataTable).cursor_row
            if 0 <= row < len(changes):
                item = changes[row]
                lines += [item["path"], f"{item['before_mib']:,.1f} → {item['after_mib']:,.1f} MiB"]
        if self._compact and len(points) > 1:
            lines.append(history.summary(report, self.lang))
        if len(points) >= 2:
            lines.append(t("仅对比首尾都有的目录，估算值不可相加。已排除 ",
                           "Only shared paths are compared. Do not sum overlapping sizes. Excluded: ")
                         + str(report["unmatched"]))
        lines.append(t("仅保存在本机", "Stored locally") +
                     ("" if self.auto_save else t(" · 自动记录已关闭", " · Auto-save off")))
        self.query_one("#history-note", Details).update(Text("\n".join(lines)))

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
        if isinstance(self.screen, ModalScreen) and action in {
            "page", "cancel_large", "rescan", "run_doctor", "language", "receipt", "toggle", "select_current", "select_safe",
            "deselect_current", "clear_selection", "execute_dry_run", "execute_real",
        }:
            return False
        if action == "cancel_large":
            return self._large_running and self.query_one(TabbedContent).active == "large-tab"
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
        self._render_large()
        self.query_one("#large-start", Button).disabled = True
        self.query_one("#large-cancel", Button).disabled = False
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

    def action_cancel_large(self):
        if self._large_running:
            self._large_cancel.set()
            self.query_one("#large-cancel", Button).disabled = True
            self._phase("large-tab", "…", "正在取消扫描", "Cancelling scan")
            self._large_status(self.t("正在取消，请稍候…", "Cancelling…"))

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
            count = report.matches
            self._phase("large-tab", DONE_ICON, f"找到 {count} 个大文件",
                        f"{count} large {'file' if count == 1 else 'files'}")
        self._focus_pane("large-tab")
        settle(self.query_one("#large-status"), SETTLE)

    def _render_large(self):
        t = self.t
        report = self._large_report
        table = self.query_one("#large-results", FitTable)
        details = self.query_one("#large-details", Details)
        table.clear()
        table.display = bool(report and report.files)
        details.set_class(not table.display, "placeholder")
        if self._large_running:
            self._large_status(t("正在扫描 C 盘，可随时取消…", "Scanning C: · Cancel anytime…"))
            details.update(t("正在查找大文件\n\n按 Esc 可停止扫描，已找到的结果会保留。",
                             "Looking for large files\n\nPress Esc to stop and keep partial results."))
            return
        if self._large_error:
            self._large_status(t("扫描失败，请检查权限。", "Scan failed. Check access. ") + self._large_error)
            details.update(Text(t("请确认可以读取 C 盘，再重新扫描。", "Check access to C: and retry.")
                                + "\n\n" + self._large_error))
            return
        if report is None:
            self._large_status(t("只读扫描 C 盘 · 不会删除文件", "Read only · No files deleted"))
            details.update(t("哪些文件占用空间最多？\n\n点击下方按钮查找至少 500 MiB 的文件。\n只显示最大的 200 个，可随时取消。",
                             "Which files take up the most space?\n\nScan for files of 500 MiB or more. "
                             "See the largest 200. Cancel anytime."))
            return
        for row in report.files:
            table.add_row(Text(ntpath.basename(row["path"]), overflow="ellipsis"),
                          Text(space(row["size_bytes"] / 1024**2), justify="right"))
        c = report.coverage
        self._large_status(t(f"只读 · 找到 {report.matches} 个 · 已检查 {c.inspected} 个文件",
                             f"Read only · {report.matches} found · {c.inspected} checked"))
        self._large_details()

    def _large_details(self):
        report = self._large_report
        if not report:
            return
        t = self.t
        c = report.coverage
        body = Text()
        index = self.query_one("#large-results", DataTable).cursor_row
        if 0 <= index < len(report.files):
            row = report.files[index]
            try:
                date = datetime.fromtimestamp(row["modified"]).strftime("%Y-%m-%d")
            except (OSError, OverflowError, ValueError):
                date = t("未知", "Unknown")
            kind, advice = row["kind"], row["advice"]
            if self.lang == "en":
                kind, advice = FILE_LABELS.get(kind, (kind, advice))
            body.append(kind + "  ·  " + date + "\n", style="bold")
            body.append(advice + "\n\n" + row["path"])
        elif c.cancelled:
            body.append(t("已取消，尚未发现大文件。", "Cancelled before finding any large files."))
        else:
            body.append(t("已检查的文件中没有达到 500 MiB 的项目。", "No files of 500 MiB or more in the checked locations."))
        body.append(t(f"\n\n显示 {len(report.files)} 个  ·  ≥ 500 MiB\n权限不足 {c.denied}  ·  失败 {c.errors}  ·  跳过链接 {c.links}",
                      f"\n\n{len(report.files)} shown  ·  ≥ 500 MiB\n{c.denied} denied  ·  {c.errors} errors  ·  {c.links} links skipped"))
        self.query_one("#large-details", Details).update(body)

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
        self._busy = self._scanning = True
        self._result_current = False
        self._phase("cleanup-tab", "…", "扫描磁盘", "Scanning disk")
        self._refresh_capacity()
        self._refresh_summary()
        self._refresh_details()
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
        self._busy = self._scanning = False
        self.state.scan = scan
        self._result_current = self._save_blocked = False
        self._measured_free = next((d.free_gb * 1024 for d in scan.disks if d.drive.upper() == "C:"), None)
        self.state.actions = actions
        self.state.clear_selection()
        if self.auto_save and not scan.scan_error:
            self._history_error = error
            self._load_history()
        if scan.scan_error:
            self._phase("cleanup-tab", "!", "扫描失败，按 R 重试", "Scan failed · R to retry")
        else:
            count = len(actions)
            self._phase("cleanup-tab", DONE_ICON, f"扫描完成 · {count} 项",
                        f"Scan complete · {count} {'item' if count == 1 else 'items'}")
        self._refresh_table()
        self._refresh_capacity()
        self._refresh_summary()
        self._refresh_details()
        self._focus_pane("cleanup-tab")

    def _refresh_table(self) -> None:
        table = self.query_one("#actions", DataTable)
        table.clear()
        self._available_count = 0
        self._available_mb = 0.0
        self._has_safe = False
        for index, action in enumerate(self.state.actions):
            selectable = self.state.is_selectable(index)
            if selectable:
                self._available_count += 1
                self._available_mb += action.size_mb
                self._has_safe = self._has_safe or is_auto_safe_action(action)
            selected = UNCHECKED_ICON if selectable else "—"
            risk = LevelLabel(self, effective_risk(action))
            table.add_row(
                selected, ActionName(self, action),
                Text(space(action.size_mb), justify="right"), risk, key=str(index),
            )

    def _refresh_capacity(self):
        disk = next((d for d in self.state.scan.disks if d.drive.upper() == "C:"), None)
        view = self.query_one("#capacity", Static)
        content = Text(no_wrap=True)
        content.append(self.t("C 盘  ", "C:  "), style="bold")
        if self._scanning or self._measured_free is None or self.state.scan.scan_error:
            content.append(self.t("读取中…", "Reading…") if self._scanning else self.t("空间未知", "Size unavailable"))
        else:
            free = self._measured_free
            if disk and disk.total_gb and self._columns >= 50:
                used = max(0, min(1, 1 - free / (1024 * disk.total_gb)))
                length = 12 if self._columns >= 100 else 6
                count = round(used * length)
                content.append("━" * count, style="#5198e1")
                content.append("━" * (length - count), style="dim")
                content.append(self.t(f" 已用 {used:.0%}  ", f" {used:.0%} used  "))
            amount = space(free)
            content.append(self.t(f"可用 {amount}", f"{amount} free"), style="bold")
        paint(view, content)

    def _refresh_summary(self, changed_row=None) -> None:
        # Only selection methods add indices, after checking policy. Don't repeat
        # filesystem checks for every selected row on every keypress. Both
        # confirmation and execution independently validate the current policy.
        selected = self.state.selected
        if changed_row is None or not selected:
            self._selected_mb = sum(self.state.actions[i].size_mb for i in selected)
        else:
            delta = self.state.actions[changed_row].size_mb
            self._selected_mb += delta if changed_row in selected else -delta
        line = Text(no_wrap=True, overflow="ellipsis")
        if self._scanning:
            line.append(self.t("只读扫描，不会删除文件", "Read only · No files deleted"))
        elif self.state.scan.scan_error:
            line.append(self.t("未完成扫描", "Scan incomplete"))
        elif not self.state.actions:
            line.append(self.t("暂无清理建议", "Nothing to clean"))
        elif not self._available_count:
            line.append(self.t("全部仅供查看", "All items are view only"))
        elif not selected:
            count = self._available_count
            line.append(self.t(f"可选 {count} 项", f"{count} available"), style="bold")
            line.append(self.t("  合计  ", "  Total  "))
            line.append(space(self._available_mb), style="bold")
        else:
            line.append(self.t(f"已选 {len(selected)} 项", f"{len(selected)} selected"), style="bold")
            line.append(self.t("  预计处理  ", "  Est.  "))
            line.append(space(self._selected_mb), style="bold")
        paint(self.query_one("#summary", Static), line)

    def _refresh_details(self) -> None:
        details = self.query_one("#details", Details)
        show_table = bool(self.state.actions) and not self._scanning
        table = self.query_one("#actions")
        if table.display != show_table:
            table.display = show_table
        details.set_class(not show_table, "placeholder")
        self.query_one("#btn_rescan", Button).variant = "default" if show_table else "primary"
        self._sync_controls()
        if self._scanning:
            details.update(self.t("正在查找可清理项目\n\n将检查临时文件和应用缓存，完成后由你选择。",
                                  "Looking for cleanup suggestions\n\nNo files will be deleted. Choose what to review after the scan."))
            return
        action = self._current_action()
        if not action:
            if self.state.scan.scan_error:
                guidance = self.t("请检查 PowerShell 和读取权限，再重新扫描。",
                                  "Check PowerShell and read permissions, then rescan.")
                details.update(Text(guidance + "\n\n" + self.state.scan.scan_error))
            else:
                details.update(self.t("没有需要处理的项目\n\n如果空间仍然紧张，可切换到「大文件」查看占用。",
                                      "Nothing to clean\n\nStill running low on space? Check Large files."))
            return
        name, hint = action_text(action, self.lang)
        body = Text(name, style="bold")
        risk = effective_risk(action)
        level = self.label(risk) + ("" if risk == "safe" else self.t("风险", " risk"))
        body.append("\n" + space(action.size_mb) + "   " + level + "   " + self.label(action.action),
                    style="not bold")
        if not self.state.is_selectable(self.query_one("#actions", DataTable).cursor_row):
            body.append(self.t("\n仅供查看，受清理策略保护", "\nView only · Protected by policy"))
        if hint:
            if self.lang == "zh" and action.candidates is not None:
                hint = hint.replace(" 个文件。", " 个文件。\n", 1).rstrip("\n")
            body.append("\n\n" + hint, style="not bold")
        if action.cmd and action.cmd not in hint:
            body.append("\n" + action.cmd, style="not bold")
        body.append(self.t("\n\n位置\n", "\n\nLocation\n"))
        body.append(action.path, style="not bold")
        body.append(self.t("\n\n来源\n", "\n\nSource\n"))
        body.append(self.label(action.source) + (" · " + action.rule_id if action.rule_id else ""),
                    style="not bold")
        details.update(body)

    def doc(self, text):
        return doctor_text(text, self.lang)

    def _doctor_score(self, report):
        summary = Text(self.t("评分 ", "Score ") + f"{report.score}/100", style="bold")
        summary.append("   " + self.doc(report.verdict), style="not bold")
        self.query_one("#doctor-summary", Static).update(summary)

    def _refresh_doctor(self) -> None:
        report = self.state.doctor_report
        table = self.query_one("#doctor-findings", DataTable)
        table.clear()
        table.display = bool(report and report.findings)
        self.query_one("#doctor-details", Details).set_class(not report, "placeholder")
        if not report:
            phase = self._operations.get("doctor-tab")
            prompt = self.t("按 F5 运行体检，完成后可保存。", "Press F5 to run doctor before saving.")
            if phase and phase[1] == "!":
                prompt = self.t("体检失败，请检查 PowerShell 和系统权限，按 F5 重试。",
                                "Doctor failed. Check PowerShell and permissions. F5 to retry.")
            self.query_one("#doctor-summary", Static).update(prompt)
            self._refresh_doctor_details()
            return

        self._doctor_score(report)
        for index, finding in enumerate(report.findings):
            table.add_row(Text(self.doc(finding.title), overflow="ellipsis"),
                          LevelLabel(self, finding.severity), key=str(index))
        self._refresh_doctor_details()

    def _refresh_doctor_details(self) -> None:
        details = self.query_one("#doctor-details", Details)
        report = self.state.doctor_report
        if not report:
            if self._doctor_busy:
                details.update(self.t("正在读取设备信息…", "Collecting device information…"))
            else:
                details.update(self.t("电脑为什么变慢？\n\n检查存储、内存和处理器，查看优先处理建议。\n体检不会更改系统设置。",
                                      "What could be slowing down this PC?\n\nCheck storage, memory and CPU. "
                                      "This does not change system settings."))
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
            f"{self.t('设备', 'Machine')}: {machine.get('manufacturer', '')} {machine.get('model', '')}\n"
            f"{self.t('主板', 'Board')}: {machine.get('baseboard', '-')}\n"
            f"CPU: {cpu.get('name', '-')} ({cpu.get('cores', 0)}C/{cpu.get('logical_processors', 0)}T)\n"
            f"{self.t('内存', 'Memory')}: {memory.get('total_gb', 0)} GB, {self.t('可用', 'free')} {memory.get('free_gb', 0)} GB, "
            f"{self.t('插槽', 'slots')} {memory.get('slots_used', 0)}/{memory.get('slots_total', 0)}\n"
            f"C: {c_drive.get('free_gb', 0)} GB {self.t('可用，已用', 'free, used')} {c_drive.get('used_pct', 0)}%\n"
            f"NVMe: {self.t('已检测到', 'yes') if facts.get('has_nvme') else self.t('未检测到', 'not detected')}\n"
        )
        body = Text()
        if finding:
            body.append(self.doc(finding.title) + "\n", style="bold")
            body.append(self.doc(finding.recommendation))
            body.append("\n\n" + self.label(finding.category) + "  ·  " + self.label(finding.severity) + "\n",
                        style="bold")
            body.append(self.doc(finding.evidence))
        else:
            body.append(self.t("没有发现需要处理的问题。", "No findings to review."))
        if self.state.last_doctor_file:
            body.append(self.t("\n\n保存位置\n", "\n\nSaved to\n"), style="bold")
            body.append(str(self.state.last_doctor_file))
        body.append(self.t("\n\n设备信息\n", "\n\nDevice information\n"), style="bold")
        body.append(header)
        for title, items in [
            (self.t("优先处理", "Next steps"), report.priority_plan),
            (self.t("预算建议", "Budget ladder"), report.budget_plan),
            (self.t("购买前核实", "Verify before buying"), report.verification_needed),
            (self.t("暂不建议", "Avoid for now"), report.not_recommended),
            (self.t("软件优化", "Software plan"), report.software_plan),
            (self.t("硬件升级", "Hardware plan"), report.upgrade_plan),
        ]:
            if items:
                body.append("\n" + title + "\n", style="bold")
                for i, item in enumerate(items, 1):
                    body.append(f"{i}. {self.doc(item)}\n")
        details.update(body)

    def _current_action(self):
        table = self.query_one("#actions", DataTable)
        if table.cursor_row < 0 or table.cursor_row >= len(self.state.actions):
            return None
        return self.state.actions[table.cursor_row]

    def _change_selection(self, operation, row=None):
        if self._busy or self.query_one(TabbedContent).active != "cleanup-tab":
            return
        table = self.query_one("#actions", DataTable)
        if operation in ("safe", "clear"):
            if operation == "safe" and not self._has_safe:
                return
            before = self.state.selected.copy()
            if operation == "safe":
                self.state.auto_select_safe()
            else:
                self.state.clear_selection()
            changed = before ^ self.state.selected
        else:
            if row is None:
                row = table.cursor_row
            if not self.state.is_selectable(row):
                return
            if not operation(row):
                return
            changed = (row,)
        if not changed:
            return
        if self._result_current or self._save_blocked:
            self._result_current = self._save_blocked = False
            self._phase("cleanup-tab", "·", "选择已更新", "Selection changed")
        table.refresh_marks(changed)
        self._refresh_summary(changed_row=row)
        settle(self.query_one("#summary"))
        self._sync_controls()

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

        def reviewed(confirmed):
            if confirmed:
                self._execute_selected(dry_run=False, reviewed=selected)
            else:
                self._focus_pane("cleanup-tab")

        self.push_screen(ConfirmExecuteScreen(selected), reviewed)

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
        self._focus_pane("doctor-tab")
        if report is None:
            self.notify(self.t("体检失败，按 F5 重试。", "Doctor failed. F5 to retry."), severity="error", timeout=8)
        else:
            self._phase("doctor-tab", DONE_ICON, f"体检完成 · {report.score}/100", f"Doctor · {report.score}/100")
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
        self._phase("doctor-tab", DONE_ICON, "体检报告已保存", "Report saved")
        self.state.last_doctor_file = path
        self._doctor_score(self.state.doctor_report)
        self._refresh_doctor_details()
        settle(self.query_one("#doctor-summary"))
        self.notify(self.t("体检报告已保存：", "Doctor report saved: ") + str(path), timeout=8)

    def action_open_cleanup(self) -> None:
        self.action_page(1)

    def _execute_selected(self, dry_run: bool, *, reviewed=None) -> None:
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
        if not dry_run and (not reviewed or len(reviewed) != len(selected)
                            or any(a is not b for a, b in zip(reviewed, selected))):
            self._phase("cleanup-tab", "!", "选择已变，请重新确认", "Selection changed · Review again")
            return
        if not selected:
            self.notify(self.t("尚未选择可执行的清理项。", "No executable actions selected."), severity="warning")
            return
        self._busy = True
        self._result_current = self._save_blocked = False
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
        after = None if dry_run else get_c_drive_free_mb()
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
            after,
        )

    def _preflight_failed(self, message):
        self._busy = False
        self._save_blocked = True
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
        free_after_mb: float | None = None,
    ) -> None:
        if self._tidyc_shutting_down:
            return
        self._busy = False
        self._receipt = (dry_run, {k: v for k, v in stats.items() if k != "completed_paths"})
        self._result_current = True
        if stats.get("audit_error") or stats["failed"]:
            self._phase("cleanup-tab", "!", "执行异常，请核对结果", "Check execution results")
        else:
            self._phase("cleanup-tab", DONE_ICON, "预演完成" if dry_run else "清理完成",
                        "Preview complete" if dry_run else "Cleanup complete")
        self.state.last_plan_file = plan_file
        self.state.last_audit_file = None if stats.get("audit_error") else audit_file
        if not dry_run:
            self._measured_free = free_after_mb
            self._refresh_capacity()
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
                self._shortcuts()
                if table.row_count:
                    row -= sum(index < row for index in remove_indices)
                    table.move_cursor(row=min(row, table.row_count - 1), animate=False)
        self._refresh_summary()
        self._refresh_details()
        self._focus_pane("cleanup-tab")

    def action_receipt(self):
        if not self._receipt or self._busy or self.query_one(TabbedContent).active != "cleanup-tab":
            return
        preview, stats = self._receipt
        t = self.t
        title = t("上次预演 · 未删除文件", "Last preview · No files deleted") if preview else t(
            "上次清理结果", "Last cleanup")
        text = Text(t(f"成功 {stats['success']}   失败 {stats['failed']}   跳过 {stats['skipped']}",
                      f"Succeeded {stats['success']}   Failed {stats['failed']}   Skipped {stats['skipped']}"))
        if not preview:
            delta = stats.get("free_delta_mb")
            text.append(t("\nC 盘可用空间变化  ", "\nChange in free space  "))
            text.append(t("未知", "Unknown") if delta is None else f"{delta:+.1f} MiB", style="bold")
        if stats.get("changed_files"):
            text.append(t(f"\n保留 {stats['changed_files']} 个已变更或无法核实的文件。",
                          f"\nKept {stats['changed_files']} changed or unverifiable files."))
        if stats.get("audit_error"):
            n = stats.get("not_started", 0)
            text.append(t(f"\n\n审计中断，未开始 {n} 项。请核对结果，勿重复执行。",
                          f"\n\nAudit interrupted. Not started: {n}. Verify before retrying."), style="bold")
            text.append("\n" + stats["audit_error"])
        text.append(t("\n\n计划文件\n", "\n\nPlan\n"), style="bold")
        text.append(self.state.last_plan_file)
        if self.state.last_audit_file:
            text.append(t("\n\n审计记录\n", "\n\nAudit log\n"), style="bold")
            text.append(self.state.last_audit_file)
        self.push_screen(ReceiptScreen(title, text), lambda _: self._focus_pane("cleanup-tab"))

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.data_table.id in ("history-data", "history-growth"):
            self._history_details(timeline=event.data_table.id == "history-data")
        elif event.data_table.id == "doctor-findings":
            self._refresh_doctor_details()
        elif event.data_table.id == "actions":
            self._change_selection(self.state.toggle, event.cursor_row)

    def on_data_table_row_highlighted(self, _event: DataTable.RowHighlighted) -> None:
        if _event.data_table.id in ("history-data", "history-growth"):
            if _event.data_table.has_focus:
                self._history_details(timeline=_event.data_table.id == "history-data")
        elif _event.data_table.id == "large-results":
            self._large_details()
            settle(self.query_one("#large-details"))
        elif _event.data_table.id == "doctor-findings":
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
            "receipt": self.action_receipt,
            "history-save": self._capture,
            "history-reload": self._load_history,
            "large-start": self._start_large,
            "large-cancel": self.action_cancel_large,
            "btn_rescan": self.action_rescan,
            "btn_select": self.action_toggle,
            "btn_safe": self.action_select_safe,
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
            if event.button.id in ("btn_select", "btn_safe", "btn_clear"):
                self._focus_pane("cleanup-tab")


def run_tui(config: Optional[dict] = None, min_size: int = 50, restore_point: bool = False) -> None:
    with suspend_console_logging(), preserve_windows_console_cursor():
        DiskCleanerTUI(config=config, min_size=min_size, restore_point=restore_point).run()
