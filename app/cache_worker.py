"""Non-blocking cache scan and safe cleanup workers for the settings view."""

from __future__ import annotations

from PySide6.QtCore import QThread, Signal

from .paths import user_dir
from .video_cache import VideoCache


class CacheScanWorker(QThread):
    scanned = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cache = VideoCache()

    def run(self):
        self.scanned.emit(self.cache.usage())


class CacheCleanWorker(QThread):
    cleaned = Signal(object)

    def __init__(self, protected=(), parent=None):
        super().__init__(parent)
        self.cache = VideoCache()
        self._protected = tuple(protected)

    def run(self):
        logs = user_dir() / "logs"
        released_logs = 0
        if logs.is_dir():
            for path in logs.glob("*.log"):
                try:
                    released_logs += path.stat().st_size
                    path.unlink()
                except OSError:
                    pass
        startup = user_dir() / "startup-error.log"
        try:
            released_logs += startup.stat().st_size
            startup.unlink()
        except OSError:
            pass
        result = self.cache.clean(self._protected)
        self.cleaned.emit({
            "released": result.released + released_logs,
            "remaining": result.remaining,
            "skipped": result.skipped,
        })
