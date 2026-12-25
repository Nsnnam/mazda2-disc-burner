from __future__ import annotations

import datetime
import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Tuple

from media_tools import MediaItem

PROJECT_VERSION = "1.6.0"
PROJECT_EXT = ".m2proj"


def default_session_path() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".config")
    folder = base / "Mazda2DiscBurner"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "last_session.m2proj"


def save_project(
    path: Path,
    items: List[MediaItem],
    settings: Dict[str, Any],
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "app": "Mazda2DiscBurner",
        "version": PROJECT_VERSION,
        "saved_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "settings": settings,
        "items": [asdict(i) for i in items],
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_project(path: Path) -> Tuple[List[MediaItem], Dict[str, Any], List[str]]:
    """Load a .m2proj file. Returns (valid_items, settings, missing_paths)."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    settings = dict(raw.get("settings") or {})
    items: List[MediaItem] = []
    missing: List[str] = []

    for entry in raw.get("items") or []:
        fp = str(entry.get("path") or "")
        if not fp or not Path(fp).exists():
            if fp:
                missing.append(fp)
            continue
        items.append(
            MediaItem(
                path=fp,
                title=str(entry.get("title") or Path(fp).stem),
                artist=str(entry.get("artist") or ""),
                duration_sec=float(entry.get("duration_sec") or 0.0),
                size_bytes=int(entry.get("size_bytes") or Path(fp).stat().st_size),
                has_video=bool(entry.get("has_video", False)),
                codec=str(entry.get("codec") or ""),
                target_folder=str(entry.get("target_folder") or ""),
            )
        )
    return items, settings, missing
