"""Display preferences kept separate from project configuration."""
import locale
from .paths import user_data_root


def preferred():
    try:
        saved = (user_data_root(create=False) / "language.txt").read_text(encoding="utf-8").strip()
        if saved in ("zh", "en"):
            return saved
    except (OSError, UnicodeError):
        pass
    try:
        return "en" if (locale.getlocale()[0] or "").lower().startswith("en") else "zh"
    except ValueError:
        return "zh"


def remember(lang):
    (user_data_root() / "language.txt").write_text(lang, encoding="utf-8")
