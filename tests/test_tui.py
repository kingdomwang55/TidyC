"""Exercise real terminal input and rendering without scanning the host."""
import inspect
import os
import sys
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from textual import events
from textual.widgets import Button, TabbedContent

from core.doctor import DoctorFinding, DoctorReport
from core.files import Coverage, LargeReport
from core.models import CleanupAction, DiskInfo, ScanResult
from tui.app import ConfirmExecuteScreen, DiskCleanerTUI
from tui.terminal import CHECKED_ICON, DONE_ICON, MENU_ICON, SPINNER_FRAMES, WINDOWS


def sample_actions():
    return [
        CleanupAction("Chrome", "C:/Sample/Cache", 1600.5, risk="low", action="delete_contents"),
        CleanupAction("pip", "C:/Sample/pip", 96, risk="safe", action="shell_cmd", cmd="echo sample"),
        CleanupAction("Updates", "C:/Windows/Updates", 412, risk="high", action="skip"),
    ]


def visible(app):
    return "\n".join(line.text for line in app.screen._compositor.render_strips())


def send_pointer(app, kind, widget, x, y, button=1):
    # Send real screen coordinates so press and release can land on different
    # cells. Older Pilot.click versions only simulate the primary button.
    args = dict(x=widget.region.x + x, y=widget.region.y + y, delta_x=0, delta_y=0,
                button=button, shift=False, meta=False, ctrl=False)
    if "widget" in inspect.signature(kind).parameters:
        args["widget"] = None
    app.post_message(kind(**args))


@asynccontextmanager
async def session(*, size=(108, 32), lang="zh", actions=None, gate=None, reduced=True):
    def scan(*args, **kwargs):
        if gate is not None:
            gate.wait(5)
        return ScanResult(disks=[DiskInfo("C:", 500, 50, 90)])

    with tempfile.TemporaryDirectory() as folder, patch.dict(
        os.environ, LOCALAPPDATA=folder, TIDYC_OUTPUT_DIR=folder
    ), patch("tui.app.scan_system", side_effect=scan), patch(
        "tui.app.RuleAnalyzer.analyze", return_value=sample_actions() if actions is None else actions
    ):
        app = DiskCleanerTUI(config={"language": lang, "reduce_motion": reduced,
                                     "history": {"auto_save": False}})
        async with app.run_test(size=size) as pilot:
            if gate is None:
                await app.workers.wait_for_complete()
            await pilot.pause()
            try:
                yield app, pilot
            finally:
                if gate is not None:
                    gate.set()


class WindowsTerminalTests(unittest.TestCase):
    def test_modern_windows_console_uses_truecolor_without_overriding_user_choice(self):
        from tui import terminal

        version = SimpleNamespace(major=10, build=19045)
        with patch.object(terminal, "WINDOWS", True), \
                patch.object(terminal.sys, "getwindowsversion", create=True, return_value=version), \
                patch.dict(os.environ, {}, clear=True):
            terminal.configure_terminal_environment()
            self.assertEqual(os.environ["TEXTUAL_COLOR_SYSTEM"], "truecolor")
        with patch.object(terminal, "WINDOWS", True), \
                patch.dict(os.environ, {"TEXTUAL_COLOR_SYSTEM": "256"}, clear=True):
            terminal.configure_terminal_environment()
            self.assertEqual(os.environ["TEXTUAL_COLOR_SYSTEM"], "256")

    def test_windows_markers_do_not_depend_on_missing_or_braille_glyphs(self):
        self.assertEqual(MENU_ICON, "≡" if WINDOWS else "☰")
        self.assertEqual(DONE_ICON, "√" if WINDOWS else "✓")
        self.assertEqual(CHECKED_ICON, DONE_ICON)
        if WINDOWS:
            self.assertTrue(all(frame.isascii() and len(frame) == 1 for frame in SPINNER_FRAMES))

    def test_real_tui_entry_uses_the_console_logging_scope(self):
        with patch("tui.app.suspend_console_logging") as scope, \
                patch("tui.app.preserve_windows_console_cursor") as cursor, \
                patch("tui.app.DiskCleanerTUI") as app_type:
            from tui.app import run_tui
            run_tui(config={"language": "zh"})
            scope.assert_called_once_with()
            self.assertTrue(scope.return_value.__enter__.called)
            self.assertTrue(cursor.return_value.__enter__.called)
            app_type.return_value.run.assert_called_once_with()


class CleanupInputTests(unittest.IsolatedAsyncioTestCase):
    async def test_secondary_click_never_toggles_or_confirms(self):
        async with session() as (app, pilot):
            async def right_click(selector, x=1, y=0):
                target = app.screen.query_one(selector)
                send_pointer(app, events.MouseDown, target, x, y, button=3)
                send_pointer(app, events.MouseUp, target, x, y, button=3)
                await pilot.pause()

            await right_click("#actions", 1, 2)
            self.assertFalse(app.state.selected)
            await right_click("#shortcuts", 13)
            self.assertFalse(app.state.selected)
            await right_click("#btn_select")
            self.assertFalse(app.state.selected)
            await pilot.press("s", "ctrl+x")
            with patch("tui.app.Cleaner.execute") as execute:
                await right_click("#execute")
                execute.assert_not_called()
            self.assertIsInstance(app.screen, ConfirmExecuteScreen)
            await pilot.press("escape")

    async def test_box_press_responds_before_release_and_drag_cannot_select_another_row(self):
        async with session() as (app, pilot):
            table = app.query_one("#actions")

            def pointer(kind, x, y):
                send_pointer(app, kind, table, x, y)

            def mark():
                return next(s.style for s in table.render_line(1) if "□" in s.text)

            before = mark()
            pointer(events.MouseDown, 1, 1)
            await pilot.pause()
            self.assertNotEqual(mark(), before)
            self.assertFalse(app.state.selected)
            pointer(events.MouseUp, 1, 2)
            await pilot.pause()
            self.assertEqual(mark(), before)
            self.assertFalse(app.state.selected)
            pointer(events.MouseDown, 8, 1)
            pointer(events.MouseUp, 1, 1)
            await pilot.pause()
            self.assertFalse(app.state.selected)
            pointer(events.MouseDown, 1, 1)
            await pilot.pause()
            send_pointer(app, events.MouseUp, app.query_one("#details"), 1, 1)
            await pilot.pause()
            self.assertEqual(mark(), before)
            self.assertIsNone(app.mouse_captured)
            pointer(events.MouseDown, 1, 2)
            pointer(events.MouseUp, 1, 2)
            await pilot.pause()
            self.assertEqual(app.state.selected, {1})

    async def test_back_to_back_events_toggle_their_original_rows(self):
        async with session(reduced=False) as (app, pilot):
            table = app.query_one("#actions")
            table.action_select_cursor()
            table.move_cursor(row=1)
            table.action_select_cursor()
            table.move_cursor(row=2)
            await pilot.pause()
            self.assertEqual(app.state.selected, {0, 1})
            self.assertIn("1.66 GiB", visible(app))
            self.assertTrue(app.query_one("#btn_select").disabled)

    async def test_pending_press_has_feedback_and_leaving_aborts_it(self):
        async with session(reduced=False) as (app, pilot):
            button = app.query_one("#btn_select", Button)
            before = button.styles.tint
            await pilot.mouse_down("#btn_select")
            self.assertNotEqual(button.styles.tint, before)
            self.assertFalse(app.state.selected)
            await pilot.hover("#details")
            await pilot.mouse_up("#details")
            self.assertEqual(button.styles.tint, before)
            self.assertIsNone(app.mouse_captured)
            self.assertFalse(app.state.selected)
            for _ in range(2):
                button.press()
            await pilot.pause()
            self.assertFalse(app.state.selected)

    async def test_delayed_leave_cannot_cancel_another_controls_press(self):
        async with session() as (app, pilot):
            table, button = app.query_one("#actions"), app.query_one("#btn_select")
            for owner, previous in ((button, table), (table, button)):
                owner.capture_mouse()
                try:
                    previous.on_leave()
                    self.assertIs(app.mouse_captured, owner)
                finally:
                    owner.release_mouse()

    async def test_tab_switch_aborts_pending_click(self):
        async with session() as (app, pilot):
            for selector in ("#btn_select", "#actions"):
                await pilot.mouse_down(selector, offset=(1, 1))
                await pilot.press("2")
                await pilot.pause()
                self.assertIsNone(app.mouse_captured)
                await pilot.mouse_up("#large-start")
                await pilot.press("1")
                self.assertFalse(app.state.selected)
                self.assertEqual(app.focused.id, "actions")

    async def test_dense_toggle_reads_only_the_changed_action_and_keeps_totals(self):
        class MeasuredList(list):
            reads = 0

            def __getitem__(self, key):
                self.reads += 1
                return super().__getitem__(key)

        items = MeasuredList([CleanupAction(str(i), f"C:/Sample/{i}", 1, risk="safe",
                                            action="shell_cmd", cmd="echo ok") for i in range(128)])
        async with session(actions=items) as (app, pilot):
            await pilot.press("a")
            items.reads = 0
            app.action_toggle()
            await pilot.pause()
            self.assertLess(items.reads, 20)
            self.assertIn("127 MiB", visible(app))
            await pilot.press("n", "space")
            self.assertIn("1 MiB", visible(app))

    async def test_mounting_a_scan_formats_only_visible_action_names(self):
        from tui.i18n import action_text

        with patch("tui.presentation.action_text", wraps=action_text) as render_name:
            async with session(actions=sample_actions() * 120) as (app, pilot):
                self.assertIn("Chrome", visible(app))
                self.assertLess(render_name.call_count, 100)
                table = app.query_one("#actions")
                table.move_cursor(row=359, animate=False)
                await pilot.pause()
                self.assertIn("Updates", table.render_line(360 - table.scroll_offset.y).text)

    async def test_language_changes_headers_risks_and_offscreen_names_without_rebuilding(self):
        items = [CleanupAction("用户临时文件", f"C:/Sample/{i}", 8, risk="low",
                               rule_id="user_temp") for i in range(160)]
        async with session(actions=items) as (app, pilot):
            table = app.query_one("#actions")
            table.move_cursor(row=107, animate=False)
            await pilot.press("space")
            await pilot.pause()
            offset = table.scroll_offset
            with patch.object(table, "clear", side_effect=AssertionError("rebuilt list")):
                app.action_language()
                await pilot.pause()
                self.assertEqual(table.scroll_offset, offset)
                self.assertEqual(table.cursor_row, 107)
                self.assertEqual(app.state.selected, {107})
                self.assertIn("Risk", table.render_line(0).text)
                row = table.render_line(107 - table.scroll_offset.y + 1).text
                for label in (CHECKED_ICON, "User temporary files", "low"):
                    self.assertIn(label, row)
                table.move_cursor(row=0, animate=False)
                await pilot.pause()
                self.assertIn("User temporary files", table.render_line(1).text)
                app.action_language()
                await pilot.pause()
                self.assertIn("用户临时文件", table.render_line(1).text)
                self.assertIn("风险", table.render_line(0).text)

    async def test_first_view_distinguishes_available_from_selected_and_protected(self):
        async with session() as (app, pilot):
            initial = visible(app)
            self.assertIn("可选 2 项", initial)
            self.assertIn("1.66 GiB", initial)
            self.assertIn("已用 90%", initial)
            self.assertIn("点名称", initial)
            await pilot.press("space")
            self.assertIn("已选 1 项", visible(app))
            self.assertIn("1.56 GiB", visible(app))
            self.assertNotIn("可选 2 项", visible(app))
            await pilot.press("n", "l")
            self.assertIn("2 available", visible(app))
            self.assertIn("1.66 GiB", visible(app))
            self.assertFalse(app.state.selected)

    async def test_loading_failure_and_empty_never_look_like_an_actionable_table(self):
        gate = Event()
        async with session(gate=gate) as (app, pilot):
            self.assertFalse(app.query_one("#actions").display)
            self.assertNotIn("Ctrl+X", visible(app))
            await pilot.press("l")
            self.assertIn("No files", visible(app))
            self.assertNotIn("Nothing to clean", visible(app))
            await pilot.press("2")
            gate.set()
            await app.workers.wait_for_complete()
            await pilot.pause()
            self.assertEqual(app.query_one(TabbedContent).active, "large-tab")
            await pilot.press("1")
            for error in ("", "Access denied [files]"):
                app._apply_results(ScanResult(scan_error=error), [])
                await pilot.pause()
                self.assertFalse(app.query_one("#actions").display)
                self.assertNotIn("Ctrl+X", visible(app))
                self.assertIn("Rescan", visible(app))
                self.assertIn(error or "Nothing to clean", visible(app))
                self.assertEqual(app.focused.id, "btn_rescan")
            await pilot.press("enter")
            await app.workers.wait_for_complete()
            await pilot.pause()
            self.assertEqual(app.focused.id, "actions")
            self.assertIn("Ctrl+X", visible(app))

    async def test_button_selection_continues_on_the_same_row_with_arrow_keys(self):
        async with session() as (app, pilot):
            await pilot.click("#btn_select")
            await pilot.press("down", "space")
            self.assertEqual(app.state.selected, {0, 1})
            await pilot.click("#btn_safe")
            self.assertEqual(app.focused.id, "actions")
            await pilot.click("#btn_clear")
            self.assertEqual(app.focused.id, "actions")
            self.assertEqual(app.focused.cursor_row, 1)
            await pilot.press("enter")
            self.assertEqual(app.state.selected, {1})

    async def test_first_space_selects_the_highlighted_item_not_language(self):
        async with session() as (app, pilot):
            self.assertFalse(app.state.selected)
            await pilot.press("space")
            self.assertEqual(app.lang, "zh")
            self.assertEqual(app.state.selected, {0})
            await pilot.press("down", "enter")
            self.assertEqual(app.state.selected, {0, 1})

    async def test_single_click_on_other_checkbox_and_name_inspection(self):
        async with session() as (app, pilot):
            await pilot.click("#actions", offset=(1, 2))
            self.assertEqual(app.state.selected, {1})
            self.assertIn(CHECKED_ICON, app.query_one("#actions").render_line(2).text)
            for _ in range(2):
                await pilot.click("#actions", offset=(9, 1))
            self.assertEqual(app.state.selected, {1})
            self.assertIn("Chrome", str(app.query_one("#details").body.render()))
            await pilot.click("#actions", offset=(1, 2))
            self.assertFalse(app.state.selected)

    async def test_protected_rows_have_no_checkbox_and_cannot_be_selected(self):
        async with session() as (app, pilot):
            table = app.query_one("#actions")
            self.assertNotIn("□", table.render_line(3).text)
            await pilot.click("#actions", offset=(1, 3))
            self.assertFalse(app.state.selected)
            self.assertTrue(app.query_one("#btn_select").disabled)
            self.assertIn("仅", str(app.query_one("#details").body.render()))

    async def test_controls_follow_worker_and_selection_without_stealing_focus(self):
        gate = Event()
        async with session(gate=gate) as (app, pilot):
            self.assertTrue(all(b.disabled for b in app.query("#buttons Button")))
            self.assertNotIn("暂无清理建议", visible(app))
            gate.set()
            await app.workers.wait_for_complete()
            await pilot.pause()
            for name in ("btn_dry", "btn_exec", "btn_clear"):
                self.assertTrue(app.query_one("#" + name).disabled)
            await pilot.click("#btn_safe")
            self.assertEqual(app.state.selected, {1})
            self.assertFalse(app.query_one("#btn_exec").disabled)
            self.assertFalse(app.query_one("#btn_dry").disabled)
            await pilot.click("#btn_clear")
            self.assertTrue(app.query_one("#btn_exec").disabled)
            self.assertIn("预演", visible(app))

    async def test_no_safe_items_does_not_clear_manual_selection(self):
        async with session(actions=sample_actions()[:1]) as (app, pilot):
            await pilot.click("#actions", offset=(1, 1))
            await pilot.press("a")
            self.assertEqual(app.state.selected, {0})
            self.assertTrue(app.query_one("#btn_safe").disabled)

    async def test_empty_or_failed_scans_leave_only_retry_available(self):
        async with session(actions=[]) as (app, pilot):
            for error in ("", "Access denied"):
                app._apply_results(ScanResult(scan_error=error), [])
                await pilot.pause()
                enabled = [b.id for b in app.query("#buttons Button") if not b.disabled]
                self.assertEqual(enabled, ["btn_rescan"])
                self.assertIn("重试" if error else "清理", visible(app))


class LayoutTests(unittest.IsolatedAsyncioTestCase):
    async def test_repeated_enabling_reuses_styles_until_theme_or_layout_changes(self):
        async with session() as (app, pilot):
            preview = app.query_one("#btn_dry", Button)
            self.assertEqual(len(app.query("#buttons Button")), 6)
            if hasattr(Button, "update_node_styles"):
                # Repeated first/last toggles should share Textual's match cache.
                sheet = app.stylesheet
                with patch.object(sheet, "apply", wraps=sheet.apply) as apply:
                    for _ in range(6):
                        app.action_toggle()
                caches = [call.kwargs.get("cache") for call in apply.call_args_list
                          if call.args and call.args[0] is preview]
                self.assertTrue(caches and all(cache is not None for cache in caches))
                self.assertEqual(len({id(cache) for cache in caches}), 1)
            for width, height in ((108, 32), (36, 20), (80, 24)):
                await pilot.resize_terminal(width, height)
                if hasattr(app, "register_theme"):
                    app.theme = "textual-light" if width == 36 else "tidyc"
                await pilot.pause()
                inactive = preview.styles.background
                await pilot.press("space")
                self.assertFalse(preview.disabled)
                self.assertNotEqual(preview.styles.background, inactive)
                self.assertEqual(preview.region.height, 1 if width == 36 else 3)
                await pilot.hover("#btn_dry")
                await pilot.press("space")
                self.assertTrue(preview.disabled)
                self.assertEqual(preview.styles.background, inactive)
                await pilot.hover("#actions")

    async def test_contrast_survives_live_theme_changes_and_hover(self):
        def luminance(color):
            values = (v / 255 for v in color.get_truecolor())
            linear = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in values]
            return sum(v * w for v, w in zip(linear, (0.2126, 0.7152, 0.0722)))

        def check(labels):
            cells = [s for strip in app.screen._compositor.render_strips() for s in strip]
            for label in labels:
                segment = next(s for s in cells if s.text.strip() == label)
                lo, hi = sorted((luminance(segment.style.color), luminance(segment.style.bgcolor)))
                self.assertGreaterEqual((hi + 0.05) / (lo + 0.05), 4.5, (app.theme, label))

        items = sample_actions() + [CleanupAction("Backup", "C:/Sample/Old", 8, risk="medium")]
        async with session(lang="en", actions=items) as (app, pilot):
            await pilot.press("space")
            table = app.query_one("#actions")
            with patch.object(table, "clear", side_effect=AssertionError("theme rebuilt list")):
                for theme in ("tidyc", "textual-light", "textual-dark"):
                    app.theme = theme
                    await pilot.hover("#btn_dry")
                    await pilot.pause(0.25)
                    check((CHECKED_ICON, "safe", "medium", "high", "Preview", "Clean…"))
                    await pilot.hover("#btn_exec")
                    await pilot.pause(0.15)
                    check(("Clean…",))
                    self.assertEqual(app.state.selected, {0})
                    self.assertEqual(table.cursor_row, 0)

    async def test_estimate_stays_with_its_unit_and_one_item_is_singular(self):
        async with session(size=(108, 32), lang="en", actions=sample_actions()[:1]) as (app, pilot):
            self.assertIn("Scan complete · 1 item", visible(app))
            self.assertNotIn("1 items", visible(app))
            await pilot.resize_terminal(32, 16)
            await pilot.press("space", "ctrl+x")
            self.assertIn("1.56 GiB", visible(app))

    async def test_short_review_avoids_a_blank_gap_between_item_and_scope(self):
        async with session(size=(36, 20), lang="en") as (app, pilot):
            await pilot.press("space", "ctrl+x")
            table = app.screen.query_one("#review")
            self.assertLessEqual(table.size.height, table.row_count + table.header_height + 2)
            self.assertIn("Recycle Bin", visible(app))
            self.assertIn("Cancel", visible(app))

    async def test_file_age_and_command_warnings_use_natural_english(self):
        action = sample_actions()[0]
        action.candidates = [object()]
        action.suggestion = "至少 1 天"
        async with session(lang="en", actions=[action, sample_actions()[1]]) as (app, pilot):
            self.assertIn("1 file at least 1 day old", visible(app))
            await pilot.press("a", "ctrl+x")
            self.assertIn("may be irreversible", visible(app))
            self.assertNotIn("command(s)", visible(app))

    async def test_menu_status_clock_and_language_have_distinct_targets(self):
        async with session() as (app, pilot):
            for width in (108, 80, 48, 32):
                await pilot.resize_terminal(width, 26)
                await pilot.pause()
                parts = [w.region for w in app.query("#toolbar > *") if w.display]
                for index, region in enumerate(parts):
                    self.assertFalse(any(region.overlaps(other) for other in parts[:index]), parts)
                self.assertIn("English", visible(app))
                if width >= 50:
                    self.assertIn("TidyC", visible(app))

    async def test_standard_terminal_keeps_the_location_and_large_targets_in_view(self):
        item = sample_actions()[0]
        item.name = "用户临时文件"
        item.path = r"C:\Users\Alex\AppData\Local\Temp"
        item.candidates = []
        item.suggestion = "至少 1 天 · 128 个文件。只处理旧的临时文件，变化的文件将保留。"
        async with session(size=(80, 24), actions=[item]) as (app, pilot):
            await pilot.press("space")
            self.assertEqual(app.query_one("#btn_dry").region.height, 3)
            self.assertIn("位置", visible(app))
            self.assertIn("Temp", visible(app))
            self.assertGreaterEqual(app.query_one("#actions").size.height, 11)
            await pilot.resize_terminal(108, 32)
            await pilot.pause()
            self.assertEqual(app.query_one("#toolbar").region.height, 3)
            self.assertEqual(app.state.selected, {0})

    async def test_item_name_size_and_risk_fit_without_panning_or_losing_the_row(self):
        actions = sample_actions()
        actions[1].name = "pip " + "下载缓存" * 60
        async with session(actions=actions * 20, lang="en") as (app, pilot):
            table = app.query_one("#actions")
            table.move_cursor(row=28, animate=False)
            await pilot.pause()
            await pilot.press("space")
            for width, height in [(32, 20), (38, 23), (78, 24), (100, 30), (160, 45)]:
                await pilot.resize_terminal(width, height)
                await pilot.pause()
                self.assertEqual(table.max_scroll_x, 0, width)
                self.assertEqual(table.cursor_row, 28)
                row = table.render_line(28 - table.scroll_offset.y + 1).text
                for token in (CHECKED_ICON, "pip", "96", "safe"):
                    self.assertIn(token, row, (width, row))
                self.assertEqual(app.state.selected, {28})

    async def test_single_large_resize_preserves_space_and_exit_hint_on_the_first_frame(self):
        async with session(size=(120, 38)) as (app, pilot):
            await pilot.resize_terminal(32, 16)
            await pilot.pause()
            self.assertIn("50 GiB", visible(app))
            self.assertIn("Q 退出", visible(app).splitlines()[-1])
            await pilot.resize_terminal(120, 38)
            await pilot.pause()
            self.assertIn("已用 90%", visible(app))
            self.assertIn("Ctrl+X", visible(app).splitlines()[-1])

    async def test_selection_does_not_move_buttons_or_hide_reclaim_size(self):
        async with session(lang="en") as (app, pilot):
            buttons = list(app.query("#buttons Button"))
            positions = [b.region for b in buttons]
            await pilot.press("space")
            self.assertEqual([b.region for b in buttons], positions)
            for width, height in [(108, 24), (79, 24), (48, 24), (32, 24), (32, 20)]:
                await pilot.resize_terminal(width, height)
                await pilot.pause()
                self.assertIn("1.56 GiB", visible(app))
                self.assertIn("50 GiB", visible(app))
                self.assertIn("Preview", visible(app))
                for button in buttons:
                    self.assertIn(str(button.label), visible(app), (width, button.id))

    async def test_age_and_count_stay_together_without_changing_the_plan_text(self):
        item = sample_actions()[0]
        item.candidates = []
        hint = "至少 1 天 · 128 个文件。仅处理预览清单中未变化的旧文件，请先关闭安装程序"
        item.suggestion = hint
        async with session(actions=[item]) as (app, pilot):
            self.assertIn("至少 1 天 · 128 个文件。", visible(app))
            self.assertIn("请先关闭安装程序", str(app.query_one("#details").body.render()))
            self.assertEqual(item.suggestion, hint)

    async def test_details_prioritize_advice_and_keep_literal_paths(self):
        actions = sample_actions()
        actions[0].path = "C:\\[bold]\\Cache\\" + "deep/" * 60
        actions[0].suggestion = "退出应用后再清理"
        async with session(actions=actions) as (app, pilot):
            details = app.query_one("#details")
            text = str(details.body.render())
            self.assertIn("[bold]", text)
            self.assertLess(text.index(actions[0].suggestion), text.index(actions[0].path))
            self.assertTrue(details.can_focus)
            details.scroll_end(animate=False)
            await pilot.pause()
            self.assertGreater(details.scroll_y, 0)
            await pilot.press("down")
            self.assertEqual(details.scroll_y, 0)


    async def test_windows_footer_cannot_wrap_the_last_console_row(self):
        async with session(lang="zh") as (app, pilot):
            footer = visible(app).splitlines()[-1]
            if WINDOWS:
                self.assertIn("1-4", footer)
                self.assertNotIn("1–4", footer)
                self.assertNotIn("清理…", footer)
            else:
                self.assertIn("1–4", footer)


class ConfirmationTests(unittest.IsolatedAsyncioTestCase):
    async def test_quitting_as_a_sheet_opens_does_not_touch_unmounted_controls(self):
        for sheet in ("review", "receipt"):
            with self.subTest(sheet=sheet), patch("tui.app.Cleaner.execute") as execute:
                async with session() as (app, pilot):
                    if sheet == "review":
                        app.action_select_safe()
                        app.action_execute_real()
                    else:
                        stats = dict(success=1, failed=0, skipped=0)
                        app._execution_finished("plan.json", "audit.jsonl", stats, [0], True)
                        app.action_receipt()
                    app.action_quit()
                execute.assert_not_called()

    async def test_review_names_effects_and_cancel_before_any_write(self):
        async with session() as (app, pilot):
            await pilot.press("space", "down", "space", "ctrl+x")
            self.assertIsInstance(app.screen, ConfirmExecuteScreen)
            self.assertEqual(app.focused.id, "cancel")
            screen = visible(app)
            for token in ("Chrome", "pip", "回收站", "撤销", "1.66 GiB"):
                self.assertIn(token, screen)
            await pilot.click("#review", offset=(2, 2))
            self.assertIn("echo sample", visible(app))
            await pilot.press("n", "r", "x", "ctrl+x", "escape")
            await pilot.pause()
            self.assertFalse(isinstance(app.screen, ConfirmExecuteScreen))
            self.assertEqual(app.state.selected, {0, 1})
            self.assertFalse(app._busy)
            self.assertFalse(list(Path(os.environ["TIDYC_OUTPUT_DIR"]).glob("plans/*")))

    async def test_review_separates_a_shortened_name_from_the_amount(self):
        item = CleanupAction("Cache-" * 10, "C:/Sample/cache", 2680, risk="safe",
                             action="shell_cmd", cmd="echo sample")
        async with session(size=(36, 22), lang="en", actions=[item]) as (app, pilot):
            self.assertNotIn("safe risk", visible(app))
            await pilot.press("a", "ctrl+x")
            self.assertRegex(app.screen.query_one("#review").render_line(1).text, r"… +2\.62 GiB")

    async def test_long_review_only_formats_visible_rows_and_tracks_the_scope(self):
        from tui.i18n import action_text

        items = [CleanupAction(f"Cache {i}", f"C:/Sample/{i}", 5, risk="safe",
                               action="shell_cmd", cmd=f"echo sample-{i}") for i in range(350)]
        async with session(actions=items) as (app, pilot):
            await pilot.press("a")
            with patch("tui.dialogs.action_text", wraps=action_text) as render_name:
                await pilot.press("ctrl+x")
                review = app.screen.query_one("#review")
                self.assertEqual(review.row_count, len(items))
                self.assertLess(render_name.call_count, 100)
            self.assertEqual(app.focused.id, "cancel")
            await pilot.click("#review", offset=(2, 2))
            self.assertEqual(review.cursor_row, 1)
            before = review.render_line(3)
            await pilot.hover("#review", offset=(2, 3))
            self.assertNotEqual(list(before), list(review.render_line(3)))
            self.assertEqual(review.cursor_row, 1)
            self.assertIn("sample-1", visible(app))
            review.scroll_to(y=70, animate=False)
            await pilot.pause()
            self.assertEqual(review.cursor_row, 70)
            self.assertIn("sample-70", visible(app))
            await pilot.press("end")
            self.assertEqual(review.cursor_row, 349)
            self.assertIn("Cache 349", visible(app))
            self.assertIn("sample-349", visible(app))
            await pilot.resize_terminal(32, 16)
            await pilot.pause()
            self.assertIn("Cache 349", visible(app))
            self.assertIn("sample-349", visible(app))
            await pilot.press("pageup")
            self.assertLess(review.cursor_row, 349)
            self.assertIn(f"sample-{review.cursor_row}", visible(app))
            await pilot.press("home", "down", "down", "up")
            self.assertEqual(review.cursor_row, 1)
            self.assertIn("sample-1", visible(app))
            await pilot.press("escape")
            self.assertEqual(len(app.state.selected), 350)
            self.assertFalse(app.state.last_plan_file)

    async def test_cancel_from_button_returns_to_reviewed_row_and_space_is_safe(self):
        async with session() as (app, pilot):
            await pilot.click("#actions", offset=(1, 2))
            await pilot.click("#btn_exec")
            await pilot.press("escape")
            await pilot.pause()
            self.assertEqual(app.focused.id, "actions")
            self.assertEqual(app.focused.cursor_row, 1)
            await pilot.press("space")
            self.assertFalse(app.state.selected)
            self.assertNotIsInstance(app.screen, ConfirmExecuteScreen)

    async def test_short_review_keeps_both_choices_in_view_and_enter_cancels(self):
        async with session(size=(32, 16), lang="en", actions=sample_actions() * 20) as (app, pilot):
            await pilot.press("a", "ctrl+x")
            for token in ("Cancel", "Clean", "20"):
                self.assertIn(token, visible(app))
            self.assertNotIn("Recycle Bin", visible(app))
            await pilot.press("enter")
            self.assertFalse(isinstance(app.screen, ConfirmExecuteScreen))
            self.assertEqual(len(app.state.selected), 20)

    async def test_focused_decisions_never_underline_their_padding(self):
        async with session() as (app, pilot):
            app.state.select(0)
            app.action_execute_real()
            await pilot.pause()
            for name in ("cancel", "execute"):
                button = app.screen.query_one("#" + name, Button)
                button.focus()
                await pilot.pause()
                self.assertIn(button.styles.border_top[0], ("", "none"))
                self.assertIn(button.styles.border_bottom[0], ("", "none"))
                for y in range(button.size.height):
                    for segment in button.render_line(y):
                        self.assertFalse(
                            bool(segment.style and segment.style.underline),
                            (name, y, segment.text),
                        )

    async def test_decision_buttons_stay_put_from_the_first_frame(self):
        for size in ((36, 22), (120, 38)):
            with self.subTest(size=size):
                async with session(size=size, reduced=False) as (app, pilot):
                    await pilot.press("space")
                    display = app._display
                    frames = []

                    def capture(screen, update):
                        if update is not None and isinstance(screen, ConfirmExecuteScreen):
                            regions = tuple(button.region for button in screen.query(Button))
                            frames.append((regions, getattr(screen.focused, "id", None)))
                        return display(screen, update)

                    with patch.object(app, "_display", side_effect=capture):
                        await pilot.press("ctrl+x")
                        await pilot.pause()
                    final = tuple(button.region for button in app.screen.query(Button))
                    self.assertEqual(len(final), 2)
                    self.assertEqual(set(frames), {(final, "cancel")})
                    self.assertEqual(app.focused.id, "cancel")
                    await pilot.press("escape")

    async def test_dialog_stays_centered_and_names_visible_across_resizes(self):
        async with session(lang="en", reduced=False) as (app, pilot):
            await pilot.press("space", "down", "space", "ctrl+x")
            for w, h in [(108, 32), (32, 16), (160, 45)]:
                await pilot.resize_terminal(w, h)
                await pilot.pause()
                region = app.screen.query_one("#dialog").region
                self.assertLessEqual(abs(region.x + region.right - w), 1)
                self.assertLessEqual(abs(region.y + region.bottom - h), 1)
                self.assertIn("Chrome", visible(app))
                self.assertIn("Cancel", visible(app))
            await pilot.press("escape")

    async def test_real_success_shows_measured_free_space_instead_of_the_estimate(self):
        async with session() as (app, pilot):
            await pilot.press("a", "ctrl+x")
            # Exercise Cleaner, plan and audit. Replace only external effects.
            with patch("core.safety.run_shell_cmd", return_value=(0, "ok")), patch(
                "tui.app.get_c_drive_free_mb", side_effect=[51200, 51196]
            ):
                await pilot.click("#execute")
                await app.workers.wait_for_complete()
                await pilot.pause()
            self.assertIn("-4.0 MiB", visible(app))
            self.assertEqual(len(app.state.actions), 2)
            self.assertFalse(app.state.selected)
            await pilot.press("f2")
            self.assertIn("-4.0 MiB", visible(app))

    async def test_changed_selection_cannot_execute_a_different_plan(self):
        # The replacement is a real, harmless nonexistent path. No tool commands.
        actions = [CleanupAction(n, "C:/Sample/" + n, 3, risk="low") for n in ("A", "B")]
        async with session(actions=actions) as (app, pilot):
            await pilot.press("space", "ctrl+x")
            app.state.selected = {1}
            with patch("tui.app.Cleaner.execute", return_value=dict(success=1, failed=0, skipped=0)):
                await pilot.click("#execute")
                await app.workers.wait_for_complete()
            self.assertFalse(app.state.last_plan_file)
            self.assertFalse(app._busy)

    async def test_receipt_placeholder_occupies_the_same_space_until_a_log_exists(self):
        async with session(size=(32, 16), lang="en") as (app, pilot):
            record = app.query_one("#receipt")
            self.assertTrue(record.disabled)
            self.assertIn("No log", visible(app))
            self.assertIn("Tick a box to preview", visible(app))
            area = record.region
            await pilot.press("f2")
            self.assertFalse(app.state.last_plan_file)
            await pilot.press("space", "x")
            await app.workers.wait_for_complete()
            await pilot.pause()
            self.assertFalse(record.disabled)
            self.assertEqual(record.region, area)
            self.assertIn("Log", visible(app))
            await pilot.press("l")
            self.assertIn("记录", visible(app))

    async def test_preview_receipt_explains_safety_and_keeps_paths_accessible(self):
        async with session() as (app, pilot):
            await pilot.press("space", "x")
            await app.workers.wait_for_complete()
            await pilot.pause()
            self.assertIn("未删除", visible(app))
            self.assertEqual(app.state.selected, {0})
            self.assertTrue(Path(app.state.last_plan_file).is_file())
            self.assertTrue(Path(app.state.last_audit_file).is_file())
            await pilot.click("#receipt")
            # The click drains the previous screen's queue. Wait for the new sheet too.
            await pilot.pause()
            self.assertIn("tui-plan-", visible(app))
            self.assertIn("tui-audit-", visible(app))
            await pilot.press("escape", "space")
            self.assertFalse(app.state.selected)
            self.assertTrue(app.query_one("#btn_exec").disabled)
            self.assertNotIn("预演完成", visible(app))

    async def test_previous_preview_is_available_but_does_not_mask_scan_error(self):
        async with session() as (app, pilot):
            await pilot.press("space", "x")
            await app.workers.wait_for_complete()
            app._apply_results(ScanResult(scan_error="Access denied"), [])
            await pilot.pause()
            self.assertIn("Access denied", visible(app))
            self.assertNotIn("预演完成", visible(app))
            self.assertIn("重新扫描", str(app.query_one("#tip").render()))
            await pilot.press("f2")
            self.assertIn("上次预演", visible(app))

    async def test_last_row_removed_explains_retained_files_and_offers_rescan(self):
        async with session(actions=sample_actions()[:1]) as (app, pilot):
            await pilot.press("space")
            result = dict(success=1, failed=0, skipped=0, changed_files=3, free_delta_mb=32,
                          completed_paths=["C:/Sample/Cache"])
            app._execution_finished("plan.json", "audit.jsonl", result, [0], False)
            await pilot.pause()
            self.assertIn("保留 3", visible(app))
            self.assertNotIn("50 GiB", visible(app))
            self.assertNotIn("Ctrl+X", visible(app))
            self.assertEqual(app.focused.id, "btn_rescan")
            await pilot.press("f2")
            self.assertIn("+32.0 MiB", visible(app))
            await pilot.press("escape")
            self.assertEqual(app.focused.id, "btn_rescan")

    async def test_failed_preflight_and_interrupted_audit_preserve_the_business_result(self):
        async with session() as (app, pilot):
            with patch("tui.app.write_plan", side_effect=PermissionError("read only")):
                await pilot.press("space", "x")
                await app.workers.wait_for_complete()
            self.assertFalse(app._busy)
            self.assertIn("未执行", visible(app))
            self.assertIn("权限", str(app.query_one("#tip").render()))
            self.assertEqual(app.state.selected, {0})
            completed = dict(success=1, failed=0, skipped=0, completed_paths=["C:/Sample/Cache"])
            with patch("tui.app.Cleaner.execute", return_value=completed), patch(
                "core.audit.record_outcome", return_value="write failed"
            ), patch("tui.app.get_c_drive_free_mb", side_effect=[512, 520]):
                await pilot.press("ctrl+x")
                await pilot.click("#execute")
                await app.workers.wait_for_complete()
                await pilot.pause()
            self.assertFalse(app.state.selected)
            self.assertEqual(app.query_one("#actions").row_count, 2)
            self.assertIn("审计中断", visible(app))
            self.assertFalse(app.state.last_audit_file)
            await pilot.click("#receipt")
            await pilot.pause()
            self.assertIn("+8.0 MiB", visible(app))
            self.assertIn("write failed", visible(app))


class OtherViewTests(unittest.IsolatedAsyncioTestCase):
    async def test_number_keys_switch_pages_and_help_tracks_the_current_task(self):
        async with session(lang="en") as (app, pilot):
            await pilot.press("space")
            for key, name in [("2", "large"), ("3", "history"), ("4", "doctor")]:
                await pilot.press(key)
                self.assertEqual(app.query_one(TabbedContent).active, name + "-tab")
                self.assertNotIn("Select", visible(app).splitlines()[-1])
                await pilot.press("n", "x", "ctrl+x")
                self.assertTrue(app.state.selected)
                self.assertFalse(app.state.last_plan_file)
            await pilot.press("1", "down", "space")
            self.assertEqual(app.state.selected, {0, 1})

    async def test_file_list_shows_windows_names_and_inspectable_path_on_a_narrow_screen(self):
        path = r"C:\Downloads\[private]\disk.vhdx"
        sample = dict(path=path, size_bytes=2**30, modified=1, kind="虚拟磁盘", advice="请先核对用途")
        report = LargeReport(Coverage(inspected=593, denied=4), 1, [sample])
        async with session(size=(36, 22)) as (app, pilot):
            app.query_one(TabbedContent).active = "large-tab"
            await pilot.pause()
            self.assertIn("只读", visible(app))
            with patch("tui.app.scan_large", return_value=report):
                await pilot.click("#large-start")
                await app.workers.wait_for_complete()
                await pilot.pause()
            table = app.query_one("#large-results")
            self.assertEqual(table.max_scroll_x, 0)
            self.assertIn("disk.vhdx", table.render_line(1).text)
            self.assertIn("1 GiB", visible(app))
            self.assertEqual(app.focused.id, "large-results")
            self.assertIn("请先核对", visible(app))
            self.assertIn(path, str(app.query_one("#large-details").body.render()))
            self.assertIn("4", visible(app))

    async def test_escape_cancels_read_only_scan_and_late_progress_cannot_overwrite_result(self):
        def wait_for_cancel(root, cancel, progress):
            progress(11, "C:/checking")
            return LargeReport(Coverage(inspected=11, cancelled=cancel.wait(3)))

        async with session() as (app, pilot):
            app.query_one(TabbedContent).active = "large-tab"
            await pilot.pause()
            with patch("tui.app.scan_large", side_effect=wait_for_cancel):
                await pilot.click("#large-start")
                await pilot.press("escape")
                await app.workers.wait_for_complete()
                await pilot.pause()
            self.assertIn("已取消", visible(app))
            self.assertTrue(app.query_one("#large-cancel").disabled)
            self.assertFalse(app.query_one("#large-start").disabled)
            self.assertNotIn("C:/checking", visible(app))

    async def test_doctor_puts_recommendations_before_machine_data_and_escapes_values(self):
        report = DoctorReport(70, "内存明显不足", "", {"machine": {"model": "[ABC]"}},
                              [DoctorFinding("high", "内存不足", "[RAM] 8 GB", "关闭闲置程序")])
        async with session(size=(80, 24)) as (app, pilot):
            app.query_one(TabbedContent).active = "doctor-tab"
            app._apply_doctor_report(report)
            await pilot.pause()
            self.assertEqual(app.focused.id, "doctor-findings")
            self.assertIn("关闭闲置程序", visible(app))
            text = str(app.query_one("#doctor-details").body.render())
            self.assertIn("[ABC]", text)
            self.assertIn("[RAM]", text)
            self.assertEqual(app.query_one("#doctor-findings").max_scroll_x, 0)

    async def test_history_keeps_both_deltas_and_graph_visible_in_two_lines(self):
        points = [dict(timestamp=f"2026-12-{n+1:02d}T08:15:00+00:00",
                       free_gib=200 - n, used_gib=80 + n) for n in range(28)]
        report = dict(trend=points, changes=[], unmatched=0, invalid=0,
                      used_delta_gib=27, free_delta_gib=-27, daily_gib=1)
        async with session(size=(78, 16), lang="en") as (app, pilot):
            await pilot.press("3")
            app._history_ready(app._history_seq, report, "")
            await pilot.pause()
            for w, h in ((78, 16), (80, 17), (32, 16), (48, 16), (108, 32)):
                await pilot.resize_terminal(w, h)
                await pilot.pause()
                status = app.query_one("#history-status")
                lines = visible(app).splitlines()[status.region.y:status.region.y + 2]
                for amount in ("+27.00", "-27.00", "GiB"):
                    self.assertIn(amount, lines[0], (w, h))
                self.assertIn("▁", lines[1])
                self.assertIn("█", lines[1])
                if w >= 78:
                    self.assertIn("GiB/day", lines[0])

    async def test_history_shows_both_tables_and_complete_dates_at_breakpoints(self):
        async with session(size=(32, 16), lang="en") as (app, pilot):
            points = [dict(timestamp=f"2026-12-{n + 1:02d}T08:15:00+00:00",
                           free_gib=40-n, used_gib=80+n) for n in range(12)]
            items = [dict(path=f"C:/Sample/Cache{n}", before_mib=8, after_mib=24,
                          delta_mib=16) for n in range(6)]
            report = dict(trend=points, changes=items, unmatched=0, invalid=0,
                          used_delta_gib=11, free_delta_gib=-11, daily_gib=1)
            await pilot.press("3")
            app._history_ready(app._history_seq, report, "")
            folders = app.query_one("#history-growth")
            folders.focus()
            folders.move_cursor(row=4, animate=False)
            await pilot.pause()
            for w, h in ((32, 16), (36, 20), (50, 20), (78, 16), (80, 23), (110, 32)):
                await pilot.resize_terminal(w, h)
                await pilot.pause()
                self.assertEqual(app.query_one("#history-tab").max_scroll_y, 0, (w, h))
                screen = visible(app)
                self.assertEqual(folders.cursor_row, 4, (w, h))
                self.assertIn("Cache4", screen, (w, h))
                self.assertIn("Cache4", str(app.query_one("#history-note").body.render()))
                self.assertIn("12-12", screen, (w, h))
                self.assertNotIn("12-12 0 ", screen, (w, h))
                if w >= 36:
                    self.assertIn("08:15", screen, (w, h))
                for name in ("history-data", "history-growth"):
                    self.assertEqual(app.query_one("#" + name).max_scroll_x, 0, (w, h))

    async def test_history_separates_empty_loading_error_and_growth(self):
        async with session(size=(38, 23), lang="en") as (app, pilot):
            app.query_one(TabbedContent).active = "history-tab"
            await pilot.pause()
            self.assertIn("Capture", visible(app))
            self.assertFalse(app.query_one("#history-growth").display)
            app._history_ready(app._history_seq, None, "denied")
            await pilot.pause()
            self.assertIn("denied", visible(app))
            changes = [dict(path=r"C:\very\long\[abc]\path\Cache", before_mib=8, after_mib=24,
                            delta_mib=16)]
            points = [dict(timestamp=f"2026-12-2{n}T08:00:00+00:00", free_gib=20-n, used_gib=80+n)
                      for n in range(3)]
            data = dict(trend=points, changes=changes, unmatched=0, invalid=0, used_delta_gib=2,
                        free_delta_gib=-2, daily_gib=1)
            gate = Event()
            with patch("tui.app.history.growth", side_effect=lambda _: gate.wait(4) and data):
                try:
                    await pilot.click("#history-month")
                    await pilot.pause()
                    self.assertIn("Loading", visible(app))
                    self.assertNotIn("denied", visible(app))
                finally:
                    gate.set()
                await app.workers.wait_for_complete()
                await pilot.pause()
            self.assertIn("Cache", visible(app))
            self.assertIn("+16", visible(app))
            self.assertIn("Used +2.00", visible(app))
            for name in ("history-data", "history-growth"):
                self.assertEqual(app.query_one("#" + name).max_scroll_x, 0, name)


if __name__ == "__main__":
    unittest.main()
