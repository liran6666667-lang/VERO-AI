"""Real local video AI engines: RIFE, Real-CUGAN, Real-ESRGAN and ONNX."""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from . import video_catalog
from .video_media import (
    MP4_AUDIO_COPY,
    VideoCancelled,
    VideoError,
    _tool,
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


def _mac_memory_gb() -> int:
    try:
        raw = subprocess.check_output(
            ["/usr/sbin/sysctl", "-n", "hw.memsize"], text=True, timeout=2
        ).strip()
        return int(raw) // (1024 ** 3)
    except Exception:
        return 16


def _mac_ncnn_threads(performance, gpu: bool) -> str:
    if sys.platform != "darwin" or not gpu:
        return _threads(performance)
    if performance == "低显存":
        return "1:1:1"
    cores = os.cpu_count() or 8
    mem_gb = _mac_memory_gb()
    if mem_gb < 12:
        return "2:2:2" if performance == "最强" else "1:2:2"
    if performance == "稳定":
        return "2:3:3" if cores >= 8 else "1:2:2"
    if cores >= 14:
        return "6:6:6"
    if cores >= 8:
        return "4:4:4"
    return "2:2:2"


def _mac_cugan_tile(performance, gpu: bool) -> int:
    if sys.platform != "darwin" or not gpu:
        return 0
    mem_gb = _mac_memory_gb()
    if performance == "低显存" or mem_gb < 12:
        return 256
    return 400 if performance == "最强" else 384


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
    threads = _mac_ncnn_threads(params.get("performance", "最强"), bool(gpu))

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
    perf = params.get("performance", "最强")
    threads = _mac_ncnn_threads(perf, bool(gpu))
    tile_sz = _mac_cugan_tile(perf, bool(gpu))

    def command(gpu_id):
        return [
            executable, "-i", source_dir, "-o", raw_dir, "-s", internal,
            "-n", denoise, "-m", model_dir, "-g", gpu_id, "-j", threads,
            "-t", tile_sz, "-f", "png",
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
    if sys.platform == "darwin":
        coreml_mode = video_catalog.macos_coreml_mode(model)
        if coreml_mode is not None:
            return _run_macos_coreml(
                source_dir, work_dir, info, params, gpu, cancel, progress,
                backend_callback, mode_name=coreml_mode,
                model_title=model["name"],
            )
    source = frame_paths(source_dir)
    size = output_size(
        info, params.get("resolution", "original"),
        params.get("width"), params.get("height"),
    )
    raw_dir = Path(work_dir) / "esrgan-raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    executable = video_catalog.runtime_path(model)
    model_dir = video_catalog.model_path(model)
    threads = _mac_ncnn_threads(params.get("performance", "最强"), bool(gpu))

    def command(gpu_id):
        return [
            executable, "-i", source_dir, "-o", raw_dir, "-s", 4,
            "-m", model_dir, "-n", model["model_name"], "-g", gpu_id,
            "-j", threads, "-f", "png",
        ]

    # Upstream realesrgan-ncnn-vulkan rejects -g -1 with "invalid gpu device" (exit 255).
    # Never report or attempt a broken -g -1 CPU fallback on this binary.
    if not gpu:
        raise VideoError(
            f"{model['name']} 的 ncnn 引擎不支持纯 CPU（-g -1）模式；"
            "请开启 GPU 加速，或切换至支持 CPU 模式的模型（如 VERO 通用增强 / VERO 2D）。"
        )
    _notify_backend(backend_callback, "Vulkan GPU")
    _process(
        command(0), raw_dir, len(source), cancel, progress, "upscale",
        Path(log_path or Path(work_dir) / "realesrgan.log"),
    )
    backend = "Vulkan GPU"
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
                      progress, backend_callback=None, mode_name="quick",
                      model_title="Real-ESRGAN General x4v3"):
    """Use the resident Core ML + Accelerate helper for directory frames on Apple Silicon."""
    found = video_catalog.macos_helper_and_models()
    if found is None:
        raise VideoError("未找到 VERO Core ML 推理程序。")
    helper = found[0]
    source = frame_paths(source_dir)
    if not source:
        raise VideoError("未能读取待处理的视频帧。")
    size = output_size(
        info, params.get("resolution", "original"),
        params.get("width"), params.get("height"),
    )
    final_dir = Path(work_dir) / "final-frames"
    final_dir.mkdir(parents=True, exist_ok=True)
    tile = {"最强": 384, "稳定": 256, "低显存": 64}.get(
        params.get("performance"), 384
    )
    strength = max(0.0, min(1.0, float(params.get("strength", 1.0))))
    actual_backend = "Core ML" if gpu else "CPU"
    _notify_backend(backend_callback, actual_backend)
    batch_cmd = [
        str(helper), "--video-frames", str(source_dir), str(final_dir),
        str(mode_name), str(size[0]), str(size[1]), f"{strength:.6f}",
        "auto" if gpu else "cpu", str(tile),
    ]
    batch_log = Path(work_dir) / f"coreml-{mode_name}-batch.log"
    proc = subprocess.Popen(
        batch_cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL, text=True, encoding="utf-8",
        errors="replace",
    )
    lines = []
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            lines.append(line)
            if cancel is not None and cancel.is_set():
                _stop(proc)
                raise VideoCancelled()
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("backend") and event["backend"] != actual_backend:
                actual_backend = str(event["backend"])
                _notify_backend(backend_callback, actual_backend)
            if "frame" in event and progress:
                progress(int(event["frame"]), len(source), "upscale")
        code = proc.wait()
    finally:
        if proc.poll() is None:
            _stop(proc)
    batch_log.write_text("".join(lines), encoding="utf-8")
    if cancel is not None and cancel.is_set():
        raise VideoCancelled()
    if code == 2:
        raise VideoCancelled()
    if code != 0 or len(frame_paths(final_dir)) < len(source):
        detail = "".join(lines)[-1200:].strip()
        raise VideoError(f"Core ML 视频帧推理失败：{detail}")
    return InferenceOutcome(
        str(final_dir), len(frame_paths(final_dir)), None, actual_backend,
        note=f"{model_title} {actual_backend} 推理，输出 {size[0]}×{size[1]}",
    )


def can_stream_macos_upscale(model: dict) -> bool:
    return sys.platform == "darwin" and video_catalog.macos_coreml_mode(model) is not None


def run_macos_stream_upscale(source_video, output_video, info, model, params,
                             gpu, start=0.0, duration=None, crf=12,
                             preset="fast", include_audio=True, cancel=None,
                             progress=None, log_dir=None,
                             backend_callback=None):
    """Zero-PNG unified-memory streaming pipeline on Apple Silicon:
    FFmpeg (VideoToolbox decode -> raw rgb24) -> VEROEngine (Core ML ANE/GPU + Accelerate vImage)
    -> FFmpeg (raw rgb24 -> VideoToolbox/libx264 encode + audio mux).
    """
    coreml_mode = video_catalog.macos_coreml_mode(model)
    found = video_catalog.macos_helper_and_models()
    if coreml_mode is None or found is None:
        raise VideoError("未找到 Apple Silicon Core ML 视频流引擎。")
    helper = found[0]
    ffmpeg = _tool("ffmpeg")
    source_video = Path(source_video)
    output_video = Path(output_video)
    output_video.parent.mkdir(parents=True, exist_ok=True)
    log_dir = Path(log_dir) if log_dir else output_video.parent
    log_dir.mkdir(parents=True, exist_ok=True)

    full_video = duration is None and float(start) <= 1e-6
    clip_duration = info.duration if duration is None else max(0.001, float(duration))
    clip_start = 0.0 if full_video else max(0.0, min(float(start), max(0.0, info.duration - clip_duration)))
    expected = max(1, info.frame_count if full_video and info.frame_count > 0 else round(clip_duration * info.fps))
    audio_limit = (expected / info.fps) if full_video and info.fps > 0 else clip_duration
    target_w, target_h = output_size(
        info, params.get("resolution", "original"),
        params.get("width"), params.get("height"),
    )
    strength = max(0.0, min(1.0, float(params.get("strength", 1.0))))
    tile = {"最强": 384, "稳定": 256, "低显存": 64}.get(
        params.get("performance"), 384
    )

    audio_args = []
    if include_audio and info.audio_codec:
        if not full_video:
            audio_args.extend(["-ss", f"{clip_start:.6f}"])
        audio_args.extend(["-t", f"{audio_limit:.6f}", "-i", str(source_video)])
        if output_video.suffix.lower() == ".mp4" and info.audio_codec not in MP4_AUDIO_COPY:
            audio_args.extend(["-c:a", "aac", "-b:a", "192k"])
        else:
            audio_args.extend(["-c:a", "copy"])
        audio_args.extend(["-map", "1:a:0"])

    def execute_stream(use_hw_media: bool):
        if full_video:
            dec_cmd = [
                ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin",
                *(["-hwaccel", "videotoolbox"] if use_hw_media else []),
                "-i", str(source_video),
                "-map", "0:v:0", "-an", "-sn", "-dn",
                "-vf", f"scale={info.width}:{info.height}",
                "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1",
            ]
        else:
            dec_cmd = [
                ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin",
                *(["-hwaccel", "videotoolbox"] if use_hw_media else []),
                "-ss", f"{clip_start:.6f}", "-i", str(source_video),
                "-t", f"{clip_duration:.6f}", "-map", "0:v:0", "-an", "-sn", "-dn",
                "-vf", f"fps={info.fps:.9f},scale={info.width}:{info.height}",
                "-fps_mode", "cfr",
                "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1",
            ]
        eng_cmd = [
            str(helper), "--video-stream", coreml_mode,
            str(info.width), str(info.height), str(target_w), str(target_h),
            f"{strength:.6f}", "auto" if gpu else "cpu", str(tile),
        ]
        use_vt_enc = use_hw_media and target_w >= 128 and target_h >= 128
        enc_cmd = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            "-f", "rawvideo", "-pix_fmt", "rgb24",
            "-s", f"{target_w}x{target_h}",
            "-framerate", f"{float(info.fps):.9f}", "-i", "pipe:0",
            *audio_args,
            "-map", "0:v:0",
        ]
        if use_vt_enc:
            qv = "82" if int(crf) <= 12 else "76"
            enc_cmd.extend([
                "-c:v", "h264_videotoolbox", "-q:v", qv, "-profile:v", "high",
                "-allow_sw", "1", "-pix_fmt", "yuv420p",
                "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-movflags", "+faststart",
            ])
        else:
            enc_cmd.extend([
                "-c:v", "libx264", "-preset", str(preset), "-crf", str(crf),
                "-pix_fmt", "yuv420p",
                "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-movflags", "+faststart",
            ])
        if not audio_args:
            enc_cmd.append("-an")
        enc_cmd.append(str(output_video))

        dec_log_path = log_dir / "stream-decode.log"
        enc_log_path = log_dir / "stream-encode.log"
        eng_log_path = log_dir / "stream-engine.log"

        if progress:
            progress(0, expected, "upscale")
        actual_backend = "Core ML" if gpu else "CPU"
        detail_backend = actual_backend
        _notify_backend(backend_callback, actual_backend)

        with dec_log_path.open("wb") as dec_log, enc_log_path.open("wb") as enc_log:
            dec_proc = subprocess.Popen(
                dec_cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=dec_log,
            )
            assert dec_proc.stdout is not None
            eng_proc = subprocess.Popen(
                eng_cmd, stdin=dec_proc.stdout, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            dec_proc.stdout.close()
            assert eng_proc.stdout is not None and eng_proc.stderr is not None
            enc_proc = subprocess.Popen(
                enc_cmd, stdin=eng_proc.stdout, stdout=enc_log,
                stderr=subprocess.STDOUT,
            )
            eng_proc.stdout.close()

            state = {
                "frames": 0,
                "backend": actual_backend,
                "detail": detail_backend,
                "error": None,
                "cancelled": False,
                "telemetry": {},
                "lines": [],
            }

            def read_telemetry():
                try:
                    for raw in eng_proc.stderr:
                        line = raw.decode("utf-8", errors="replace")
                        state["lines"].append(line)
                        try:
                            ev = json.loads(line)
                        except ValueError:
                            continue
                        if ev.get("cancelled"):
                            state["cancelled"] = True
                        if ev.get("error"):
                            state["error"] = str(ev["error"])
                        if ev.get("backend"):
                            state["backend"] = str(ev["backend"])
                            _notify_backend(backend_callback, state["backend"])
                        if ev.get("detail"):
                            state["detail"] = str(ev["detail"])
                        if "frame" in ev:
                            cur = int(ev["frame"])
                            state["frames"] = max(state["frames"], cur)
                            if progress:
                                progress(min(cur, expected), expected, "upscale")
                        if "done" in ev:
                            state["frames"] = max(state["frames"], int(ev["done"]))
                            state["telemetry"] = ev
                except VideoCancelled:
                    state["cancelled"] = True
                finally:
                    try:
                        eng_proc.stderr.close()
                    except OSError:
                        pass

            reader = threading.Thread(
                target=read_telemetry, name="vero-stream-telemetry", daemon=True
            )
            reader.start()

            try:
                while (
                    dec_proc.poll() is None
                    or eng_proc.poll() is None
                    or enc_proc.poll() is None
                ):
                    if cancel is not None and cancel.is_set():
                        for p in (dec_proc, eng_proc, enc_proc):
                            if p.poll() is None:
                                _stop(p)
                        raise VideoCancelled()
                    time.sleep(0.03)
                reader.join(timeout=3)
            finally:
                for p in (dec_proc, eng_proc, enc_proc):
                    if p.poll() is None:
                        _stop(p)
                reader.join(timeout=1)

        eng_log_path.write_text("".join(state["lines"]), encoding="utf-8")
        if cancel is not None and cancel.is_set():
            raise VideoCancelled()
        if state["cancelled"] or eng_proc.returncode == 2:
            raise VideoCancelled()
        if dec_proc.returncode != 0 or eng_proc.returncode != 0 or enc_proc.returncode != 0:
            err_parts = []
            if state["error"]:
                err_parts.append(state["error"])
            for label, lp, rc in (
                ("解码", dec_log_path, dec_proc.returncode),
                ("推理", eng_log_path, eng_proc.returncode),
                ("编码", enc_log_path, enc_proc.returncode),
            ):
                if rc != 0:
                    tail = ""
                    try:
                        tail = lp.read_text(encoding="utf-8", errors="replace")[-600:].strip()
                    except OSError:
                        pass
                    err_parts.append(f"{label}退出码 {rc}：{tail}")
            err = VideoError("；".join(err_parts) or "流式视频超分失败。")
            err.can_retry_sw = bool(
                use_hw_media and state["frames"] <= 1 and eng_proc.returncode == 0
            )
            raise err
        if state["frames"] <= 0:
            raise VideoError("流式视频超分未输出任何视频帧。")
        if progress:
            progress(state["frames"], state["frames"], "encode")
        note = (
            f"{model['name']} {state['detail']} 零临时文件流式超分，"
            f"输出 {target_w}×{target_h}"
        )
        return InferenceOutcome(
            str(output_video), state["frames"], None, state["backend"],
            note=note,
        ), state["telemetry"]

    hw_media = bool(gpu)
    try:
        outcome, _telemetry = execute_stream(hw_media)
        return outcome
    except VideoError as exc:
        if not getattr(exc, "can_retry_sw", False) or (cancel is not None and cancel.is_set()):
            raise
        output_video.unlink(missing_ok=True)
        outcome, _telemetry = execute_stream(False)
        return outcome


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
