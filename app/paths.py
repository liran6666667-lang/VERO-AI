"""Paths that work both from source checkout and from a frozen install."""

import os
import sys
import tempfile
from pathlib import Path


def app_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def user_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches"
    path = Path(base) / "VERO"
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return path
