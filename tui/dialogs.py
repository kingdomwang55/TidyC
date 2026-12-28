"""Bounded, keyboard-accessible review and result sheets."""
from __future__ import annotations

from rich.segment import Segment
from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.geometry import Size
from textual.reactive import reactive
from textual.screen import ModalScreen
from textual.scroll_view import ScrollView
from textual.strip import Strip
from textual.widgets import Button, Static

from core.policy import effective_risk
from tui.i18n import action_text
from tui.motion import Control, SETTLE, settle
from tui.presentation import Details, LevelLabel, space


class Sheet(ModalScreen[bool]):
    """Keep the decision buttons visible, even with long content."""

    BINDINGS = [Binding("escape", "cancel", "Cancel")]
    AUTO_FOCUS = "#cancel, #back"
    closing = False

    def _panel(self, **kwargs):
        # The first paint can precede Resize. Set the geometry before mounting
        # so the two decisions never slide under a waiting pointer.
        panel = Vertical(classes="sheet", **kwargs)
        self._fit(panel, self.app.size)
        return panel

    def _fit(self, panel, size):
        tight = size.height < 21 or size.width < 48
        self.set_class(tight, "tight")
        panel.styles.height = self.sheet_height(tight)

    def on_resize(self, event):
        if not self.app._tidyc_shutting_down:
            self._fit(self.query_one(".sheet"), event.size)

    def sheet_height(self, tight):
        return 21

    def on_mount(self):
        # Quit may be queued in the same input batch as opening this sheet.
        if self.app._tidyc_shutting_down:
            return
        self.set_focus(self.query_one(self.AUTO_FOCUS, Button), scroll_visible=False)
        settle(self.query_one(".sheet"), SETTLE)

    def action_cancel(self):
        self._close(False)

    def _close(self, confirmed):
        if not self.closing:
            self.closing = True
            self.dismiss(confirmed)

    def on_button_pressed(self, event: Button.Pressed):
        event.stop()
        self._close(event.button.id == "execute")


class ReviewList(ScrollView, can_focus=True):
    """Inspect the selected actions directly, without building a second table."""

    COMPONENT_CLASSES = {"review--header", "review--cursor", "review--hover"}
    hover_line = reactive(-1)
    header_height = 1

    def __init__(self, items, show_scope):
        super().__init__(id="review")
        self.items = items
        self.row_count = len(items)
        self.cursor_row = 0
        self.show_scope = show_scope

    def on_mount(self):
        self.virtual_size = Size(1, self.row_count + self.header_height)

    @property
    def page_rows(self):
        return max(1, self.size.height - self.header_height)

    def _select(self, row):
        row = min(self.row_count - 1, max(0, row))
        if row != self.cursor_row:
            self.cursor_row = row
            self.show_scope(row)
            self.refresh()

    def _reveal_cursor(self):
        top = self.scroll_offset.y
        target = min(self.cursor_row, max(top, self.cursor_row - self.page_rows + 1))
        if target != top:
            self.scroll_to(y=target, animate=False)

    def on_resize(self):
        self._reveal_cursor()

    def watch_scroll_y(self, old_value, new_value):
        super().watch_scroll_y(old_value, new_value)
        # A wheel or scrollbar drag should never leave the command or path
        # below the list referring to a row which is no longer visible.
        top = round(new_value)
        self._select(max(top, min(self.cursor_row, top + self.page_rows - 1)))

    def on_key(self, event):
        targets = {"home": 0, "end": self.row_count - 1, "up": self.cursor_row - 1,
                   "down": self.cursor_row + 1, "pageup": self.cursor_row - self.page_rows,
                   "pagedown": self.cursor_row + self.page_rows}
        if event.key in targets:
            event.prevent_default()
            event.stop()
            self._select(targets[event.key])
            self._reveal_cursor()

    def on_mouse_move(self, event):
        self.hover_line = event.y

    def on_leave(self):
        self.hover_line = -1

    def on_click(self, event):
        row = event.y - self.header_height + self.scroll_offset.y
        if event.button == 1 and event.y >= self.header_height and 0 <= row < self.row_count:
            self._select(row)

    def render_line(self, y):
        width = self.scrollable_content_region.width
        row = y + self.scroll_offset.y - self.header_height
        style = self.rich_style
        if y == 0:
            name, amount, risk = self.app.t(("待清理项目", "大小", "风险"), ("Item", "Size", "Risk"))
            style += self.get_component_rich_style("review--header")
            level = Text(risk)
        elif 0 <= row < self.row_count:
            item = self.items[row]
            name, _ = action_text(item, self.app.lang)
            amount = space(item.size_mb)
            risk = effective_risk(item)
            if row == self.cursor_row:
                style += self.get_component_rich_style("review--cursor")
                level = Text(self.app.label(risk))
            else:
                if self.hover_line == y:
                    style += self.get_component_rich_style("review--hover")
                level = LevelLabel(self.app, risk).as_text()
        else:
            return Strip.blank(width, style)
        label = Text(" " + name.replace("\n", " "))
        label.truncate(max(1, width - 17), overflow="ellipsis", pad=True)
        size = Text(amount)
        size.align("right", 8)
        level.truncate(6, pad=True)
        ink = style + self.app.console.get_style(level.style)
        return Strip([Segment(label.plain + " " + size.plain + "  ", style),
                      Segment(level.plain, ink)]).crop(0, width)


class ConfirmExecuteScreen(Sheet):
    def __init__(self, selected):
        super().__init__()
        self.selected = selected

    def compose(self) -> ComposeResult:
        t = self.app.t
        commands = sum(a.action == "shell_cmd" for a in self.selected)
        size = space(sum(a.size_mb for a in self.selected))
        count = len(self.selected)
        warnings = []
        if commands < count:
            warnings.append(t("文件移入回收站，空间可能不会立即释放。",
                              "Files go to the Recycle Bin. Free space may not change."))
        if commands:
            warnings.append(t(f"{commands} 条工具命令可能无法撤销。",
                              f"{commands} tool {'command' if commands == 1 else 'commands'} may be irreversible."))
        self.mixed = len(warnings) == 2
        with self._panel(id="dialog"):
            yield Static(t(f"清理 {count} 项？  约 {size}",
                           f"Clean {count} {'item' if count == 1 else 'items'}?  ~{size}"), classes="sheet-title")
            scope = Details(self._scope_text(0), id="scope")
            yield ReviewList(self.selected, lambda index: scope.update(self._scope_text(index)))
            yield scope
            yield Static("\n".join(warnings), id="consequence")
            with Horizontal(id="dialog-buttons", classes="decisions"):
                yield Control(t("取消", "Cancel"), id="cancel")
                yield Control(t("确认清理", "Clean"), id="execute", variant="error")

    def sheet_height(self, tight):
        # Budget for the title, scope, warnings and buttons. The table takes
        # the rest and scrolls under a fixed header on shorter screens.
        overhead = (14 if self.mixed else 11) if tight else (18 if self.mixed else 16)
        return overhead + min(6, len(self.selected))

    def _scope_text(self, index):
        item = self.selected[index]
        target = item.cmd if item.action == "shell_cmd" else item.path
        return Text(f"{self.app.label(item.action)}  {target}")


class ReceiptScreen(Sheet):
    def __init__(self, title, content):
        super().__init__()
        self.title_text, self.content = title, content

    def compose(self) -> ComposeResult:
        with self._panel():
            yield Static(self.title_text, classes="sheet-title")
            yield Details(self.content, id="receipt-body")
            yield Control(self.app.t("返回列表", "Back to list"), id="back")
