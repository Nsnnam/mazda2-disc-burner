from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path
from typing import List


def _assets_dir() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "assets" / "fonts"
    return Path(__file__).resolve().parent / "assets" / "fonts"


def register_bundled_fonts() -> List[str]:
    """Register bundled Be Vietnam Pro TTF fonts privately for this Windows process."""
    loaded: List[str] = []
    if os.name != "nt":
        return loaded
    font_dir = _assets_dir()
    if not font_dir.exists():
        return loaded

    FR_PRIVATE = 0x10
    try:
        gdi32 = ctypes.windll.gdi32
        for ttf in sorted(font_dir.glob("*.ttf")):
            count = gdi32.AddFontResourceExW(str(ttf), FR_PRIVATE, 0)
            if count > 0:
                loaded.append(ttf.name)
    except Exception:
        pass
    return loaded


def choose_ui_font(root) -> str:
    """Return 'Be Vietnam Pro' if available after loading, else 'Segoe UI'."""
    import tkinter.font as tkfont

    register_bundled_fonts()
    try:
        families = set(tkfont.families(root))
        for candidate in ("Be Vietnam Pro", "Segoe UI Variable Text", "Segoe UI"):
            if candidate in families:
                return candidate
    except Exception:
        pass
    return "Segoe UI"
