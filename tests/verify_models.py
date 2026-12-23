"""Functional checks for DRUNet (denoise/JPEG) and SCUNet (real denoise)."""

import io
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import models  # noqa: E402
from app.engine import Engine  # noqa: E402
from app.face_engine import FaceEnhancer  # noqa: E402


def psnr(a, b):
    mse = np.mean((np.asarray(a, np.float32) - np.asarray(b, np.float32)) ** 2)
    return 10 * np.log10(255 ** 2 / max(mse, 1e-9))


def clean_image(w=192, h=128):
    y, x = np.mgrid[0:h, 0:w]
    arr = np.stack([(50 + 160 * x / w), (70 + 120 * y / h),
                    (120 + 100 * (x + y) / (w + h))], -1).astype(np.uint8)
    im = Image.fromarray(arr, "RGB")
    d = ImageDraw.Draw(im)
    d.ellipse((40, 24, 110, 94), fill=(230, 230, 232))
    d.rectangle((120, 40, 170, 90), fill=(30, 30, 34))
    return im


def run(model, image, noise_level, backend="cpu"):
    eng = Engine(str(ROOT / "models" / model), out_scale=1, backend=backend,
                 tile=64 if "drunet" in model else 128,
                 margin=16, noise_level=noise_level,
                 align=8 if "drunet" in model else 1)
    eng.load()
    return eng.enhance(image, 1), eng.active_backend


def verify_four_scale_models():
    src = clean_image(64, 48)
    for meta in models.CATALOG:
        if meta.get("face"):
            continue
        eng = Engine(
            str(models.onnx_path(meta)),
            out_scale=meta["scale"],
            backend="dml",
            tile=32 if meta["scale"] > 1 else 64,
            margin=16,
            unshuffle=meta.get("unshuffle", 1),
            noise_level=meta.get("noise_level"),
            align=meta.get("align", 1),
            fixed=meta.get("fixed"),
            fixed_margin=meta.get("fixed_margin", 16),
        )
        eng.load()
        out = eng.enhance(src, 4)
        assert out.size == (src.width * 4, src.height * 4), (
            meta["id"], out.size)
        assert np.asarray(out).std() > 1
        print(f"{meta['id']}[{eng.active_backend}] 4x ok")


def verify_face_models():
    sample = ROOT / "work" / "facedl" / "lena.jpg"
    if not sample.exists():
        print("SKIP: face sample not found")
        return
    image = Image.open(sample).convert("RGB")
    for model_id, kind in (("gfpgan", "gfpgan"), ("codeformer", "codeformer")):
        meta = models.by_id(model_id)
        eng = FaceEnhancer(
            kind, str(models.onnx_path(meta)),
            str(models.face_detector_path()),
            backend="dml", dml_available=True, strength=0.7)
        eng.load()
        out = eng.enhance(image, 1)
        assert out.size == image.size, (model_id, out.size)
        assert np.asarray(out).std() > 1
        print(f"{model_id}[{eng.active_backend}] face ok")


def main():
    clean = clean_image()
    rng = np.random.default_rng(7)
    noisy = Image.fromarray(np.clip(
        np.asarray(clean, np.float32)
        + rng.normal(0, 15, (clean.height, clean.width, 3)), 0, 255).astype(np.uint8))
    denoised, backend = run("drunet-color.onnx", noisy, 15 / 255)
    before, after = psnr(clean, noisy), psnr(clean, denoised)
    assert after - before > 10, (before, after)
    print(f"drunet[{backend}]: {before:.2f} -> {after:.2f} dB")

    buf = io.BytesIO()
    clean.save(buf, "JPEG", quality=15)
    buf.seek(0)
    blocked = Image.open(buf).convert("RGB")
    fixed, _ = run("drunet-color.onnx", blocked, 25 / 255)
    before, after = psnr(clean, blocked), psnr(clean, fixed)
    assert after > before + 1, (before, after)
    print(f"drunet jpeg q15: {before:.2f} -> {after:.2f} dB")

    noisy2 = Image.fromarray(np.clip(
        np.asarray(clean, np.float32)
        + rng.normal(0, 10, (clean.height, clean.width, 3)), 0, 255).astype(np.uint8))
    scunet, backend = run("scunet-real.onnx", noisy2, None, backend="dml")
    before, after = psnr(clean, noisy2), psnr(clean, scunet)
    assert after - before > 8, (before, after)
    print(f"scunet[{backend}]: {before:.2f} -> {after:.2f} dB")
    verify_four_scale_models()
    verify_face_models()
    print("all model checks ok")


if __name__ == "__main__":
    main()
