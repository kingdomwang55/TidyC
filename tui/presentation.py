"""Shared presentation primitives for the terminal views."""
from __future__ import annotations

from rich.text import Text
from textual.containers import VerticalScroll
from textual.geometry import Size
from textual.widgets import DataTable, Static

from tui.i18n import action_text


def space(mib: float) -> str:
    """Format binary units without rounding a small non-empty item down to zero."""
    if 0 < mib < 1:
        return f"{max(1, round(mib * 1024))} KiB"
    unit, number = "MiB", mib
    for larger in ("GiB", "TiB", "PiB"):
        if number < 1024:
            break
        number /= 1024
        unit = larger
    digits = 2 if number < 10 else 1 if number < 100 else 0
    value = f"{number:.{digits}f}"
    return f"{value.rstrip('0').rstrip('.') if digits else value} {unit}"


class ActionName:
    """Only format visible names, including after a language switch."""

    __slots__ = ("app", "action")

    def __init__(self, app, action):
        self.app, self.action = app, action

    def __rich_console__(self, console, options):
        name, _ = action_text(self.action, self.app.lang)
        yield Text(name, overflow="ellipsis", no_wrap=True)


class SnapshotTime:
    """Keep the date or time whole when a terminal is resized by one cell."""

    def __init__(self, timestamp):
        self.stamp = timestamp[:19].replace("T", " ")

    def __rich_console__(self, console, options):
        width = options.max_width
        if width >= 19:
            yield Text(self.stamp)
        elif width >= 11:
            yield Text(self.stamp[5:16])
        else:
            yield Text(self.stamp[5:10])


class LevelLabel:
    """Resolve the ink when rendered, so switching themes keeps the row and cursor."""

    __slots__ = ("app", "code")

    _palette = {
        "safe": ("#83DDB6", "#0B583A"),
        "low": ("#A7D1FF", "#0D497A"),
        "medium": ("#FFD18C", "#703C00"),
        "high": ("#FFA5A5", "#90152C"),
    }

    def __init__(self, app, code):
        self.app, self.code = app, code

    def __rich_console__(self, console, options):
        yield self.as_text()

    def as_text(self):
        theme = getattr(self.app, "current_theme", None)
        dark = theme.dark if theme else getattr(self.app, "dark", True)
        key = {"info": "safe", "critical": "high"}.get(self.code, self.code)
        colors = self._palette.get(key, ("", ""))
        return Text(self.app.label(self.code), style=colors[0 if dark else 1])


class Details(VerticalScroll):
    """Allow keyboard scrolling, including when the terminal is very short."""

    def __init__(self, content="", **kwargs):
        self.body = Static(content)
        super().__init__(self.body, **kwargs)

    def update(self, content):
        self.body.update(content)
        self.scroll_home(animate=False)


class FitTable(DataTable):
    """A single flexible column keeps identifiers and quantities in view."""

    def __init__(self, widths, **kwargs):
        super().__init__(cursor_type="row", **kwargs)
        self.widths = widths

    def _widths(self, available):
        fixed = sum(self.widths) + 2 * self.cell_padding * len(self.widths)
        # Reserve one scrollbar gutter even with a short list. Loading a longer
        # result should not move a checkbox or cover a value.
        flexible = max(1, available - fixed - self.styles.scrollbar_size_vertical)
        return [width or flexible for width in self.widths]

    def set_columns(self, labels):
        if self.columns:
            # Changing language affects labels and lazy cells, not row data.
            for column, label in zip(self.ordered_columns, labels):
                column.label = Text(label, overflow="ellipsis")
            self.notify_style_update()
            return
        for label, width in zip(labels, self._widths(self.size.width)):
            self.add_column(Text(label, overflow="ellipsis"), width=width)

    def on_resize(self, event):
        if not self.columns:
            return
        widths = self._widths(event.size.width)
        for column, width in zip(self.ordered_columns, widths):
            column.width = width
        self.virtual_size = Size(sum(widths) + 2 * self.cell_padding * len(widths),
                                 self.virtual_size.height)
        self.refresh()
