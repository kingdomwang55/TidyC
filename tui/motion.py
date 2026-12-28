"""Motion for a cell-based terminal. Never interpolate layout or business values."""
from __future__ import annotations

import inspect
import os
import sys

from rich.segment import Segment
from rich.style import Style
from textual.color import Color
from textual.geometry import Region
from textual.reactive import reactive
from textual.strip import Strip
from textual.widgets import Button, Static

from tui.presentation import FitTable
from tui.terminal import CHECKED_ICON, SPINNER_FRAMES, UNCHECKED_ICON

# Older Textual releases don't expose the layout switch.
_PAINT = {"layout": False} if "layout" in inspect.signature(Static.update).parameters else {}


def paint(widget, content):
    """Update a fixed-size line without measuring the entire screen."""
    widget.update(content, **_PAINT)


FAST = 0.09
SETTLE = 0.15
EASE = "out_cubic"


def reduced_motion(config):
    if config.get("reduce_motion") or os.environ.get("TEXTUAL_ANIMATIONS") == "none":
        return True
    if sys.platform == "win32":
        import ctypes
        enabled = ctypes.c_int()
        try:
            ok = ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0)
        except (AttributeError, OSError):
            return True
        return not ok or not enabled.value
    return False


def settle(widget, duration=FAST, *, start=0.78):
    """Keep a running emphasis continuous when updates arrive close together."""
    if widget.app.animation_level != "full" or widget.styles.text_opacity < 1:
        return
    widget.styles.text_opacity = start
    widget.styles.animate("text_opacity", 1.0, duration=duration, easing=EASE)


class Control(Button):
    def on_mount(self):
        # The default active class swallows repeat clicks for 200 ms.
        self.active_effect_duration = 0

    def update_node_styles(self, animate=True):
        # Only hover transitions need interpolation. Enable/disable a control
        # in the same frame as its checkbox, including on rapid repeat input.
        super().update_node_styles(animate=animate and self.mouse_hover and not self.disabled)

    def press(self):
        if not self.disabled and self.display:
            settle(self, start=0.66)
        return super().press()

    def on_click(self, event):
        if event.button != 1:
            event.stop()
            event.prevent_default()

    def on_mouse_down(self, event):
        if event.button == 1 and not self.disabled:
            # A terminal may send a press without a preceding hover. Capture
            # the release even if it lands outside the cell or button.
            self.capture_mouse()
            self.styles.tint = Color(90, 152, 240, 0.32)

    def _release(self):
        if self.app.mouse_captured is self:
            self.release_mouse()
        self.styles.tint = None

    def on_mouse_move(self, event):
        if self.app.mouse_captured is self and not self.region.contains(event.screen_x, event.screen_y):
            self._release()

    def on_mouse_up(self):
        self._release()

    def on_blur(self):
        self._release()

    def on_leave(self):
        self._release()


class SelectionControl(Control):
    """Reuse Textual's style matches for the two idle states of a leaf button."""

    _idle_rules = None

    def notify_style_update(self):
        # An external change (e.g. theme or ancestor layout) invalidates both.
        self._idle_rules = None
        super().notify_style_update()

    def update_node_styles(self, animate=True):
        if not self.is_mounted or self.children or self.mouse_hover or self.has_focus:
            return super().update_node_styles(animate)
        # apply() calls notify_style_update itself. Restore only this local
        # cache, populated by the current stylesheet, after a successful match.
        cache = self._idle_rules or {}
        self.app.stylesheet.apply(self, cache=cache)
        self._idle_rules = cache


class ShortcutLine(Static):
    def on_click(self, event):
        if event.button != 1:
            event.stop()
            event.prevent_default()


class Activity(Static):
    """A fixed-width indicator shared by all pending tasks."""

    def on_mount(self):
        self._tick = self.set_interval(0.12, self.advance, pause=True)
        self.frame = 0

    def advance(self):
        frames = SPINNER_FRAMES
        self.frame = (self.frame + 1) % len(frames)
        paint(self, frames[self.frame])

    def show_state(self, busy, symbol):
        if busy and self.app.animation_level == "full":
            self.advance()
            self._tick.resume()
        else:
            self._tick.pause()
            paint(self, "…" if busy else symbol)


class ActionTable(FitTable):
    """Paint the fixed selection column without invalidating all DataTable rows.

    Each action occupies one terminal line. The original segment style carries
    Textual's hit-test metadata, so clicks still reach the right cell.
    """

    emphasis = reactive(0.0, repaint=False)

    def __init__(self, state, **kwargs):
        super().__init__((2, 0, 9, 6), **kwargs)
        self.selection_state = state
        self._marked = set()
        self._pressed_cell = None

    @staticmethod
    def _cell(event):
        meta = event.style.meta
        return meta.get("row", -1), meta.get("column", -1)

    def on_mouse_down(self, event):
        row, column = self._cell(event)
        if event.button == 1 and 0 <= row < self.row_count:
            self.capture_mouse()
            self._pressed_cell = row, column
            if column == 0:
                self._paint_marks((row,))

    def _release(self):
        if self.app.mouse_captured is self:
            self.release_mouse()
        cell, self._pressed_cell = self._pressed_cell, None
        if cell and cell[1] == 0:
            self._paint_marks((cell[0],))
        return cell

    def on_blur(self):
        self._release()

    def on_leave(self):
        self._release()

    def on_mouse_move(self, event):
        if self._pressed_cell and self._cell(event) != self._pressed_cell:
            self._release()

    def on_mouse_up(self, event):
        row, column = self._cell(event)
        if self._release() != (row, column) or event.button != 1 or row >= self.row_count:
            return
        if self.cursor_row != row:
            self.move_cursor(row=row, column=0, scroll=False)
        if column == 0:
            self.action_select_cursor()

    def on_click(self, event):
        # Textual emits Click for any two cells in the same table. Selection
        # is already handled on release, after checking both coordinates.
        if self._cell(event)[0] >= 0:
            event.prevent_default()
            event.stop()

    def refresh_marks(self, changed):
        first = self.scroll_offset.y
        visible = range(first, first + max(0, self.size.height - self.header_height))
        previous = self._marked
        self._marked = {row for row in visible if row in changed}
        self._paint_marks(previous | self._marked)
        if self._marked and self.app.animation_level == "full" and not self.emphasis:
            self.emphasis = 1.0
            self.animate("emphasis", 0.0, duration=FAST, easing=EASE)

    def _paint_marks(self, rows):
        for row in rows:
            y = row - self.scroll_offset.y + self.header_height
            if self.header_height <= y < self.size.height:
                self.refresh(Region(0, y, 3, 1))

    def watch_emphasis(self):
        self._paint_marks(self._marked)

    def render_line(self, y):
        line = super().render_line(y)
        index = y + self.scroll_offset.y - self.header_height
        checked = index in self.selection_state.selected
        strength = self.emphasis if index in self._marked else 0
        pressed = self._pressed_cell == (index, 0)
        if y < self.header_height or not (checked or strength or pressed):
            return line
        parts = list(line)
        for i, part in enumerate(parts):
            if UNCHECKED_ICON in part.text and part.style and part.style.meta.get("column") == 0:
                style = part.style
                if pressed:
                    style += Style(reverse=True)
                elif strength and style.color and style.bgcolor:
                    ink = Color.from_rich_color(style.color)
                    paper = Color.from_rich_color(style.bgcolor)
                    style += Style(color=ink.blend(paper, strength * 0.32).rich_color)
                if checked:
                    style += Style(bold=True)
                parts[i] = Segment(
                    part.text.replace(UNCHECKED_ICON, CHECKED_ICON if checked else UNCHECKED_ICON, 1),
                    style,
                )
                break
        return Strip(parts, line.cell_length)
