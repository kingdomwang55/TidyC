"""Real-terminal compatibility, kept separate from headless UI tests."""
from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from ctypes import byref
from functools import lru_cache

WINDOWS = sys.platform == "win32"

# NSimSun (the default Simplified Chinese conhost font) has no U+2630,
# U+2713 or Braille spinner glyphs. These replacements are also present in
# Consolas, Lucida Console, Microsoft YaHei and Cascadia Mono.
MENU_ICON = "≡" if WINDOWS else "☰"
DONE_ICON = "√" if WINDOWS else "✓"
UNCHECKED_ICON = "□"
CHECKED_ICON = DONE_ICON
SPINNER_FRAMES = ("-", "\\", "|", "/") if WINDOWS else tuple("⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏")


def configure_terminal_environment() -> None:
    """Let Textual detect the modern Windows console before it creates Rich.

    Textual creates its Rich Console before WindowsDriver enables VT output.
    A fresh conhost can consequently be classified as a 256-color terminal
    even on Windows 10 builds which support 24-bit VT color. An explicit user
    choice always wins; non-Windows and older Windows consoles are unchanged.
    """
    if not WINDOWS or "TEXTUAL_COLOR_SYSTEM" in os.environ:
        return
    try:
        version = sys.getwindowsversion()
    except (AttributeError, OSError):
        return
    if version.major > 10 or (version.major == 10 and version.build >= 15063):
        os.environ["TEXTUAL_COLOR_SYSTEM"] = "truecolor"


@lru_cache(maxsize=1)
def _cursor_api():
    """Return the real console cursor API, not Textual's redirected streams."""
    if not WINDOWS:
        return None
    import ctypes
    import ctypes.wintypes as wintypes

    class ConsoleCursorInfo(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("visible", wintypes.BOOL)]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetStdHandle.argtypes = [wintypes.DWORD]
    kernel32.GetStdHandle.restype = wintypes.HANDLE
    kernel32.GetConsoleCursorInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(ConsoleCursorInfo)]
    kernel32.SetConsoleCursorInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(ConsoleCursorInfo)]
    handle = kernel32.GetStdHandle(-11)
    return kernel32, handle, ConsoleCursorInfo


def _read_windows_cursor():
    api = _cursor_api()
    if api is None:
        return None
    kernel32, handle, info_type = api
    info = info_type()
    if not kernel32.GetConsoleCursorInfo(handle, byref(info)):
        return None
    return kernel32, handle, info


def hide_windows_console_cursor() -> bool:
    """Hide the console caret and report whether the Windows API accepted it."""
    state = _read_windows_cursor()
    if state is None:
        return False
    kernel32, handle, info = state
    if not info.visible:
        return True
    info.visible = False
    return bool(kernel32.SetConsoleCursorInfo(handle, byref(info)))


@contextmanager
def preserve_windows_console_cursor():
    """Hide the TUI caret, then restore its original size and visibility."""
    state = _read_windows_cursor()
    hide_windows_console_cursor()
    try:
        yield
    finally:
        if state is not None:
            kernel32, handle, original = state
            kernel32.SetConsoleCursorInfo(handle, byref(original))
