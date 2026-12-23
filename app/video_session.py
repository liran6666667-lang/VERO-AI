"""Shared video sources and complete-result handoff between video modules."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .video_media import VideoInfo, probe_video


@dataclass(frozen=True)
class SourceRef:
    path: str | None
    label: str
    kind: str
    info: VideoInfo | None = None

    def public(self):
        data = self.info.public() if self.info else {}
        data.update({"path": self.path, "label": self.label, "kind": self.kind})
        return data


@dataclass(frozen=True)
class CompleteResult:
    producer: str
    path: str
    kind: str
    info: VideoInfo


class VideoSession:
    MODULES = ("interpolate", "upscale")

    def __init__(self):
        self.original = SourceRef(None, "原始视频", "original")
        self.inputs = {
            "interpolate": self.original,
            "upscale": self.original,
        }
        self.last_complete = None

    def import_video(self, path, info=None):
        info = info or probe_video(path)
        self.original = SourceRef(info.path, "原始视频", "original", info)
        self.inputs = {
            "interpolate": self.original,
            "upscale": self.original,
        }
        self.last_complete = None
        return self.original

    def input_for(self, module):
        if module not in self.inputs:
            raise ValueError(f"unknown module: {module}")
        return self.inputs[module]

    def replace_input(self, module, path):
        info = probe_video(path)
        ref = SourceRef(info.path, "手动更换的视频", "manual", info)
        self.inputs[module] = ref
        return ref

    def complete(self, module, path):
        if module not in self.MODULES:
            raise ValueError(f"unknown module: {module}")
        info = probe_video(path)
        kind = "已补帧视频" if module == "interpolate" else "已超分视频"
        result = CompleteResult(module, info.path, kind, info)
        self.last_complete = result
        other = "upscale" if module == "interpolate" else "interpolate"
        self.inputs[other] = SourceRef(
            result.path, result.kind, "handoff", result.info
        )
        return result

    def invalidate_output(self, module, path):
        if module not in self.MODULES:
            raise ValueError(f"unknown module: {module}")
        other = "upscale" if module == "interpolate" else "interpolate"
        ref = self.inputs[other]
        if ref.kind == "handoff" and ref.path == str(Path(path).resolve()):
            self.inputs[other] = self.original
        if (
            self.last_complete
            and self.last_complete.producer == module
            and self.last_complete.path == str(Path(path).resolve())
        ):
            self.last_complete = None

    def input_text(self, module):
        ref = self.input_for(module)
        if not ref.info:
            return "尚未导入视频"
        info = ref.info
        return (
            f"{ref.label} · {info.width}×{info.height} · "
            f"{info.fps:.3f}".rstrip("0").rstrip(".")
            + f" FPS · {info.duration:.2f} 秒"
        )
