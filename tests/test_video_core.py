"""Video engine, session, cache and worker integration checks."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import numpy as np
try:
    import onnxruntime as ort
except ImportError:
    ort = None
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import video_catalog, video_engines  # noqa: E402
from app.video_cache import VideoCache, format_bytes  # noqa: E402
from app.video_media import (  # noqa: E402
    detect_frame_guards,
    encode_frames,
    encode_export,
    extract_frames,
    normalize_upscaled_frames,
    output_size,
    probe_video,
)
from app.video_session import VideoSession  # noqa: E402
from app.video_worker import VideoBatchWorker, VideoTaskWorker  # noqa: E402


def _frames(directory, count=6, size=(96, 64), duplicate=False, cut=False):
    directory.mkdir(parents=True, exist_ok=True)
    previous = None
    for index in range(count):
        color = (25, 55, 95)
        if cut and index >= count // 2:
            color = (160, 45, 35)
        image = Image.new("RGB", size, color)
        draw = ImageDraw.Draw(image)
        x = 8 + index * max(1, (size[0] - 24) // max(1, count))
        draw.rectangle((x, 16, x + 14, 38), fill=(240, 200, 40))
        if duplicate and index == 1 and previous is not None:
            image = previous.copy()
        image.save(directory / f"frame_{index + 1:08d}.png")
        previous = image


def _video(path, duration=0.5, size="96x64", fps=24):
    path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = video_catalog.ffmpeg_tool("ffmpeg")
    if ffmpeg is None:
        raise RuntimeError("ffmpeg missing")
    command = [
        str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", f"testsrc2=size={size}:rate={fps}",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
        "-t", str(duration), "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-shortest", str(path),
    ]
    subprocess.run(command, check=True, timeout=30)
    return path


def test_cache_isolation_and_active_lease(tmp_path):
    cache = VideoCache(tmp_path / "cache")
    preview = cache.path("previews") / "p.mp4"
    temp = cache.path("staging") / "t.mp4"
    complete = cache.path("complete") / "c.mp4"
    preview.write_bytes(b"x" * 1024)
    temp.write_bytes(b"y" * 2048)
    complete.write_bytes(b"z" * 4096)
    usage = cache.usage()
    assert usage.total == 3072
    assert format_bytes(0) == "0 B"
    assert format_bytes(1024 * 1024) == "1.00 MB"
    with cache.lease("test") as lease:
        lease.protect(preview)
        result = cache.clean()
        assert preview.exists() and not temp.exists()
        assert complete.exists()
        assert result.released == 2048
        assert result.remaining == 1024
    cache.discard_complete(complete)
    assert not complete.exists()


def test_cache_clean_keeps_displayed_preview(tmp_path):
    cache = VideoCache(tmp_path / "cache")
    shown = cache.path("previews") / "shown.mp4"
    stale = cache.path("previews") / "stale.mp4"
    shown.write_bytes(b"x" * 512)
    stale.write_bytes(b"y" * 256)
    result = cache.clean([shown])
    assert shown.exists() and not stale.exists()
    assert result.released == 256
    assert result.remaining == 512


def test_session_only_hands_off_complete_results(tmp_path):
    sample = tmp_path / "sample.mp4"
    _video(sample)
    session = VideoSession()
    session.import_video(sample)
    assert session.input_for("upscale").label == "原始视频"
    session.complete("interpolate", sample)
    assert session.input_for("upscale").label == "已补帧视频"
    assert session.input_for("interpolate").label == "原始视频"
    session.complete("upscale", sample)
    assert session.input_for("interpolate").label == "已超分视频"


def test_rife_returns_real_interpolated_frames(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    model = video_catalog.by_id("vero-pro", "interpolate")
    if not video_catalog.is_ready(model):
        print("SKIP: RIFE runtime missing")
        return
    source = tmp_path / "source"
    _frames(source)
    work = tmp_path / "work"
    work.mkdir()
    info = type("Info", (), {
        "fps": 24.0, "width": 96, "height": 64,
    })()
    outcome = video_engines.run_rife(
        source, work, info, model,
        {
            "factor": 2, "transition_protection": False,
            "duplicate_detection": False, "performance": "稳定",
        },
        gpu=False, log_path=tmp_path / "rife.log",
    )
    output = sorted(Path(outcome.frames_dir).glob("*.png"))
    assert len(output) == 12
    assert outcome.target_fps == 48.0
    assert outcome.ai_generated_frames == 5
    assert Image.open(output[1]).size == (96, 64)
    assert output[1].read_bytes() != source.joinpath("frame_00000001.png").read_bytes()

    custom_work = tmp_path / "custom-work"
    custom_work.mkdir()
    custom = video_engines.run_rife(
        source, custom_work, info, model,
        {
            "factor": 0, "target_fps": 30,
            "transition_protection": False,
            "duplicate_detection": False, "performance": "稳定",
        },
        gpu=False, log_path=tmp_path / "rife-custom.log",
    )
    assert custom.target_fps == 30.0
    assert len(list(Path(custom.frames_dir).glob("*.png"))) == 8


def test_interpolation_guards_and_performance_reach_real_engine(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    model = video_catalog.by_id("vero-pro", "interpolate")
    if not video_catalog.is_ready(model):
        print("SKIP: RIFE runtime missing")
        return
    source = tmp_path / "source"
    _frames(source, count=6, size=(96, 64), duplicate=True, cut=True)
    source_frames = sorted(source.glob("*.png"))
    info = type("Info", (), {
        "fps": 24.0, "width": 96, "height": 64,
    })()

    outcomes = {}
    for protect in (False, True):
        work = tmp_path / f"protected-{protect}"
        work.mkdir()
        outcomes[protect] = video_engines.run_rife(
            source, work, info, model,
            {
                "factor": 2,
                "transition_protection": protect,
                "duplicate_detection": protect,
                "performance": "低显存",
            },
            gpu=False, log_path=work / "rife.log",
        )
    protected = sorted(
        Path(outcomes[True].frames_dir).glob("*.png")
    )
    unprotected = sorted(
        Path(outcomes[False].frames_dir).glob("*.png")
    )
    assert outcomes[True].protected_frames == 2
    assert Image.open(protected[1]).tobytes() == Image.open(
        source_frames[0]
    ).tobytes()
    assert Image.open(protected[5]).tobytes() == Image.open(
        source_frames[2]
    ).tobytes()
    assert not np.array_equal(
        np.asarray(Image.open(unprotected[1]).convert("RGB"), dtype=np.int16),
        np.asarray(Image.open(source_frames[0]).convert("RGB"), dtype=np.int16),
    )
    assert unprotected[1].read_bytes() != protected[1].read_bytes()

    commands = []
    original_process = video_engines._process

    def capture(command, *args, **kwargs):
        commands.append([str(item) for item in command])
        return original_process(command, *args, **kwargs)

    video_engines._process = capture
    try:
        work = tmp_path / "command"
        work.mkdir()
        video_engines.run_rife(
            source, work, info, model,
            {
                "factor": 2,
                "transition_protection": False,
                "duplicate_detection": False,
                "performance": "低显存",
            },
            gpu=False, log_path=work / "rife.log",
        )
    finally:
        video_engines._process = original_process
    assert commands
    command = commands[0]
    assert command[command.index("-g") + 1] == "-1"
    assert command[command.index("-j") + 1] == "1:1:1"
    assert video_engines._threads("最强") == "2:2:2"
    assert video_engines._threads("稳定") == "1:2:2"


def test_interpolation_fps_modes_are_real_targets():
    info = type("Info", (), {"fps": 24.0})()
    assert video_engines.target_fps(
        info, {"factor": 2, "target_fps": 60}
    ) == 48.0
    assert video_engines.target_fps(
        info, {"factor": 4, "target_fps": 60}
    ) == 96.0
    assert video_engines.target_fps(
        info, {"factor": 0, "target_fps": 90}
    ) == 90.0


def test_frame_guards():
    with tempfile.TemporaryDirectory() as value:
        source = Path(value) / "frames"
        _frames(source, duplicate=True, cut=True)
        cuts, repeats = detect_frame_guards(source)
        assert 0 in repeats
        assert 2 in cuts


def test_output_size_preserves_aspect_and_supports_2k():
    info = type("Info", (), {"width": 1920, "height": 1080})()
    assert output_size(info, "original") == (1920, 1080)
    assert output_size(info, "1440p") == (2560, 1440)
    assert output_size(info, "2x") == (3840, 2160)
    assert output_size(info, "4x") == (7680, 4320)
    assert output_size(info, "1080p") == (1920, 1080)
    assert output_size(info, "4k") == (3840, 2160)
    assert output_size(info, "custom", 1000, 1000) == (1000, 562)


def test_ffmpeg_reports_real_frame_progress(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    source = _video(
        tmp_path / "progress.mp4", duration=2.0, size="1920x1080"
    )
    info = probe_video(source)
    frames_dir = tmp_path / "frames"
    extracted = []
    frames = extract_frames(
        source, frames_dir, info,
        progress=lambda done, total, stage:
        extracted.append((done, total, stage)),
    )
    assert extracted[0][2] == "extract"
    assert extracted[-1] == (len(frames), len(frames), "extract")
    assert any(0 < done < total for done, total, _stage in extracted)
    assert [done for done, _total, _stage in extracted] == sorted(
        done for done, _total, _stage in extracted
    )

    output = tmp_path / "encoded.mp4"
    encoded = []
    encode_frames(
        frames_dir, output, info.fps, source=source, info=info,
        duration=len(frames) / info.fps,
        progress=lambda done, total, stage:
        encoded.append((done, total, stage)),
    )
    assert probe_video(output).frame_count > 0
    assert encoded[0][2] == "encode"
    assert encoded[-1] == (len(frames), len(frames), "encode")
    assert any(0 < done < total for done, total, _stage in encoded)
    assert [done for done, _total, _stage in encoded] == sorted(
        done for done, _total, _stage in encoded
    )


def test_realcugan_runs_and_preserves_count(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    model = video_catalog.by_id("realcugan", "upscale")
    if not video_catalog.is_ready(model):
        print("SKIP: Real-CUGAN runtime missing")
        return
    source = tmp_path / "source"
    _frames(source, count=3)
    work = tmp_path / "work"
    work.mkdir()
    info = type("Info", (), {"width": 96, "height": 64, "fps": 24.0})()
    outcome = video_engines.run_realcugan(
        source, work, info, model,
        {
            "resolution": "2x", "strength": 1.0, "denoise": 1,
            "performance": "稳定",
        },
        gpu=True, log_path=tmp_path / "cugan.log",
    )
    output = sorted(Path(outcome.frames_dir).glob("*.png"))
    assert len(output) == 3
    assert Image.open(output[0]).size == (192, 128)
    assert "GPU" in outcome.backend or "CPU" in outcome.backend


def test_upscale_strength_and_denoise_change_real_frames(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    model = video_catalog.by_id("realcugan", "upscale")
    if not video_catalog.is_ready(model):
        print("SKIP: Real-CUGAN runtime missing")
        return
    source = tmp_path / "source"
    _frames(source, count=2, size=(96, 64))
    info = type("Info", (), {"width": 96, "height": 64, "fps": 24.0})()

    outputs = {}
    for name, strength, denoise in (
        ("plain", 0.0, 0),
        ("light", 0.3, 0),
        ("recommended", 0.7, 0),
        ("no_denoise", 1.0, 0),
        ("strong_denoise", 1.0, 3),
    ):
        work = tmp_path / name
        work.mkdir()
        outcome = video_engines.run_realcugan(
            source, work, info, model,
            {
                "resolution": "2x", "strength": strength,
                "denoise": denoise, "performance": "最强",
            },
            gpu=True, log_path=work / "cugan.log",
        )
        outputs[name] = sorted(
            Path(outcome.frames_dir).glob("*.png")
        )[0]

    first_source = sorted(source.glob("*.png"))[0]
    plain = np.asarray(Image.open(outputs["plain"]).convert("RGB"), dtype=int)
    expected_plain = np.asarray(
        Image.open(first_source).convert("RGB").resize(
            (192, 128), Image.Resampling.LANCZOS
        ),
        dtype=int,
    )
    assert np.array_equal(plain, expected_plain)
    no_denoise = np.asarray(
        Image.open(outputs["no_denoise"]).convert("RGB"), dtype=int
    )
    light = np.asarray(
        Image.open(outputs["light"]).convert("RGB"), dtype=int
    )
    recommended = np.asarray(
        Image.open(outputs["recommended"]).convert("RGB"), dtype=int
    )
    strong = np.asarray(
        Image.open(outputs["strong_denoise"]).convert("RGB"), dtype=int
    )
    assert not np.array_equal(plain, light)
    assert not np.array_equal(light, recommended)
    assert not np.array_equal(recommended, no_denoise)
    assert not np.array_equal(no_denoise, plain)
    assert not np.array_equal(no_denoise, strong)


def test_strength_levels_blend_real_pixels(tmp_path):
    source = tmp_path / "source"
    enhanced = tmp_path / "enhanced"
    source.mkdir(parents=True)
    enhanced.mkdir()
    original = Image.new("RGB", (8, 6), (40, 80, 120))
    model_output = Image.new("RGB", (32, 24), (220, 180, 100))
    original.save(source / "frame_00000001.png")
    model_output.save(enhanced / "frame_00000001.png")
    outputs = {}
    for strength in (0.3, 0.7, 1.0):
        target = tmp_path / f"out-{strength}"
        normalize_upscaled_frames(
            enhanced, source, target, (16, 12), strength=strength
        )
        outputs[strength] = np.asarray(
            Image.open(target / "frame_00000001.png").convert("RGB"),
            dtype=int,
        )
    assert not np.array_equal(outputs[0.3], outputs[0.7])
    assert not np.array_equal(outputs[0.7], outputs[1.0])
    assert np.all(outputs[0.3] != outputs[1.0])


def test_general_x4v3_onnx_is_real_model_inference(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    model = video_catalog.by_id("realesr-general-x4v3", "upscale")
    if not video_catalog.is_ready(model):
        print("SKIP: General x4v3 ONNX missing")
        return
    source = tmp_path / "source"
    _frames(source, count=2, size=(48, 36))
    work = tmp_path / "work"
    work.mkdir()
    info = type("Info", (), {"width": 48, "height": 36, "fps": 24.0})()
    dml = (
        sys.platform == "darwin"
        or (ort is not None and "DmlExecutionProvider" in ort.get_available_providers())
    )
    outcome = video_engines.run_onnx_superres(
        source, work, info, model,
        {
            "resolution": "original", "strength": 1.0,
            "performance": "稳定",
        },
        gpu=dml, dml_available=dml,
    )
    output = sorted(Path(outcome.frames_dir).glob("*.png"))
    assert len(output) == 2
    actual = np.asarray(Image.open(output[0]).convert("RGB"), dtype=np.int16)
    plain = np.asarray(Image.open(source / "frame_00000001.png"), dtype=np.int16)
    assert actual.shape == plain.shape
    assert float(np.mean(np.abs(actual - plain))) > 0.1
    assert any(
        name in outcome.backend for name in ("DirectML", "Core ML", "CPU")
    )


def test_full_pipeline_audio_and_export(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    model = video_catalog.by_id("vero-pro", "interpolate")
    if not video_catalog.is_ready(model):
        print("SKIP: RIFE runtime missing")
        return
    source = _video(tmp_path / "source.mp4", duration=0.55)
    info = probe_video(source)
    cache = VideoCache(tmp_path / "cache")
    results = []
    failures = []
    progress_events = []
    backends = []
    worker = VideoTaskWorker(
        source, info, "interpolate", model,
        {
            "factor": 2, "transition_protection": True,
            "duplicate_detection": True, "performance": "低显存",
            "gpu": False, "hardware": {"dml_available": False},
        },
        preview=False, cache=cache,
    )
    worker.progress.connect(
        lambda done, total, stage:
        progress_events.append((done, total, stage))
    )
    worker.active_backend.connect(backends.append)
    worker.result_ready.connect(results.append)
    worker.failed.connect(failures.append)
    worker.run()
    assert not failures, failures
    assert results and results[0]["complete"]
    assert backends and (
        "Vulkan" in backends[-1] or "CPU" in backends[-1]
    )
    assert progress_events[-1][2] == "verify"
    assert progress_events[-1][0] == progress_events[-1][1]
    assert any(stage == "encode" for _done, _total, stage in progress_events)
    output = probe_video(results[0]["path"])
    assert output.width == info.width and output.height == info.height
    assert output.audio_codec == "aac"
    assert output.frame_count > info.frame_count
    exported = tmp_path / "export.mp4"
    report = encode_export(
        results[0]["path"], exported, "h264", 2000, False,
        {"vendor": ""}, log_path=tmp_path / "export.log",
    )
    assert Path(report.path).is_file()
    assert probe_video(exported).audio_codec == "aac"

    cugan = video_catalog.by_id("realcugan", "upscale")
    if video_catalog.is_ready(cugan):
        session = VideoSession()
        session.import_video(source)
        session.complete("interpolate", results[0]["path"])
        handed_off = session.input_for("upscale")
        assert handed_off.label == "已补帧视频"
        up_payloads = []
        up_failures = []
        up_worker = VideoTaskWorker(
            Path(handed_off.path), handed_off.info, "upscale", cugan,
            {
                "resolution": "2x", "strength": 0.7, "denoise": 1,
                "performance": "低显存", "gpu": True,
                "hardware": {"dml_available": True},
            },
            preview=False, cache=cache,
        )
        up_worker.result_ready.connect(up_payloads.append)
        up_worker.failed.connect(up_failures.append)
        up_worker.run()
        assert not up_failures, up_failures
        assert up_payloads and up_payloads[0]["complete"]
        second = probe_video(up_payloads[0]["path"])
        assert second.width == info.width * 2
        assert second.height == info.height * 2
        assert second.audio_codec == "aac"
        session.complete("upscale", up_payloads[0]["path"])
        assert session.input_for("interpolate").label == "已超分视频"


def test_custom_fps_pipeline_preserves_audio_and_duration(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    model = video_catalog.by_id("vero-pro", "interpolate")
    if not video_catalog.is_ready(model):
        print("SKIP: RIFE runtime missing")
        return
    source = _video(
        tmp_path / "custom-source.mp4", duration=0.55, size="64x48", fps=24
    )
    info = probe_video(source)
    cache = VideoCache(tmp_path / "cache")
    results = []
    failures = []
    worker = VideoTaskWorker(
        source, info, "interpolate", model,
        {
            "factor": 0, "target_fps": 60,
            "transition_protection": True, "duplicate_detection": True,
            "performance": "最强", "gpu": True,
            "hardware": {"dml_available": False},
        },
        preview=False, cache=cache,
    )
    worker.result_ready.connect(results.append)
    worker.failed.connect(failures.append)
    worker.run()
    assert not failures, failures
    assert results
    result = probe_video(results[0]["path"])
    assert abs(result.fps - 60.0) < 0.2
    assert abs(result.duration - info.duration) < 0.08
    assert result.audio_codec == info.audio_codec
    assert result.frame_count > info.frame_count


def test_export_format_codec_and_bitrate_change_real_output(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    source = _video(
        tmp_path / "export-source.mp4", duration=0.35,
        size="64x48", fps=24,
    )
    hardware = {"vendor": "", "gpus": []}
    outputs = {}
    for name, codec, bitrate, extension in (
        ("h264-low", "h264", 1000, "mp4"),
        ("h264-high", "h264", 8000, "mp4"),
        ("h265", "h265", 4000, "mp4"),
        ("mkv", "h264", 4000, "mkv"),
    ):
        output = tmp_path / f"{name}.{extension}"
        report = encode_export(
            source, output, codec, bitrate, False, hardware,
            log_path=tmp_path / f"{name}.log",
        )
        outputs[name] = (output, report, probe_video(output))
    assert outputs["h264-low"][2].video_codec == "h264"
    assert outputs["h265"][2].video_codec == "hevc"
    assert outputs["mkv"][0].suffix == ".mkv"
    assert outputs["mkv"][2].audio_codec == "aac"
    assert outputs["h264-high"][0].stat().st_size > (
        outputs["h264-low"][0].stat().st_size
    )
    fallback = encode_export(
        source, tmp_path / "fallback.mp4", "h265", 4000, True,
        {"vendor": "nvidia", "gpus": []},
        log_path=tmp_path / "fallback.log",
    )
    assert Path(fallback.path).is_file()
    assert probe_video(fallback.path).video_codec == "hevc"


def test_two_second_preview_is_real_and_cache_only(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    model = video_catalog.by_id("vero-pro", "interpolate")
    if not video_catalog.is_ready(model):
        print("SKIP: RIFE runtime missing")
        return
    source = _video(
        tmp_path / "long.mp4", duration=2.3, size="64x48", fps=24
    )
    info = probe_video(source)
    cache = VideoCache(tmp_path / "cache")
    payloads = []
    failures = []
    worker = VideoTaskWorker(
        source, info, "interpolate", model,
        {
            "factor": 2, "transition_protection": True,
            "duplicate_detection": True, "performance": "稳定",
            "gpu": True, "hardware": {"dml_available": True},
        },
        preview=True, cache=cache, start_time=0.1,
    )
    worker.preview_ready.connect(payloads.append)
    worker.failed.connect(failures.append)
    worker.run()
    assert not failures, failures
    assert payloads
    payload = payloads[0]
    result = probe_video(payload["path"])
    assert abs(result.duration - 2.0) < 0.08
    assert result.frame_count >= 94
    assert result.width == info.width and result.height == info.height
    assert result.audio_codec == "aac"
    assert Path(payload["path"]).resolve().is_relative_to(
        (cache.root / "previews").resolve()
    )
    assert "已补帧视频" not in payload["path"]


def test_cancel_stops_engine_and_cleans_staging(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    model = video_catalog.by_id("vero-pro", "interpolate")
    if not video_catalog.is_ready(model):
        print("SKIP: RIFE runtime missing")
        return
    source = _video(
        tmp_path / "cancel.mp4", duration=2.3, size="64x48", fps=24
    )
    info = probe_video(source)
    cache = VideoCache(tmp_path / "cache")
    payloads = []
    cancelled = []
    worker = VideoTaskWorker(
        source, info, "interpolate", model,
        {
            "factor": 4, "transition_protection": True,
            "duplicate_detection": True, "performance": "稳定",
            "gpu": True, "hardware": {"dml_available": True},
        },
        preview=False, cache=cache,
    )
    worker.result_ready.connect(payloads.append)
    worker.cancelled.connect(lambda: cancelled.append(True))
    thread = threading.Thread(target=worker.run)
    thread.start()
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        staging = [
            path for path in (cache.root / "staging").iterdir()
            if path.is_dir()
        ]
        frames = sum(
            len(list((path / "source-frames").glob("*.png")))
            for path in staging
        )
        if frames >= 5:
            worker.cancel()
            break
        time.sleep(0.02)
    thread.join(12)
    assert not thread.is_alive()
    assert not payloads
    assert not list((cache.root / "complete").glob("*.mp4"))
    assert not list((cache.root / "previews").glob("*.mp4"))
    assert not any((cache.root / "staging").iterdir())


def test_batch_exports_every_item_and_keeps_only_final_handoff(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    model = video_catalog.by_id("vero-pro", "interpolate")
    if not video_catalog.is_ready(model):
        print("SKIP: RIFE runtime missing")
        return
    first = _video(tmp_path / "one.mp4", duration=0.35, size="64x48")
    second = _video(tmp_path / "two.mp4", duration=0.35, size="64x48")
    output_dir = tmp_path / "exports"
    cache = VideoCache(tmp_path / "cache")
    payloads = []
    failures = []
    worker = VideoBatchWorker(
        [first, second], "interpolate", model,
        {
            "factor": 2, "transition_protection": True,
            "duplicate_detection": True, "performance": "低显存",
            "gpu": False, "format": "mp4", "codec": "h264",
            "bitrate": 1500, "out_dir": str(output_dir),
        },
        cache, {"dml_available": False},
    )
    worker.result_ready.connect(payloads.append)
    worker.failed.connect(failures.append)
    worker.run()
    assert not failures, failures
    exports = sorted(output_dir.glob("*_补帧.mp4"))
    assert len(exports) == 2
    assert payloads and Path(payloads[0]["exported_path"]) in exports
    complete = list((cache.root / "complete").glob("*.mp4"))
    assert len(complete) == 1
    assert Path(payloads[0]["path"]) == complete[0].resolve()


def test_macos_zero_png_streaming_and_handoff(tmp_path):
    if sys.platform != "darwin":
        return
    model = video_catalog.by_id("realesr-animevideov3", "upscale")
    if not video_engines.can_stream_macos_upscale(model):
        print("SKIP: macOS Core ML video helper not configured")
        return
    from PySide6.QtCore import Qt

    tmp_path.mkdir(parents=True, exist_ok=True)
    source = _video(tmp_path / "src.mp4", duration=0.4, size="160x96", fps=10)
    info = probe_video(source)
    cache = VideoCache(tmp_path / "cache")

    # 1. Full zero-PNG streaming upscale preserves exact frame count and audio
    payloads, failures = [], []
    worker = VideoTaskWorker(
        source, info, "upscale", model,
        {
            "resolution": "2x", "strength": 0.7, "performance": "稳定",
            "gpu": True, "hardware": {"dml_available": True},
        },
        preview=False, cache=cache,
    )
    worker.result_ready.connect(payloads.append)
    worker.failed.connect(failures.append)
    worker.run()
    assert not failures and payloads, failures
    out_info = probe_video(payloads[0]["path"])
    assert (out_info.width, out_info.height) == (320, 192)
    assert out_info.frame_count == info.frame_count
    assert out_info.audio_codec == "aac"
    assert "Core ML" in payloads[0]["backend"]
    assert not any((cache.root / "staging").iterdir())

    # 2. Honest CPU-only mode reporting
    cpu_out = tmp_path / "cpu.mp4"
    cpu_seen = []
    cpu_oc = video_engines.run_macos_stream_upscale(
        source, cpu_out, info, model,
        {"resolution": "2x", "strength": 1.0, "performance": "低显存"},
        gpu=False, backend_callback=cpu_seen.append, log_dir=tmp_path / "cpu_log",
    )
    assert cpu_oc.backend == "CPU" and all(b == "CPU" for b in cpu_seen)
    assert probe_video(cpu_out).frame_count == info.frame_count

    # 3. Mid-stream cancellation cleans up all outputs and staging
    long_src = _video(tmp_path / "long_stream.mp4", duration=1.5, size="320x180", fps=20)
    long_info = probe_video(long_src)
    c_cache = VideoCache(tmp_path / "cancel_cache")
    c_res, c_fail, c_cancelled = [], [], []
    cw = VideoTaskWorker(
        long_src, long_info, "upscale", model,
        {
            "resolution": "2x", "strength": 0.7, "performance": "最强",
            "gpu": True, "hardware": {"dml_available": True},
        },
        preview=False, cache=c_cache,
    )
    cw.result_ready.connect(c_res.append, Qt.DirectConnection)
    cw.failed.connect(c_fail.append, Qt.DirectConnection)
    cw.cancelled.connect(lambda: c_cancelled.append(True), Qt.DirectConnection)
    cw.progress.connect(
        lambda done, _total, _st: cw.cancel() if done >= 2 else None,
        Qt.DirectConnection,
    )
    th = threading.Thread(target=cw.run)
    th.start()
    th.join(15)
    assert not th.is_alive()
    assert not c_res and not c_fail and c_cancelled
    assert not list((c_cache.root / "complete").glob("*.mp4"))
    assert not any((c_cache.root / "staging").iterdir())


def main():
    with tempfile.TemporaryDirectory() as value:
        root = Path(value)
        test_cache_isolation_and_active_lease(root / "cache-case")
        test_cache_clean_keeps_displayed_preview(root / "protected-cache-case")
        test_session_only_hands_off_complete_results(root / "session-case")
        test_rife_returns_real_interpolated_frames(root / "rife-case")
        test_interpolation_guards_and_performance_reach_real_engine(
            root / "guard-option-case"
        )
        test_frame_guards()
        test_interpolation_fps_modes_are_real_targets()
        test_output_size_preserves_aspect_and_supports_2k()
        test_ffmpeg_reports_real_frame_progress(
            root / "ffmpeg-progress-case"
        )
        test_realcugan_runs_and_preserves_count(root / "cugan-case")
        test_upscale_strength_and_denoise_change_real_frames(
            root / "upscale-options-case"
        )
        test_strength_levels_blend_real_pixels(root / "strength-case")
        test_general_x4v3_onnx_is_real_model_inference(root / "onnx-case")
        test_full_pipeline_audio_and_export(root / "full-case")
        test_custom_fps_pipeline_preserves_audio_and_duration(
            root / "custom-fps-case"
        )
        test_export_format_codec_and_bitrate_change_real_output(
            root / "export-options-case"
        )
        test_two_second_preview_is_real_and_cache_only(root / "preview-case")
        test_cancel_stops_engine_and_cleans_staging(root / "cancel-case")
        test_batch_exports_every_item_and_keeps_only_final_handoff(
            root / "batch-case"
        )
        test_macos_zero_png_streaming_and_handoff(
            root / "macos-stream-case"
        )
    print("video core ok")


if __name__ == "__main__":
    main()
