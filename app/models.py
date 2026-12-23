"""Model catalog and readiness checks."""

import sys
from .paths import app_root

MODELS_DIR = app_root() / "models"
MODEL_ICONS_DIR = app_root() / "app" / "assets" / "model_icons"

CATALOG = [
    {"id": "realesrgan-x4plus", "name": "VERO 通用增强", "scale": 4,
     "file": "realesrgan-x4plus.onnx"},
    {"id": "realesrgan-anime", "name": "VERO 动漫增强", "scale": 4,
     "file": "realesrgan-anime.onnx"},
    {"id": "realesrgan-x2plus", "name": "VERO 轻量放大", "scale": 2,
     "file": "realesrgan-x2plus.onnx", "unshuffle": 2},
    {"id": "drunet-color", "name": "VERO 智能去噪", "scale": 1,
     "file": "drunet-color.onnx", "noise_level": 15 / 255.0, "align": 8},
    {"id": "drunet-jpeg", "name": "VERO 去压缩痕迹", "scale": 1,
     "file": "drunet-color.onnx", "noise_level": 25 / 255.0, "align": 8},
    {"id": "scunet-real", "name": "VERO 实拍降噪", "scale": 1,
     "file": "scunet-real.onnx", "fixed": 160, "fixed_margin": 16},
    {"id": "gfpgan", "name": "VERO 人像修复", "scale": 1,
     "file": "gfpgan.onnx", "face": "gfpgan"},
    {"id": "codeformer", "name": "VERO 人像修复 Pro", "scale": 1,
     "file": "codeformer.onnx", "face": "codeformer"},
]


if sys.platform == "darwin":
    CATALOG.append({"id": "quick", "name": "VERO 快速增强", "scale": 4})


def by_id(model_id):
    return next((m for m in CATALOG if m["id"] == model_id), None)


def onnx_path(model):
    return MODELS_DIR / model["file"]


def face_detector_path():
    return MODELS_DIR / "face_det_10g.onnx"


def icon_path(model):
    if model["id"] == "quick":
        return MODEL_ICONS_DIR / "realesrgan-x4plus.png"
    return MODEL_ICONS_DIR / f"{model['id']}.png"


def is_ready(model):
    if sys.platform == "darwin":
        from .mac_runtime import ready
        return ready(model)
    if not onnx_path(model).exists():
        return False
    return not model.get("face") or face_detector_path().exists()
