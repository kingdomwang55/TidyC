"""Real-terminal compatibility, kept separate from headless UI tests."""
from __future__ import annotations

import os
import sys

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
