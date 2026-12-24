"""Background video preview, full processing and export workers."""

from __future__ import annotations

import hashlib
import json
import threading
import traceback
import uuid
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from . import video_engines
from .video_cache import VideoCache
from .video_media import (
    VideoCancelled,
    VideoError,
    encode_export,
    encode_frames,
    extract_frames,
    probe_video,
)


def preview_signature(source, module, model_id, params):
    source = Path(source)
    stat = source.stat()
    keys = (
        "strength", "denoise", "resolution", "width", "height",
        "factor", "target_fps", "transition_protection",
        "duplicate_detection",
    )
    value = {
        "source": str(source.resolve()),
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
        "module": module,
        "model": model_id,
        **{key: params.get(key) for key in keys},
    }
    payload = json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(payload).hexdigest()


class VideoTaskWorker(QThread):
    progress = Signal(int, int, str)
    stage = Signal(str)
    active_backend = Signal(str)
    preview_ready = Signal(object)
    result_ready = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    STAGES = {
        "extract": "提取视频帧",
        "interpolate": "AI 补帧",
        "upscale": "AI 超分",
        "protect": "应用转场与重复帧保护",
        "normalize": "合成目标分辨率",
        "encode": "编码与封装",
        "verify": "校验处理结果",
        "export": "编码并导出视频",
    }

    def __init__(self, source, info, module, model, params, preview,
                 cache: VideoCache, start_time=0.0, parent=None):
        super().__init__(parent)
        self.source = Path(source)
        self.info = info
        self.module = module
        self.model = model
        self.params = dict(params)
        self.preview = bool(preview)
        self.cache = cache
        self.start_time = max(0.0, float(start_time))
        self._cancel = threading.Event()

    def cancel(self):
        self._cancel.set()

    def _emit_progress(self, done, total, stage):
        total = max(1, int(total))
        done = max(0, min(total, int(done)))
        label = self.STAGES.get(stage, "处理视频")
        if label != getattr(self, "_last_stage", None):
            self._last_stage = label
            self.stage.emit(label)
        self.progress.emit(done, total, stage)

    def _engine_progress(self, done, total, stage):
        if self._cancel.is_set():
            raise VideoCancelled()
        self._emit_progress(done, total, stage)

    def _run_inference(self, frames_dir, work_dir, gpu, hw, log_path):
        args = {
            "cancel": self._cancel,
            "progress": self._engine_progress,
            "log_path": log_path,
            "backend_callback": self.active_backend.emit,
        }
        if self.module == "interpolate":
            return video_engines.run_rife(
                frames_dir, work_dir, self.info, self.model, self.params,
                gpu, **args,
            )
        return video_engines.run_upscale(
            frames_dir, work_dir, self.info, self.model, self.params, gpu,
            hw.get("dml_available", False), **args,
        )

    def _process(self, token, lease):
        staging = self.cache.path("staging") / token
        lease.protect(staging)
        staging.mkdir(parents=True, exist_ok=True)
        frames_dir = staging / "source-frames"
        log_dir = staging / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        if self.preview:
            clip_duration = min(2.0, self.info.duration)
            start = max(
                0.0, min(self.start_time, max(0.0, self.info.duration - clip_duration))
            )
        else:
            clip_duration = self.info.duration
            start = 0.0
        gpu = bool(self.params.get("gpu", True))
        if (
            self.module == "upscale"
            and video_engines.can_stream_macos_upscale(self.model)
        ):
            output = (
                self.cache.path("previews") / f"{token}.mp4"
                if self.preview else self.cache.path("complete") / f"{token}.mp4"
            )
            lease.protect(output)
            self.stage.emit("AI 超分")
            outcome = video_engines.run_macos_stream_upscale(
                self.source, output, self.info, self.model, self.params, gpu,
                start=start if self.preview else 0.0,
                duration=clip_duration if self.preview else None,
                crf=14 if self.preview else 12,
                preset="fast",
                include_audio=True,
                cancel=self._cancel,
                progress=self._engine_progress,
                log_dir=log_dir,
                backend_callback=self.active_backend.emit,
            )
            output_fps = self.info.fps
            output_frames = max(1, int(outcome.frame_count))
            actual_duration = output_frames / self.info.fps
        else:
            self.stage.emit("提取视频帧")
            source_frames = extract_frames(
                self.source, frames_dir, self.info, start=start,
                duration=clip_duration, cancel=self._cancel,
                progress=self._engine_progress, log_path=log_dir / "extract.log",
                gpu=gpu,
            )
            actual_duration = len(source_frames) / self.info.fps
            outcome = self._run_inference(
                frames_dir, staging, gpu, self.params.get("hardware", {}),
                log_dir / f"{self.module}.log",
            )
            output_fps = (
                outcome.target_fps
                if outcome.target_fps is not None else self.info.fps
            )
            output_frames = max(1, int(outcome.frame_count))
            self._emit_progress(0, output_frames, "encode")
            self.stage.emit("编码与封装")
            if self.preview:
                output = self.cache.path("previews") / f"{token}.mp4"
                lease.protect(output)
                encode_frames(
                    outcome.frames_dir, output, output_fps, source=self.source,
                    info=self.info, start=start, duration=actual_duration,
                    crf=14, preset="fast", include_audio=True,
                    cancel=self._cancel, progress=self._engine_progress,
                    log_path=log_dir / "encode.log", gpu=gpu,
                )
            else:
                output = self.cache.path("complete") / f"{token}.mp4"
                lease.protect(output)
                encode_frames(
                    outcome.frames_dir, output, output_fps, source=self.source,
                    info=self.info, start=0.0, duration=actual_duration,
                    crf=12, preset="fast", include_audio=True,
                    cancel=self._cancel, progress=self._engine_progress,
                    log_path=log_dir / "encode.log", gpu=gpu,
                )
        if self._cancel.is_set():
            raise VideoCancelled()
        self.stage.emit("校验处理结果")
        self._last_stage = "校验处理结果"
        verified = probe_video(output)
        if self.module == "interpolate":
            if abs(verified.width - self.info.width) > 2 or abs(verified.height - self.info.height) > 2:
                raise VideoError("补帧输出分辨率与原视频不一致。")
            if abs(verified.fps - output_fps) > max(0.25, output_fps * 0.015):
                raise VideoError(
                    f"补帧输出帧率校验失败：{verified.fps:.3f}，预期 {output_fps:.3f}。"
                )
        if self.module == "upscale":
            target_w, target_h = video_engines.output_size(
                self.info, self.params.get("resolution", "original"),
                self.params.get("width"), self.params.get("height"),
            )
            if abs(verified.width - target_w) > 2 or abs(verified.height - target_h) > 2:
                raise VideoError(
                    f"输出分辨率校验失败：{verified.width}×{verified.height}，"
                    f"预期 {target_w}×{target_h}。"
                )
        if verified.frame_count <= 0 or verified.duration <= 0:
            raise VideoError("输出视频校验失败。")
        if abs(verified.duration - actual_duration) > max(
            0.15, actual_duration * 0.05
        ):
            raise VideoError(
                f"输出时长校验失败：{verified.duration:.3f} 秒，"
                f"预期约 {actual_duration:.3f} 秒。"
            )
        if self.info.audio_codec and not verified.audio_codec:
            raise VideoError("输出视频缺少原始音轨。")
        self._emit_progress(output_frames, output_frames, "verify")
        payload = {
            "module": self.module,
            "model_id": self.model["id"],
            "model_name": self.model["name"],
            "signature": preview_signature(
                self.source, self.module, self.model["id"], self.params
            ),
            "backend": outcome.backend,
            "note": outcome.note,
            "frame_count": outcome.frame_count,
            "ai_generated_frames": outcome.ai_generated_frames,
            "protected_frames": outcome.protected_frames,
            "output_fps": output_fps,
            "info": verified.public(),
            "source_info": self.info.public(),
            "source": str(self.source),
        }
        if self.preview:
            payload.update({
                "preview_start": start,
                "preview_duration": actual_duration,
            })
        else:
            payload["complete"] = True
        return output, payload

    def run(self):
        token = uuid.uuid4().hex
        created = []
        success = False
        try:
            with self.cache.lease(
                f"video {'preview' if self.preview else 'full'} {self.module}"
            ) as lease:
                output, payload = self._process(token, lease)
                created.append(output)
                if self._cancel.is_set():
                    raise VideoCancelled()
                if self.preview:
                    self.preview_ready.emit(payload | {"path": str(output)})
                else:
                    self.result_ready.emit(payload | {"path": str(output)})
                success = True
        except VideoCancelled:
            for path in created:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
            self.cancelled.emit()
        except Exception as exc:
            for path in created:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
            detail = str(exc)
            if not isinstance(exc, (VideoError, OSError)):
                detail += f"\n{traceback.format_exc(limit=2)}"
            self.failed.emit(detail)
        finally:
            if not success:
                for area in ("previews", "complete"):
                    try:
                        (self.cache.path(area) / f"{token}.mp4").unlink(missing_ok=True)
                    except OSError:
                        pass
            staging = self.cache.path("staging") / token
            try:
                self.cache.discard_tree(staging)
            except Exception:
                pass


class VideoBatchWorker(QThread):
    """Sequential batch runner; each item uses the same full-processing core."""

    item_started = Signal(int, str)
    progress = Signal(int, int, str)
    stage = Signal(str)
    active_backend = Signal(str)
    result_ready = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, paths, module, model, params, cache: VideoCache,
                 hardware, parent=None):
        super().__init__(parent)
        self.paths = [Path(path) for path in paths]
        self.module = module
        self.model = model
        self.params = dict(params)
        self.cache = cache
        self.hardware = dict(hardware)
        self._cancel = threading.Event()
        self._child = None

    def cancel(self):
        self._cancel.set()
        child = self._child
        if child is not None:
            child.cancel()

    @staticmethod
    def _export_path(folder, source, suffix, extension):
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        stem = f"{Path(source).stem}_{suffix}"
        output = folder / f"{stem}.{extension}"
        counter = 2
        while output.exists():
            output = folder / f"{stem}_{counter}.{extension}"
            counter += 1
        return output

    def run(self):
        current_complete = None
        current_output = None
        try:
            for index, source in enumerate(self.paths):
                if self._cancel.is_set():
                    raise VideoCancelled()
                self.item_started.emit(index, str(source))
                info = probe_video(source)
                payloads = []
                failures = []
                child = VideoTaskWorker(
                    source, info, self.module, self.model, self.params, False,
                    self.cache, parent=self,
                )
                self._child = child
                child.progress.connect(
                    lambda done, total, stage, number=index:
                    self.progress.emit(
                        done, total, f"批量 {number + 1}/{len(self.paths)} · {stage}"
                    )
                )
                child.stage.connect(
                    lambda text, number=index:
                    self.stage.emit(
                        f"批量 {number + 1}/{len(self.paths)} · {text}"
                    )
                )
                child.result_ready.connect(payloads.append)
                child.failed.connect(failures.append)
                child.active_backend.connect(
                    lambda label, number=index:
                    self.active_backend.emit(
                        f"批量 {number + 1}/{len(self.paths)} · {label}"
                    )
                )
                child.run()
                self._child = None
                if self._cancel.is_set():
                    raise VideoCancelled()
                if failures:
                    raise VideoError(
                        f"{Path(source).name}：{failures[0]}"
                    )
                if not payloads:
                    raise VideoError(f"{Path(source).name}：未收到完整处理结果。")
                payload = payloads[0]
                current_complete = Path(payload["path"])
                folder = self.params.get("out_dir") or source.parent
                suffix = "补帧" if self.module == "interpolate" else "超分"
                current_output = self._export_path(
                    folder, source, suffix, self.params.get("format", "mp4")
                )
                batch_label = f"批量 {index + 1}/{len(self.paths)} · 编码并导出视频"
                self.stage.emit(batch_label)
                report = encode_export(
                    current_complete, current_output,
                    self.params.get("codec", "h264"),
                    self.params.get("bitrate", 8000),
                    self.params.get("gpu", True), self.hardware,
                    cancel=self._cancel,
                    progress=lambda done, total, stage, number=index:
                    self.progress.emit(
                        done, total,
                        f"批量 {number + 1}/{len(self.paths)} · {stage}",
                    ),
                )
                if self._cancel.is_set():
                    raise VideoCancelled()
                payload = payload | {
                    "exported_path": report.path,
                    "encoder": report.encoder,
                    "fallback": report.fallback,
                }
                current_output = None
                if index == len(self.paths) - 1:
                    self.result_ready.emit(payload)
                    current_complete = None
                else:
                    try:
                        self.cache.discard_complete(current_complete)
                    except (OSError, ValueError):
                        pass
                    current_complete = None
        except VideoCancelled:
            if current_output is not None:
                try:
                    current_output.unlink(missing_ok=True)
                except OSError:
                    pass
            if current_complete is not None:
                try:
                    self.cache.discard_complete(current_complete)
                except (OSError, ValueError):
                    pass
            self.cancelled.emit()
        except Exception as exc:
            if current_output is not None:
                try:
                    current_output.unlink(missing_ok=True)
                except OSError:
                    pass
            if current_complete is not None:
                try:
                    self.cache.discard_complete(current_complete)
                except (OSError, ValueError):
                    pass
            self.failed.emit(str(exc))
        finally:
            self._child = None


class VideoExportWorker(QThread):
    progress = Signal(int, int, str)
    stage = Signal(str)
    result_ready = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, source, output_path, codec, bitrate, gpu, hardware,
                 cache: VideoCache, parent=None):
        super().__init__(parent)
        self.source = Path(source)
        self.output_path = Path(output_path)
        self.codec = codec
        self.bitrate = bitrate
        self.gpu = bool(gpu)
        self.hardware = dict(hardware)
        self.cache = cache
        self._cancel = threading.Event()

    def cancel(self):
        self._cancel.set()

    def run(self):
        log = self.cache.path("scratch") / f"export-{uuid.uuid4().hex}.log"
        try:
            if self._cancel.is_set():
                raise VideoCancelled()
            self.stage.emit("编码并导出视频")
            report = encode_export(
                self.source, self.output_path, self.codec, self.bitrate,
                self.gpu, self.hardware, cancel=self._cancel,
                progress=self.progress.emit, log_path=log,
            )
            if self._cancel.is_set():
                try:
                    self.output_path.unlink(missing_ok=True)
                except OSError:
                    pass
                raise VideoCancelled()
            self.result_ready.emit({
                "path": report.path,
                "encoder": report.encoder,
                "fallback": report.fallback,
                "info": probe_video(report.path).public(),
            })
        except VideoCancelled:
            try:
                self.output_path.unlink(missing_ok=True)
            except OSError:
                pass
            self.cancelled.emit()
        except Exception as exc:
            try:
                self.output_path.unlink(missing_ok=True)
            except OSError:
                pass
            self.failed.emit(str(exc))
        finally:
            try:
                log.unlink(missing_ok=True)
            except OSError:
                pass
