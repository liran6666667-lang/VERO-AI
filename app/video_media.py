"""FFmpeg media access, frame staging, output sizing and video encoding."""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from fractions import Fraction
from pathlib import Path

import numpy as np
from PIL import Image

from .video_catalog import ffmpeg_tool


VIDEO_EXTS = {".mp4", ".mkv", ".mov", ".m4v", ".avi", ".webm"}
MP4_AUDIO_COPY = {"aac", "mp3", "ac3", "eac3", "alac", "flac"}


class VideoCancelled(Exception):
    pass


class VideoError(RuntimeError):
    pass


@dataclass(frozen=True)
class VideoInfo:
    path: str
    width: int
    height: int
    fps: float
    duration: float
    frame_count: int
    video_codec: str
    audio_codec: str | None
    bit_rate: int | None
    container: str

    def public(self):
        data = asdict(self)
        data["resolution"] = f"{self.width}×{self.height}"
        data["fps_label"] = f"{self.fps:.3f}".rstrip("0").rstrip(".")
        return data


@dataclass(frozen=True)
class EncodeReport:
    path: str
    encoder: str
    fallback: str | None


def is_video(path) -> bool:
    return Path(path).suffix.lower() in VIDEO_EXTS


def _tool(name: str) -> str:
    path = ffmpeg_tool(name)
    if path is None:
        raise VideoError(
            f"未找到 {name}。请将 FFmpeg 放入 runtime/video/{'macos' if os.name != 'nt' else 'windows'}/ffmpeg，"
            "或加入系统 PATH。"
        )
    return str(path)


def _creation_flags():
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def _run(command, cancel=None, log_path: Path | None = None, timeout=24 * 3600,
         progress=None, progress_total=None):
    log_path = Path(log_path) if log_path else None
    log_file = None
    if log_path:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_file = log_path.open("wb")
        log = log_file
    else:
        log = subprocess.DEVNULL
    started = time.monotonic()
    proc = None
    reader = None
    pending_counts: list[int] = []
    counts_lock = threading.Lock()
    try:
        popen_command = [str(item) for item in command]
        if progress is not None:
            proc = subprocess.Popen(
                popen_command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL, creationflags=_creation_flags(),
            )

            def drain_progress():
                highest = 0
                try:
                    for raw in proc.stdout:
                        if log_file is not None:
                            log_file.write(raw)
                            log_file.flush()
                        line = raw.decode("utf-8", errors="replace").strip()
                        if line.startswith("frame="):
                            try:
                                val = int(line[6:].strip())
                                if val > highest:
                                    highest = val
                                    with counts_lock:
                                        pending_counts.append(val)
                            except ValueError:
                                pass
                finally:
                    try:
                        proc.stdout.close()
                    except OSError:
                        pass

            reader = threading.Thread(
                target=drain_progress, name="ffmpeg-progress", daemon=True
            )
            reader.start()
        else:
            proc = subprocess.Popen(
                popen_command, stdout=log, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL, creationflags=_creation_flags(),
            )
        last_frame = -1

        def flush_progress():
            nonlocal last_frame
            if progress is None:
                return
            with counts_lock:
                batch = list(pending_counts)
                pending_counts.clear()
            for count_val in batch:
                if count_val != last_frame:
                    last_frame = count_val
                    total = max(1, int(progress_total or count_val or 1))
                    progress(min(count_val, total), total)

        while proc.poll() is None:
            if cancel is not None and cancel.is_set():
                proc.terminate()
                try:
                    proc.wait(3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(3)
                raise VideoCancelled()
            flush_progress()
            if time.monotonic() - started > timeout:
                proc.kill()
                proc.wait()
                raise VideoError("媒体处理超时。")
            time.sleep(0.015)
        if reader is not None:
            reader.join(timeout=3)
        flush_progress()
        if proc.returncode != 0:
            detail = ""
            if log_path and log_path.exists():
                try:
                    detail = log_path.read_text(encoding="utf-8", errors="replace")[-1600:]
                except OSError:
                    pass
            raise VideoError(f"FFmpeg 处理失败（{proc.returncode}）。{detail.strip()}")
    finally:
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
                proc.wait()
            except (OSError, subprocess.SubprocessError):
                pass
        if reader is not None:
            reader.join(timeout=1)
        if log_file is not None:
            try:
                log_file.close()
            except OSError:
                pass
    return proc.returncode


def _fraction(value, fallback=0.0):
    if not value or value in ("0/0", "N/A"):
        return fallback
    try:
        return float(Fraction(str(value)))
    except (ValueError, ZeroDivisionError):
        try:
            return float(value)
        except (TypeError, ValueError):
            return fallback


def probe_video(path) -> VideoInfo:
    path = Path(path)
    if not path.is_file():
        raise VideoError(f"视频不存在：{path}")
    command = [
        _tool("ffprobe"), "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", str(path),
    ]
    result = subprocess.run(
        command, capture_output=True, text=True, encoding="utf-8",
        errors="replace", creationflags=_creation_flags(), timeout=30,
    )
    if result.returncode != 0:
        raise VideoError(f"无法读取视频信息：{result.stderr.strip()}")
    data = json.loads(result.stdout)
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if video is None:
        raise VideoError("文件中没有可用视频轨道。")
    width, height = int(video["width"]), int(video["height"])
    rotation = 0
    for item in video.get("side_data_list", []):
        if "rotation" in item:
            try:
                rotation = int(float(item["rotation"]))
            except (TypeError, ValueError):
                pass
    if not rotation:
        try:
            rotation = int(float(video.get("tags", {}).get("rotate", 0)))
        except (TypeError, ValueError):
            rotation = 0
    if abs(rotation) % 180 == 90:
        width, height = height, width
    fps = _fraction(video.get("avg_frame_rate"))
    if fps <= 0:
        fps = _fraction(video.get("r_frame_rate"), 24.0)
    duration = _fraction(data.get("format", {}).get("duration"))
    if duration <= 0:
        duration = _fraction(video.get("duration"))
    if duration <= 0:
        raise VideoError("视频时长无效。")
    frame_count = int(video.get("nb_frames") or 0)
    if frame_count <= 0:
        frame_count = max(1, round(duration * fps))
    bit_rate = data.get("format", {}).get("bit_rate")
    return VideoInfo(
        path=str(path.resolve()),
        width=width,
        height=height,
        fps=fps,
        duration=duration,
        frame_count=frame_count,
        video_codec=str(video.get("codec_name") or ""),
        audio_codec=str(audio.get("codec_name")) if audio else None,
        bit_rate=int(bit_rate) if bit_rate else None,
        container=str(data.get("format", {}).get("format_name") or ""),
    )


def frame_paths(directory) -> list[Path]:
    return sorted(Path(directory).glob("*.png"))


def _progress_count(directory, total):
    return len(frame_paths(directory)) if directory and total else 0


def extract_frames(source, output_dir, info: VideoInfo, start=0.0,
                   duration=None, progress=None, cancel=None, log_path=None,
                   gpu=False):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    duration = info.duration if duration is None else max(0.001, float(duration))
    start = max(0.0, min(float(start), max(0.0, info.duration - duration)))

    def build_cmd(hwaccel: bool):
        return [
            _tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-nostdin",
            *(["-progress", "pipe:1", "-nostats", "-stats_period", "0.02"]
              if progress else []),
            *(["-hwaccel", "videotoolbox"] if hwaccel else []),
            "-ss", f"{start:.6f}", "-i", str(source),
            "-t", f"{duration:.6f}", "-map", "0:v:0", "-an", "-sn", "-dn",
            "-vf", f"fps={info.fps:.9f}", "-fps_mode", "cfr",
            "-pix_fmt", "rgb24", "-compression_level", "1",
            "-start_number", "1",
            str(output_dir / "frame_%08d.png"),
        ]

    expected = max(1, round(duration * info.fps))
    if progress:
        progress(0, expected, "extract")

    def report(done, total):
        progress(done, total, "extract")

    use_hw = bool(sys.platform == "darwin" and gpu)
    try:
        _run(
            build_cmd(use_hw), cancel=cancel, log_path=log_path,
            progress=report if progress else None, progress_total=expected,
        )
    except VideoError:
        if not use_hw or (cancel is not None and cancel.is_set()):
            raise
        for stale in output_dir.glob("*.png"):
            stale.unlink(missing_ok=True)
        _run(
            build_cmd(False), cancel=cancel, log_path=log_path,
            progress=report if progress else None, progress_total=expected,
        )
    frames = frame_paths(output_dir)
    if not frames:
        raise VideoError("未能从视频中提取任何帧。")
    if progress:
        progress(len(frames), len(frames), "extract")
    return frames


def output_size(info: VideoInfo, mode, width=None, height=None):
    mode = str(mode)
    if mode == "original":
        return info.width, info.height
    if mode == "2x":
        return info.width * 2, info.height * 2
    if mode == "4x":
        return info.width * 4, info.height * 4
    targets = {"1080p": 1080, "2k": 1440, "1440p": 1440, "4k": 2160}
    if mode.lower() in targets:
        short = targets[mode.lower()]
        if info.width >= info.height:
            height = short
            width = round(info.width * height / info.height)
        else:
            width = short
            height = round(info.height * width / info.width)
        return max(2, int(width) // 2 * 2), max(2, int(height) // 2 * 2)
    if mode == "custom":
        box_w = max(2, int(width or info.width * 2))
        box_h = max(2, int(height or info.height * 2))
        scale = min(box_w / info.width, box_h / info.height)
        return (
            max(2, round(info.width * scale) // 2 * 2),
            max(2, round(info.height * scale) // 2 * 2),
        )
    raise VideoError(f"不支持的输出分辨率：{mode}")


def normalize_upscaled_frames(model_dir, source_dir, output_dir, target_size,
                              strength=1.0, progress=None, cancel=None):
    model_frames = frame_paths(model_dir)
    source_frames = frame_paths(source_dir)
    if not model_frames or not source_frames:
        raise VideoError("超分帧为空。")
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    count = min(len(model_frames), len(source_frames))
    strength = max(0.0, min(1.0, float(strength)))
    target_size = (int(target_size[0]), int(target_size[1]))

    # Zero-recompression fast path when enhanced frames already match target_size at 100% strength.
    if strength >= 0.9999:
        with Image.open(model_frames[0]) as first_img:
            already_sized = first_img.size == target_size
        if already_sized:
            for index in range(count):
                if cancel is not None and cancel.is_set():
                    raise VideoCancelled()
                dst = output_dir / f"frame_{index + 1:08d}.png"
                dst.unlink(missing_ok=True)
                try:
                    os.link(model_frames[index], dst)
                except OSError:
                    shutil.copyfile(model_frames[index], dst)
                if progress:
                    progress(index + 1, count, "normalize")
            return output_dir

    def process_one(index: int):
        if cancel is not None and cancel.is_set():
            raise VideoCancelled()
        with Image.open(model_frames[index]) as raw_im:
            enhanced = raw_im.convert("RGB")
        if enhanced.size != target_size:
            enhanced = enhanced.resize(target_size, Image.Resampling.LANCZOS)
        if strength < 1.0:
            with Image.open(source_frames[index]) as original:
                base = original.convert("RGB").resize(
                    target_size, Image.Resampling.LANCZOS
                )
            enhanced = Image.blend(
                base, enhanced, strength
            ) if strength > 0 else base
        enhanced.save(
            output_dir / f"frame_{index + 1:08d}.png", compress_level=1
        )

    if count >= 2:
        workers = min(8, os.cpu_count() or 4, count)
        done_count = 0
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(process_one, idx) for idx in range(count)]
            for fut in futures:
                if cancel is not None and cancel.is_set():
                    for pending in futures:
                        pending.cancel()
                    raise VideoCancelled()
                fut.result()
                done_count += 1
                if progress:
                    progress(done_count, count, "normalize")
        return output_dir

    for index in range(count):
        process_one(index)
        if progress:
            progress(index + 1, count, "normalize")
    return output_dir


def _guard_metrics(source_dir):
    source_frames = frame_paths(source_dir)

    def load_thumb(path: Path):
        with Image.open(path) as image:
            thumb = image.convert("RGB").resize(
                (160, 90), Image.Resampling.BILINEAR
            )
            return np.asarray(thumb, dtype=np.int16)

    if len(source_frames) >= 8:
        workers = min(8, os.cpu_count() or 4)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            thumbs = list(pool.map(load_thumb, source_frames))
    else:
        thumbs = [load_thumb(path) for path in source_frames]
    diffs = []
    repeats = set()
    for left, right in zip(thumbs, thumbs[1:]):
        delta = np.abs(left - right)
        diffs.append(float(np.mean(delta)))
        if (
            diffs[-1] <= 0.08
            and float((delta > 5).mean()) <= 0.0001
            and int(delta.max()) <= 16
        ):
            repeats.add(len(diffs) - 1)
    return source_frames, diffs, repeats


def detect_frame_guards(source_dir, transition=True, duplicate=True):
    frames, diffs, repeated = _guard_metrics(source_dir)
    cuts = {i for i, diff in enumerate(diffs) if transition and diff >= 38.0}
    repeats = repeated if duplicate else set()
    return cuts, repeats


def apply_interpolation_guards(source_dir, interpolated_dir, output_dir,
                               cuts, repeats, progress=None, cancel=None):
    source = frame_paths(source_dir)
    interpolated = frame_paths(interpolated_dir)
    if len(source) < 2 or not interpolated:
        return interpolated_dir
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    count = len(interpolated)
    scale = len(source) / count
    protected = cuts | repeats
    for i, path in enumerate(interpolated):
        if cancel is not None and cancel.is_set():
            raise VideoCancelled()
        position = i * scale
        left = min(len(source) - 2, int(math.floor(position)))
        phase = position - left
        replace = left in protected and phase > 0.001
        chosen = source[left] if replace else path
        target = output_dir / f"frame_{i + 1:08d}.png"
        if chosen == path:
            os.replace(path, target)
        else:
            target.write_bytes(Path(chosen).read_bytes())
            try:
                path.unlink()
            except OSError:
                pass
        if progress:
            progress(i + 1, count, "protect")
    return output_dir


def _audio_args(source, info: VideoInfo, output_path: Path, start=0.0,
                duration=None, include_audio=True):
    if not include_audio or not info.audio_codec:
        return []
    args = ["-ss", f"{max(0.0, start):.6f}", "-i", str(source)]
    if duration is not None:
        args.extend(["-t", f"{duration:.6f}"])
    container = output_path.suffix.lower()
    if container == ".mp4" and info.audio_codec not in MP4_AUDIO_COPY:
        codec = ["-c:a", "aac", "-b:a", "192k"]
    else:
        codec = ["-c:a", "copy"]
    return args + codec + ["-map", "1:a:0"]


def encode_frames(frames_dir, output_path, fps, source=None,
                  info: VideoInfo | None = None, start=0.0, duration=None,
                  crf=12, preset="fast", include_audio=True, cancel=None,
                  progress=None, log_path=None, gpu=False):
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    frames = frame_paths(frames_dir)
    if not frames:
        raise VideoError("没有可编码的视频帧。")
    audio_args = (
        _audio_args(source, info, output_path, start, duration, include_audio)
        if source is not None and info is not None else []
    )

    use_vt = False
    if sys.platform == "darwin" and gpu:
        try:
            with Image.open(frames[0]) as first_frame:
                fw, fh = first_frame.size
            use_vt = fw >= 128 and fh >= 128
        except OSError:
            use_vt = False

    def build_cmd(videotoolbox: bool):
        cmd = [
            _tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            *(["-progress", "pipe:1", "-nostats", "-stats_period", "0.02"]
              if progress else []),
            "-framerate", f"{float(fps):.9f}", "-start_number", "1",
            "-i", str(Path(frames_dir) / "frame_%08d.png"),
            *audio_args,
            "-map", "0:v:0",
        ]
        if videotoolbox:
            qv = "82" if int(crf) <= 12 else "76"
            cmd.extend([
                "-c:v", "h264_videotoolbox", "-q:v", qv, "-profile:v", "high",
                "-allow_sw", "1", "-pix_fmt", "yuv420p",
                "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-movflags", "+faststart",
            ])
        else:
            cmd.extend([
                "-c:v", "libx264", "-preset", str(preset), "-crf", str(crf),
                "-pix_fmt", "yuv420p", "-vf",
                "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-movflags", "+faststart",
            ])
        if not audio_args:
            cmd.append("-an")
        cmd.extend(["-shortest", str(output_path)])
        return cmd

    def report(done, total):
        progress(done, total, "encode")

    try:
        _run(
            build_cmd(use_vt), cancel=cancel, log_path=log_path,
            progress=report if progress else None, progress_total=len(frames),
        )
    except VideoError:
        if not use_vt or (cancel is not None and cancel.is_set()):
            raise
        output_path.unlink(missing_ok=True)
        _run(
            build_cmd(False), cancel=cancel, log_path=log_path,
            progress=report if progress else None, progress_total=len(frames),
        )
    if progress:
        progress(len(frames), len(frames), "encode")
    return output_path


def _encoder_options(codec, gpu, hardware):
    codec = (codec or "h264").lower()
    vendor = (hardware.get("vendor") or "").lower()
    if not vendor:
        names = " ".join(
            str(gpu_info.get("name", "")).lower()
            for gpu_info in hardware.get("gpus", [])
        )
        if any(token in names for token in ("nvidia", "geforce", "quadro", "rtx")):
            vendor = "nvidia"
        elif any(token in names for token in ("amd", "radeon")):
            vendor = "amd"
        elif "intel" in names:
            vendor = "intel"
        elif "apple" in names or sys.platform == "darwin":
            vendor = "apple"
    if codec in ("h265", "hevc"):
        codec, cpu, hardware_map = "h265", "libx265", {
            "nvidia": "hevc_nvenc", "amd": "hevc_amf", "intel": "hevc_qsv",
            "apple": "hevc_videotoolbox",
        }
    else:
        codec, cpu, hardware_map = "h264", "libx264", {
            "nvidia": "h264_nvenc", "amd": "h264_amf", "intel": "h264_qsv",
            "apple": "h264_videotoolbox",
        }
    encoder = hardware_map.get(vendor, cpu) if gpu else cpu
    return codec, encoder, cpu


def encode_export(source_video, output_path, codec, bitrate_kbps, gpu,
                  hardware, cancel=None, progress=None, log_path=None):
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    info = probe_video(source_video)
    codec_name, encoder, cpu = _encoder_options(codec, gpu, hardware)
    bitrate = max(500, int(bitrate_kbps or 8000))
    highest_frame = 0

    def report(done, total):
        nonlocal highest_frame
        highest_frame = max(highest_frame, int(done))
        progress(min(highest_frame, total), total, "export")
    if progress:
        report(0, max(1, info.frame_count))

    def command_for(selected):
        cmd = [
            _tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-nostdin",
            *(["-progress", "pipe:1", "-nostats", "-stats_period", "0.02"]
              if progress else []),
            "-y", "-i", str(source_video), "-map", "0:v:0",
        ]
        if info.audio_codec:
            cmd.extend(["-map", "0:a:0"])
            if output_path.suffix.lower() == ".mp4" and info.audio_codec not in MP4_AUDIO_COPY:
                cmd.extend(["-c:a", "aac", "-b:a", "192k"])
            else:
                cmd.extend(["-c:a", "copy"])
        cmd.extend([
            "-c:v", selected, "-b:v", f"{bitrate}k", "-maxrate", f"{bitrate}k",
            "-bufsize", f"{bitrate * 2}k", "-pix_fmt", "yuv420p",
            "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
        ])
        if codec_name == "h265" and output_path.suffix.lower() in (".mp4", ".mov", ".m4v"):
            cmd.extend(["-tag:v", "hvc1"])
        if output_path.suffix.lower() == ".mp4":
            cmd.extend(["-movflags", "+faststart"])
        cmd.extend(["-map_metadata", "0", str(output_path)])
        return cmd

    fallback = None
    try:
        _run(
            command_for(encoder), cancel=cancel, log_path=log_path,
            progress=report if progress else None,
            progress_total=max(1, info.frame_count),
        )
    except VideoError:
        if encoder == cpu or (cancel is not None and cancel.is_set()):
            raise
        fallback = f"{encoder} 启动失败，已明确回退到 {cpu}"
        _run(
            command_for(cpu), cancel=cancel, log_path=log_path,
            progress=report if progress else None,
            progress_total=max(1, info.frame_count),
        )
        encoder = cpu
    if progress:
        total = max(1, info.frame_count)
        progress(total, total, "export")
    return EncodeReport(str(output_path), encoder, fallback)
