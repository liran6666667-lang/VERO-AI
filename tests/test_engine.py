"""Engine and pipeline self-checks (run: .venv python -m pytest tests -q, or directly)."""

import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import models, pipeline  # noqa: E402
from app.engine import Engine  # noqa: E402


def _gradient(w=96, h=64):
    y, x = np.mgrid[0:h, 0:w]
    arr = np.stack([
        (x / w * 255).astype(np.uint8),
        (y / h * 255).astype(np.uint8),
        ((x + y) / (w + h) * 255).astype(np.uint8),
    ], axis=-1)
    return Image.fromarray(arr, "RGB")


def test_engine_cpu(tmp_path=None):
    m = models.by_id("realesrgan-x4plus")
    path = models.onnx_path(m)
    if not path.exists():
        print("SKIP: model not downloaded")
        return
    eng = Engine(str(path), out_scale=4, backend="cpu", tile=32, margin=8)
    eng.load()
    progress_events = []
    out = eng.enhance(
        _gradient(), 4,
        progress=lambda done, total: progress_events.append((done, total)))
    assert out.size == (384, 256)
    assert progress_events[0][0] == 0
    assert progress_events[-1][0] == progress_events[-1][1]
    arr = np.asarray(out)
    assert arr.shape == (256, 384, 3)
    # A real enhancement must differ from a plain nearest/box upscale.
    plain = _gradient().resize((384, 256), Image.LANCZOS)
    diff = np.abs(arr.astype(int) - np.asarray(plain).astype(int)).mean()
    assert diff > 1.0, f"output looks like a plain resize, diff={diff:.2f}"


def test_strength_zero_equals_plain_upscale():
    m = models.by_id("realesrgan-x4plus")
    path = models.onnx_path(m)
    if not path.exists():
        print("SKIP: model not downloaded")
        return
    src = _gradient()
    eng = Engine(str(path), out_scale=4, backend="cpu", tile=32, margin=8, strength=0.0)
    eng.load()
    out = eng.enhance(src, 4)
    plain = np.asarray(src.resize((384, 256), Image.LANCZOS))
    assert np.abs(np.asarray(out).astype(int) - plain.astype(int)).max() <= 1


def test_strength_changes_real_output_and_preserves_rgba_alpha():
    m = models.by_id("realesrgan-x4plus")
    path = models.onnx_path(m)
    if not path.exists():
        print("SKIP: model not downloaded")
        return
    rgb = _gradient(16, 12)
    alpha = Image.linear_gradient("L").resize(rgb.size)
    src = rgb.copy()
    src.putalpha(alpha)
    full = Engine(
        str(path), out_scale=4, backend="cpu", tile=32, margin=8, strength=1.0
    )
    low = Engine(
        str(path), out_scale=4, backend="cpu", tile=32, margin=8, strength=0.3
    )
    full.load()
    low.load()
    full_out = full.enhance(src, 4)
    low_out = low.enhance(src, 4)
    assert np.abs(
        np.asarray(full_out.convert("RGB"), dtype=int)
        - np.asarray(low_out.convert("RGB"), dtype=int)
    ).mean() > 0.5
    expected_alpha = alpha.resize(full_out.size, Image.LANCZOS)
    assert np.array_equal(np.asarray(full_out.getchannel("A")),
                          np.asarray(expected_alpha))
    assert np.array_equal(np.asarray(low_out.getchannel("A")),
                          np.asarray(expected_alpha))


def test_all_target_scales_for_native_engine_scales():
    src = _gradient(18, 12)
    for native_scale in (1, 2, 4):
        eng = Engine("unused.onnx", out_scale=native_scale)

        def fake_run(arr, progress, cancel):
            return np.repeat(np.repeat(arr, native_scale, axis=0),
                             native_scale, axis=1)

        eng._run = fake_run
        for target_scale in (1, 2, 3, 4):
            out = eng.enhance(src, target_scale)
            assert out.size == (src.width * target_scale,
                                src.height * target_scale), (
                                    native_scale, target_scale, out.size)
            assert out.width >= src.width and out.height >= src.height


def test_real_engine_supports_all_four_target_scales():
    m = models.by_id("realesrgan-x4plus")
    path = models.onnx_path(m)
    if not path.exists():
        print("SKIP: model not downloaded")
        return
    src = _gradient(16, 12)
    eng = Engine(
        str(path), out_scale=4, backend="cpu", tile=32, margin=8, strength=1.0
    )
    eng.load()
    sizes = []
    for scale in (1, 2, 3, 4):
        out = eng.enhance(src, scale)
        assert out.size == (src.width * scale, src.height * scale)
        sizes.append(out.size)
    assert len(set(sizes)) == 4


def test_gpu_toggle_changes_actual_onnx_provider():
    import onnxruntime as ort

    m = models.by_id("realesrgan-x4plus")
    path = models.onnx_path(m)
    if not path.exists():
        print("SKIP: model not downloaded")
        return
    cpu = Engine(str(path), out_scale=4, backend="cpu", tile=32)
    cpu.load()
    assert cpu.active_backend == "CPUExecutionProvider"
    cpu.release()
    if "DmlExecutionProvider" not in ort.get_available_providers():
        return
    gpu = Engine(
        str(path), out_scale=4, backend="dml",
        dml_available=True, tile=32,
    )
    gpu.load()
    assert gpu.active_backend == "DmlExecutionProvider"
    gpu.release()


def test_every_output_format_writes_the_requested_file(tmp_path):
    src = _gradient(12, 8)
    for fmt, suffix, expected in (
        ("png", ".png", "PNG"),
        ("jpg", ".jpg", "JPEG"),
        ("webp", ".webp", "WEBP"),
        ("tiff", ".tif", "TIFF"),
    ):
        target = tmp_path / f"out{suffix}"
        pipeline.save_image(src, None, None, target, fmt)
        with Image.open(target) as saved:
            assert saved.format == expected
            assert saved.size == src.size


def test_output_never_overwrites(tmp_path):
    src = tmp_path / "a.png"
    _gradient(16, 16).save(src)
    first = pipeline.output_path(src, tmp_path, "png")
    first.write_bytes(b"x")
    second = pipeline.output_path(src, tmp_path, "png")
    assert first.name == "a_vero.png"
    assert second.name == "a_vero_2.png"


def test_rgba_can_save_as_jpeg(tmp_path):
    out = tmp_path / "rgba.jpg"
    src = Image.new("RGBA", (12, 8), (30, 80, 140, 128))
    pipeline.save_image(src, None, None, out, "jpg")
    with Image.open(out) as saved:
        assert saved.mode == "RGB"
        assert saved.size == (12, 8)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        test_output_never_overwrites(Path(tmp))
        test_rgba_can_save_as_jpeg(Path(tmp))
        test_engine_cpu()
        test_strength_zero_equals_plain_upscale()
        test_strength_changes_real_output_and_preserves_rgba_alpha()
        test_all_target_scales_for_native_engine_scales()
        test_real_engine_supports_all_four_target_scales()
        test_gpu_toggle_changes_actual_onnx_provider()
        test_every_output_format_writes_the_requested_file(Path(tmp))
        print("all ok")
