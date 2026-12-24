"""Managed video preview/temp cache with active-task protection."""

from __future__ import annotations

import json
import os
import shutil
import threading
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .paths import user_dir


def _size(path: Path) -> int:
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    total = 0
    for root, _dirs, files in os.walk(path, onerror=lambda _error: None):
        for name in files:
            try:
                total += (Path(root) / name).stat().st_size
            except OSError:
                pass
    return total


def format_bytes(value: int) -> str:
    value = max(0, int(value))
    units = ("B", "KB", "MB", "GB", "TB")
    size = float(value)
    for unit in units:
        if size < 1024.0 or unit == units[-1]:
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.2f} {unit}"
        size /= 1024.0
    return f"{size:.2f} TB"


@dataclass(frozen=True)
class CacheUsage:
    total: int
    previews: int
    staging: int
    scratch: int


@dataclass(frozen=True)
class CleanupResult:
    released: int
    remaining: int
    skipped: int


class VideoCache:
    """All deletable cache lives here; complete handoff files stay protected."""

    DIRS = ("previews", "staging", "scratch")

    def __init__(self, root: Path | None = None):
        self.root = (Path(root) if root else user_dir() / "video-cache").resolve()
        self.active_dir = self.root / ".active"
        self._lease_lock = threading.Lock()
        for name in (*self.DIRS, "complete", ".active"):
            (self.root / name).mkdir(parents=True, exist_ok=True)

    def path(self, area: str) -> Path:
        if area not in (*self.DIRS, "complete"):
            raise ValueError(f"unknown cache area: {area}")
        path = self.root / area
        path.mkdir(parents=True, exist_ok=True)
        return path

    def usage(self) -> CacheUsage:
        values = {name: _size(self.root / name) for name in self.DIRS}
        return CacheUsage(sum(values.values()), **values)

    @contextmanager
    def lease(self, label: str):
        token = uuid.uuid4().hex
        marker = self.active_dir / f"{token}.json"
        record = {"token": token, "label": label, "paths": []}
        with self._lease_lock:
            marker.write_text(json.dumps(record), encoding="utf-8")
        lease = _Lease(record, marker, self._lease_lock)
        try:
            yield lease
        finally:
            lease.close()

    def _active_paths(self):
        active = []
        for marker in self.active_dir.glob("*.json"):
            try:
                record = json.loads(marker.read_text(encoding="utf-8"))
                active.extend(Path(item).resolve() for item in record.get("paths", []))
            except (OSError, ValueError, TypeError):
                continue
        return active

    @staticmethod
    def _is_protected(path: Path, active: list[Path]) -> bool:
        resolved = path.resolve()
        for item in active:
            if resolved == item or item in resolved.parents or resolved in item.parents:
                return True
        return False

    def clean(self, protected=()) -> CleanupResult:
        before = self.usage().total
        active = self._active_paths() + [
            Path(item).resolve() for item in protected if item
        ]
        skipped = 0
        for area in self.DIRS:
            base = (self.root / area).resolve()
            for root, dirs, files in os.walk(base, topdown=False):
                root_path = Path(root)
                for name in files:
                    path = root_path / name
                    if self._is_protected(path, active):
                        skipped += 1
                        continue
                    try:
                        path.unlink()
                    except OSError:
                        skipped += 1
                for name in dirs:
                    path = root_path / name
                    if self._is_protected(path, active):
                        skipped += 1
                        continue
                    try:
                        path.rmdir()
                    except OSError:
                        pass
        after = self.usage().total
        return CleanupResult(max(0, before - after), after, skipped)

    def discard_tree(self, path: Path):
        path = Path(path)
        target = path.resolve()
        allowed = [(self.root / area).resolve() for area in self.DIRS]
        if not any(target == base or base in target.parents for base in allowed):
            raise ValueError("refusing to remove a path outside VERO's disposable cache")
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)

    def discard_complete(self, path: Path):
        target = Path(path).resolve()
        base = (self.root / "complete").resolve()
        if target != base and base not in target.parents:
            raise ValueError("refusing to remove a path outside managed complete results")
        try:
            target.unlink()
        except FileNotFoundError:
            pass


class _Lease:
    def __init__(self, record, marker, lock):
        self.record = record
        self.marker = marker
        self.lock = lock

    def protect(self, path):
        value = str(Path(path).resolve())
        with self.lock:
            if value not in self.record["paths"]:
                self.record["paths"].append(value)
                self.marker.write_text(
                    json.dumps(self.record), encoding="utf-8"
                )

    def close(self):
        with self.lock:
            try:
                self.marker.unlink()
            except OSError:
                pass
