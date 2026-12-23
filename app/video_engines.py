"""Real local video AI engines: RIFE, Real-CUGAN, Real-ESRGAN and ONNX."""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from . import video_catalog
from .video_media import (
    VideoCancelled,
    VideoError,
    apply_interpolation_guards,
    detect_frame_guards,
    frame_paths,
    normalize_upscaled_frames,
    output_size,
)


@dataclass(frozen=True)
class InferenceOutcome:
    frames_dir: str
    frame_count: int
    target_fps: float | None
    backend: str
    protected_frames: int = 0
    ai_generated_frames: int = 0
    note: str = ""


def _creation_flags():
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def _clean_png(directory):
    directory = Path(directory)
    if not directory.exists():
        return
    for path in directory.glob("*.png"):
        try:
            path.unlink()
        except OSError:
            pass


def _stop(proc):
    proc.terminate()
    try:
        proc.wait(3)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(3)


def _process(command, output_dir, expected, cancel, progress, stage, log_path):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    log_path = Path(log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("wb") as log:
        proc = subprocess.Popen(
            [str(item) for item in command],
            stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            creationflags=_creation_flags(),
        )
        last = -1
        while proc.poll() is None:
            if cancel is not None and cancel.is_set():
                _stop(proc)
                raise VideoCancelled()
            count = len(frame_paths(output_dir))
            if progress and count != last:
                progress(min(count, expected), expected, stage)
                last = count
            time.sleep(0.08)
        count = len(frame_paths(output_dir))
        if proc.returncode != 0:
            detail = ""
            try:
                detail = log_path.read_text(
                    encoding="utf-8", errors="replace"
                )[-1400:].strip()
            except OSError:
                pass
            raise VideoError(f"AI 引擎失败（{proc.returncode}）。{detail}")
        if count < expected:
            raise VideoError(
                f"AI 引擎只输出了 {count} 帧，预期 {expected} 帧，结果不完整。"
            )
        if progress:
            progress(expected, expected, stage)
        return count


def target_fps(info, params):
    factor = int(params.get("factor") or 0)
    if factor:
        return info.fps * factor
    requested = float(params.get("target_fps") or info.fps)
    if requested <= 0:
        raise VideoError("目标帧率必须大于 0。")
    if requested <= info.fps + 0.01:
        raise VideoError("目标帧率必须高于素材帧率；请使用更高的目标 FPS 或 2×/4×。")
    return requested


def _threads(performance):
    return {
        "最强": "2:2:2",
        "稳定": "1:2:2",
        "低显存": "1:1:1",
    }.get(performance, "2:2:2")


def _notify_backend(callback, label):
    if callback is not None:
        callback(label)


def _run_ncnn_with_fallback(build_command, output_dir, expected, gpu,
                            cancel, progress, stage, log_path,
                            backend_callback=None):
    if not gpu:
        _notify_backend(backend_callback, "CPU")
        _process(
            build_command(-1), output_dir, expected, cancel, progress,
            stage, log_path,
        )
        return "CPU"
    _notify_backend(backend_callback, "Vulkan GPU")
    try:
        _process(
            build_command(0), output_dir, expected, cancel, progress,
            stage, log_path.with_name(log_path.stem + "-vulkan.log"),
        )
        return "Vulkan GPU"
    except VideoCancelled:
        raise
    except VideoError as exc:
        _notify_backend(
            backend_callback, f"CPU 回退（Vulkan 不可用：{str(exc)[:140]}）"
        )
        _clean_png(output_dir)
        _process(
            build_command(-1), output_dir, expected, cancel, progress,
            stage, log_path.with_name(log_path.stem + "-cpu-fallback.log"),
        )
        return f"CPU 回退（Vulkan 不可用：{str(exc)[:140]}）"


def run_rife(source_dir, work_dir, info, model, params, gpu, cancel=None,
             progress=None, log_path=None, backend_callback=None):
    source = frame_paths(source_dir)
    if len(source) < 2:
        raise VideoError("至少需要两张连续原始帧才能进行真实 AI 补帧。")
    if model.get("custom_fps"):
        fps = target_fps(info, params)
        target_count = max(2, round(len(source) * fps / info.fps))
    else:
        factor = int(params.get("factor") or 0)
        if factor != 2:
            raise VideoError(
                "VERO Plus 只支持 2×；请选择 VERO Pro 进行 4×或自定义 FPS 补帧。"
            )
        fps = info.fps * 2
        target_count = len(source) * 2
    raw_dir = Path(work_dir) / "rife-raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    executable = video_catalog.runtime_path(model)
    model_dir = video_catalog.model_path(model)
    compat_dir = Path(work_dir) / model["compat_dir"]
    if not compat_dir.exists():
        try:
            compat_dir.symlink_to(model_dir, target_is_directory=True)
        except OSError:
            shutil.copytree(model_dir, compat_dir)
    threads = _threads(params.get("performance", "最强"))

    def command(gpu_id):
        command_line = [
            executable, "-i", source_dir, "-o", raw_dir,
            "-m", compat_dir, "-g", gpu_id,
            "-j", threads, "-f", "%08d.png",
        ]
        if model.get("custom_fps"):
            command_line.extend(["-n", target_count])
        return command_line

    backend = _run_ncnn_with_fallback(
        command, raw_dir, target_count, bool(gpu), cancel, progress,
        "interpolate", Path(log_path or Path(work_dir) / "rife.log"),
        backend_callback,
    )
    cuts, repeats = detect_frame_guards(
        source_dir,
        transition=bool(params.get("transition_protection", True)),
        duplicate=bool(params.get("duplicate_detection", True)),
    )
    if cuts or repeats:
        final_dir = Path(work_dir) / "rife-protected"
        apply_interpolation_guards(
            source_dir, raw_dir, final_dir, cuts, repeats,
            progress=progress, cancel=cancel,
        )
    else:
        for index, path in enumerate(sorted(raw_dir.glob("*.png")), start=1):
            target = raw_dir / f"frame_{index:08d}.png"
            if path != target:
                path.replace(target)
        final_dir = raw_dir
    output = frame_paths(final_dir)
    scale = len(source) / len(output)
    protected = 0
    ai_frames = 0
    for index in range(len(output)):
        position = index * scale
        left = min(len(source) - 2, int(math.floor(position)))
        phase = position - left
        if phase <= 0.001 or phase >= 0.999:
            continue
        if left in (cuts | repeats):
            protected += 1
        else:
            ai_frames += 1
    return InferenceOutcome(
        str(final_dir), len(output), fps, backend, protected, ai_frames,
        f"转场保护 {len(cuts)} 处，重复帧保护 {len(repeats)} 处",
    )


def run_realcugan(source_dir, work_dir, info, model, params, gpu, cancel=None,
                  progress=None, log_path=None, backend_callback=None):
    source = frame_paths(source_dir)
    size = output_size(
        info, params.get("resolution", "original"),
        params.get("width"), params.get("height"),
    )
    factor = max(size[0] / info.width, size[1] / info.height)
    internal = 2 if factor <= 2.001 else 4
    raw_dir = Path(work_dir) / "cugan-raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    executable = video_catalog.runtime_path(model)
    model_dir = video_catalog.model_path(model)
    denoise = int(params.get("denoise", 0))
    denoise = -1 if denoise <= 0 else max(1, min(3, denoise))
    threads = _threads(params.get("performance", "最强"))

    def command(gpu_id):
        return [
            executable, "-i", source_dir, "-o", raw_dir, "-s", internal,
            "-n", denoise, "-m", model_dir, "-g", gpu_id, "-j", threads,
            "-t", 0, "-f", "png",
        ]

    backend = _run_ncnn_with_fallback(
        command, raw_dir, len(source), bool(gpu), cancel, progress,
        "upscale", Path(log_path or Path(work_dir) / "realcugan.log"),
        backend_callback,
    )
    final_dir = Path(work_dir) / "final-frames"
    normalize_upscaled_frames(
        raw_dir, source_dir, final_dir, size, params.get("strength", 1.0),
        progress=progress, cancel=cancel,
    )
    return InferenceOutcome(
        str(final_dir), len(frame_paths(final_dir)), None, backend,
        note=f"Real-CUGAN {internal}× 推理，输出 {size[0]}×{size[1]}",
    )


def run_realesrgan(source_dir, work_dir, info, model, params, gpu, cancel=None,
                   progress=None, log_path=None, backend_callback=None):
    source = frame_paths(source_dir)
    size = output_size(
        info, params.get("resolution", "original"),
        params.get("width"), params.get("height"),
    )
    raw_dir = Path(work_dir) / "esrgan-raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    executable = video_catalog.runtime_path(model)
    model_dir = video_catalog.model_path(model)
    threads = _threads(params.get("performance", "最强"))

    def command(gpu_id):
        return [
            executable, "-i", source_dir, "-o", raw_dir, "-s", 4,
            "-m", model_dir, "-n", model["model_name"], "-g", gpu_id,
            "-j", threads, "-f", "png",
        ]

    backend = _run_ncnn_with_fallback(
        command, raw_dir, len(source), bool(gpu), cancel, progress,
        "upscale", Path(log_path or Path(work_dir) / "realesrgan.log"),
        backend_callback,
    )
    final_dir = Path(work_dir) / "final-frames"
    normalize_upscaled_frames(
        raw_dir, source_dir, final_dir, size, params.get("strength", 1.0),
        progress=progress, cancel=cancel,
    )
    return InferenceOutcome(
        str(final_dir), len(frame_paths(final_dir)), None, backend,
        note=f"Real-ESRGAN 4× 推理，输出 {size[0]}×{size[1]}",
    )


def run_onnx_superres(source_dir, work_dir, info, model, params, gpu,
                      dml_available, cancel=None, progress=None,
                      backend_callback=None):
    if sys.platform == "darwin":
        return _run_macos_coreml(
            source_dir, work_dir, info, params, gpu, cancel, progress,
            backend_callback,
        )
    from .engine import CancelledError, Engine

    source = frame_paths(source_dir)
    size = output_size(
        info, params.get("resolution", "original"),
        params.get("width"), params.get("height"),
    )
    raw_dir = Path(work_dir) / "onnx-raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    tile = {"最强": 384, "稳定": 256, "低显存": 128}.get(
        params.get("performance"), 384
    )
    engine = Engine(
        str(video_catalog.model_path(model)), out_scale=4,
        backend="dml" if gpu and dml_available else "cpu",
        dml_available=dml_available, tile=tile, margin=16, strength=1.0,
    )
    try:
        engine.load()
    except Exception as exc:
        raise VideoError(f"通用视频增强引擎启动失败：{exc}") from exc
    backend = engine.active_backend or "CPUExecutionProvider"
    _notify_backend(
        backend_callback,
        "DirectML GPU" if "Dml" in backend else "CPU",
    )
    try:
        for index, path in enumerate(source):
            if cancel is not None and cancel.is_set():
                raise VideoCancelled()
            try:
                with Image.open(path) as image:
                    result = engine.enhance(image.convert("RGB"), 4, cancel=cancel)
            except CancelledError as exc:
                raise VideoCancelled() from exc
            result.save(raw_dir / f"frame_{index + 1:08d}.png", compress_level=1)
            if progress:
                progress(index + 1, len(source), "upscale")
    finally:
        engine.release()
    final_dir = Path(work_dir) / "final-frames"
    normalize_upscaled_frames(
        raw_dir, source_dir, final_dir, size, params.get("strength", 1.0),
        progress=progress, cancel=cancel,
    )
    label = "DirectML GPU" if "Dml" in backend else "CPU"
    return InferenceOutcome(
        str(final_dir), len(frame_paths(final_dir)), None, label,
        note=f"Real-ESRGAN General x4v3 ONNX 推理，输出 {size[0]}×{size[1]}",
    )


def _run_macos_coreml(source_dir, work_dir, info, params, gpu, cancel,
                      progress, backend_callback=None):
    """Use the existing Core ML helper for video frames on Apple Silicon."""
    from . import mac_runtime

    helper = Path(mac_runtime.HELPER)
    if not helper.is_file():
        raise VideoError("未找到 VERO Core ML 推理程序。")
    source = frame_paths(source_dir)
    raw_dir = Path(work_dir) / "coreml-raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    tile = {"最强": 384, "稳定": 256, "低显存": 128}.get(
        params.get("performance"), 384
    )
    _notify_backend(backend_callback, "Core ML" if gpu else "CPU")
    for index, frame in enumerate(source):
        if cancel is not None and cancel.is_set():
            raise VideoCancelled()
        frame_out = Path(work_dir) / "coreml" / f"{index:08d}"
        frame_out.mkdir(parents=True, exist_ok=True)
        command = [
            str(helper), str(frame), "", "quick", "1", "4", "png",
            "auto" if gpu else "cpu", str(frame_out), str(tile),
        ]
        log_path = Path(work_dir) / f"coreml-{index:08d}.log"
        with log_path.open("wb") as log:
            proc = subprocess.Popen(
                command, stdout=log, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
            )
            while proc.poll() is None:
                if cancel is not None and cancel.is_set():
                    _stop(proc)
                    raise VideoCancelled()
                time.sleep(0.08)
        output_text = log_path.read_text(encoding="utf-8", errors="replace")
        if proc.returncode != 0:
            raise VideoError(f"Core ML 视频帧推理失败：{output_text[-1200:]}")
        output_path = None
        for line in output_text.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            output_path = event.get("result") or output_path
        if not output_path or not Path(output_path).is_file():
            matches = frame_paths(frame_out) or [
                path for path in frame_out.glob("*") if path.is_file()
            ]
            output_path = str(matches[0]) if matches else None
        if not output_path:
            raise VideoError("Core ML 未返回视频帧结果。")
        with Image.open(output_path) as image:
            image.convert("RGB").save(
                raw_dir / f"frame_{index + 1:08d}.png", compress_level=1
            )
        if progress:
            progress(index + 1, len(source), "upscale")
    size = output_size(
        info, params.get("resolution", "original"),
        params.get("width"), params.get("height"),
    )
    final_dir = Path(work_dir) / "final-frames"
    normalize_upscaled_frames(
        raw_dir, source_dir, final_dir, size, params.get("strength", 1.0),
        progress=progress, cancel=cancel,
    )
    return InferenceOutcome(
        str(final_dir), len(frame_paths(final_dir)), None, "Core ML",
        note=f"Real-ESRGAN General x4v3 Core ML 推理，输出 {size[0]}×{size[1]}",
    )


def run_upscale(source_dir, work_dir, info, model, params, gpu,
                dml_available, cancel=None, progress=None, log_path=None,
                backend_callback=None):
    engine = model["engine"]
    if engine == "realcugan":
        return run_realcugan(
            source_dir, work_dir, info, model, params, gpu,
            cancel=cancel, progress=progress, log_path=log_path,
            backend_callback=backend_callback,
        )
    if engine == "realesrgan":
        return run_realesrgan(
            source_dir, work_dir, info, model, params, gpu,
            cancel=cancel, progress=progress, log_path=log_path,
            backend_callback=backend_callback,
        )
    if engine == "onnx":
        return run_onnx_superres(
            source_dir, work_dir, info, model, params, gpu, dml_available,
            cancel=cancel, progress=progress,
            backend_callback=backend_callback,
        )
    raise VideoError(f"不支持的视频超分引擎：{engine}")
