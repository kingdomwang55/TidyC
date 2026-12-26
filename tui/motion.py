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
from textual.widgets import Button, DataTable, Static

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

    def press(self):
        if not self.disabled and self.display:
            settle(self, start=0.66)
        return super().press()


class Activity(Static):
    """A fixed-width indicator shared by all pending tasks."""

    def on_mount(self):
        self._tick = self.set_interval(0.12, self.advance, pause=True)
        self.frame = 0

    def advance(self):
        frames = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
        self.frame = (self.frame + 1) % len(frames)
        paint(self, frames[self.frame])

    def show_state(self, busy, symbol):
        if busy and self.app.animation_level == "full":
            self.advance()
            self._tick.resume()
        else:
            self._tick.pause()
            paint(self, "…" if busy else symbol)


class ActionTable(DataTable):
    """Paint the fixed selection column without invalidating all DataTable rows.

    Each action occupies one terminal line. The original segment style carries
    Textual's hit-test metadata, so clicks still reach the right cell.
    """

    emphasis = reactive(0.0, repaint=False)

    def __init__(self, state, **kwargs):
        super().__init__(fixed_columns=1, **kwargs)
        self.selection_state = state
        self._marked = set()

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
        if y < self.header_height or not (checked or strength):
            return line
        parts = list(line)
        for i, part in enumerate(parts):
            if "□" in part.text:
                style = part.style or Style()
                if strength and style.color and style.bgcolor:
                    ink = Color.from_rich_color(style.color)
                    paper = Color.from_rich_color(style.bgcolor)
                    style += Style(color=ink.blend(paper, strength * 0.32).rich_color)
                if checked:
                    style += Style(bold=True)
                parts[i] = Segment(part.text.replace("□", "✓" if checked else "□", 1), style)
                break
        return Strip(parts, line.cell_length)
