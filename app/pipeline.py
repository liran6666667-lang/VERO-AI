"""Image IO, metadata preservation, format conversion and non-overwriting saves."""

from pathlib import Path
import sys

from PIL import Image, ImageOps

INPUT_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
FORMATS = {
    "png": ("PNG", "png"),
    "jpg": ("JPEG", "jpg"),
    "webp": ("WEBP", "webp"),
    "tiff": ("TIFF", "tif"),
}


if sys.platform == "darwin":
    from pillow_heif import register_heif_opener
    register_heif_opener()
    INPUT_EXTS.update({".heic", ".heif"})
    FORMATS["heic"] = ("HEIF", "heic")


def is_supported(path) -> bool:
    return Path(path).suffix.lower() in INPUT_EXTS


def load_image(path) -> Image.Image:
    with Image.open(path) as im:
        im.load()
        return ImageOps.exif_transpose(im)


def source_metadata(im: Image.Image) -> tuple[bytes | None, bytes | None]:
    try:
        ex = im.getexif()
        ex.pop(274, None)  # orientation was already applied by exif_transpose
        exif = ex.tobytes() or None
    except Exception:
        exif = None
    icc = im.info.get("icc_profile")
    return exif, icc


def output_path(src, out_dir, fmt) -> Path:
    out_dir = Path(out_dir)
    stem = Path(src).stem + "_vero"
    out = out_dir / f"{stem}.{FORMATS[fmt][1]}"
    n = 2
    while out.exists():
        out = out_dir / f"{stem}_{n}.{FORMATS[fmt][1]}"
        n += 1
    return out


DEFAULT_QUALITY = 95


def save_image(img, exif, icc, out_path, fmt):
    pil_fmt, _ = FORMATS[fmt]
    if pil_fmt == "JPEG" and img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    kwargs = {"format": pil_fmt}
    if icc:
        kwargs["icc_profile"] = icc
    if fmt in ("jpg", "webp"):
        kwargs["quality"] = DEFAULT_QUALITY
    if fmt in ("jpg", "webp", "tiff") and exif:
        kwargs["exif"] = exif
    img.save(out_path, **kwargs)
