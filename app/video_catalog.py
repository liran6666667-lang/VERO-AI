"""Video model catalog and runtime discovery."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from .paths import app_root


VIDEO_RUNTIME = app_root() / "runtime" / "video" / (
    "macos" if sys.platform == "darwin" else "windows"
)
VIDEO_MODELS_DIR = app_root() / "models"
VIDEO_MODEL_ICONS_DIR = app_root() / "app" / "assets" / "model_icons"


INTERPOLATION_MODELS = [
    {
        "id": "vero-pro",
        "name": "VERO Pro",
        "version": "4.6",
        "engine": "rife",
        "model_dir": "VERO Pro",
        "compat_dir": "rife-v4.6",
        "scenes": ("真人", "3D动漫", "2D 动漫", "游戏"),
        "factors": (2, 4),
        "custom_fps": True,
        "backends": ("Vulkan", "CPU"),
        "source": "https://github.com/hzwer/Practical-RIFE",
        "runtime_source": "https://github.com/nihui/rife-ncnn-vulkan",
        "license": "MIT",
        "commercial": "允许商业使用；保留上游版权与许可声明。",
        "quality": "保真型光流插帧，适合实拍、影视和 3D 动画。",
        "parameters": "2× / 4× / 自定义目标帧率；转场与重复帧保护。",
        "requirements": "Vulkan GPU 约 1–2 GB 显存；CPU 模式约 1 GB 内存。",
    },
    {
        "id": "vero-plus",
        "name": "VERO Plus",
        "version": "1.8",
        "engine": "rife",
        "model_dir": "VERO Plus",
        "compat_dir": "rife-anime",
        "scenes": ("2D 动漫", "游戏"),
        "factors": (2,),
        "custom_fps": False,
        "backends": ("Vulkan", "CPU"),
        "source": "https://github.com/hzwer/Practical-RIFE",
        "runtime_source": "https://github.com/nihui/rife-ncnn-vulkan",
        "license": "MIT",
        "commercial": "允许商业使用；保留上游版权与许可声明。",
        "quality": "针对平涂线条和动漫运动优化，减少边缘拖影。",
        "parameters": "支持 2×；4×与自定义目标帧率请选择 VERO Pro。",
        "requirements": "Vulkan GPU 约 1–2 GB 显存；CPU 模式约 1 GB 内存。",
    },
]


UPSCALE_MODELS = [
    {
        "id": "realesrgan-x4plus",
        "name": "VERO 3D",
        "version": "0.1.0",
        "engine": "realesrgan",
        "model_name": "realesrgan-x4plus",
        "icon": "vero-3d.png",
        "scenes": ("真人", "3D动漫", "游戏"),
        "native_scale": 4,
        "denoise": False,
        "backends": ("Vulkan", "CPU"),
        "source": "https://github.com/xinntao/Real-ESRGAN",
        "runtime_source": "https://github.com/xinntao/Real-ESRGAN-ncnn-vulkan",
        "license": "BSD-3-Clause",
        "commercial": "允许商业使用；保留 BSD 版权与免责声明。",
        "quality": "细节与保真平衡，适合真人、影视和 3D动漫。",
        "parameters": "修复强度混合；原分辨率至 4× 目标尺寸。",
        "requirements": "Vulkan GPU 约 2–4 GB 显存；CPU 模式更慢。",
    },
    {
        "id": "realesr-general-x4v3",
        "name": "VERO 通用增强",
        "version": "3.0",
        "engine": "onnx",
        "model_file": "realesr-general-x4v3.onnx",
        "icon": "realesrgan-x4plus.png",
        "scenes": ("真人", "3D动漫", "游戏"),
        "native_scale": 4,
        "denoise": False,
        "backends": ("DirectML", "Core ML", "CPU"),
        "source": "https://github.com/xinntao/Real-ESRGAN",
        "license": "BSD-3-Clause",
        "commercial": "允许商业使用；保留 BSD 版权与免责声明。",
        "quality": "轻量快速，适合作为通用视频增强的提速选项。",
        "parameters": "修复强度混合；DirectML / Core ML / CPU 自动回退。",
        "requirements": "约 0.5–1 GB 显存或内存；支持动态分块。",
    },
    {
        "id": "realesr-animevideov3",
        "name": "VERO 轻量",
        "version": "3.0",
        "engine": "realesrgan",
        "model_name": "realesr-animevideov3",
        "icon": "vero-light.png",
        "scenes": ("2D 动漫", "游戏"),
        "native_scale": 4,
        "denoise": False,
        "backends": ("Vulkan", "CPU"),
        "source": "https://github.com/xinntao/Real-ESRGAN",
        "runtime_source": "https://github.com/xinntao/Real-ESRGAN-ncnn-vulkan",
        "license": "BSD-3-Clause",
        "commercial": "允许商业使用；保留 BSD 版权与免责声明。",
        "quality": "面向动漫视频的轻量模型，线条清楚且处理较快。",
        "parameters": "修复强度混合；原分辨率至 4× 目标尺寸。",
        "requirements": "Vulkan GPU 约 1–2 GB 显存；CPU 模式更慢。",
    },
    {
        "id": "realcugan",
        "name": "VERO 2D",
        "version": "models-se",
        "engine": "realcugan",
        "model_dir": "models-se",
        "icon": "realcugan.png",
        "scenes": ("2D 动漫", "游戏"),
        "native_scale": 4,
        "denoise": True,
        "backends": ("Vulkan", "CPU"),
        "source": "https://github.com/bilibili/ailab/tree/main/Real-CUGAN",
        "runtime_source": "https://github.com/nihui/realcugan-ncnn-vulkan",
        "license": "MIT",
        "commercial": "允许商业使用；保留 MIT 版权与许可声明。",
        "quality": "动漫线条锐利，降噪档位可调；强降噪可能抹平细微纹理。",
        "parameters": "修复强度、0–3 级降噪；原分辨率至 4×。",
        "requirements": "Vulkan GPU 约 1–3 GB 显存；CPU 模式更慢。",
    },
]


def by_id(model_id: str, operation: str):
    catalog = (
        INTERPOLATION_MODELS if operation == "interpolate" else UPSCALE_MODELS
    )
    return next((model for model in catalog if model["id"] == model_id), None)


def models_for(operation: str):
    catalog = (
        INTERPOLATION_MODELS if operation == "interpolate" else UPSCALE_MODELS
    )
    return [model for model in catalog if is_ready(model)]


def recommended_model(operation: str, scene: str) -> str:
    if operation == "interpolate":
        return "vero-plus" if scene in ("2D 动漫", "游戏") else "vero-pro"
    if scene in ("2D 动漫", "游戏"):
        return "realesr-animevideov3"
    return "realesrgan-x4plus"


def _executable(relative: str) -> Path:
    override = os.environ.get("VERO_VIDEO_RUNTIME")
    root = Path(override) if override else VIDEO_RUNTIME
    suffix = ".exe" if os.name == "nt" else ""
    if relative.endswith(suffix) or relative.endswith(".exe") or not suffix:
        return root / relative
    return root / f"{relative}{suffix}"


def runtime_path(model: dict) -> Path:
    engine = model["engine"]
    if engine == "rife":
        return _executable("rife/rife-ncnn-vulkan")
    if engine == "realcugan":
        return _executable("realcugan/realcugan-ncnn-vulkan")
    if engine == "realesrgan":
        return _executable("realesrgan/realesrgan-ncnn-vulkan")
    return VIDEO_MODELS_DIR / model["model_file"]


def icon_path(model: dict):
    name = model.get("icon")
    return VIDEO_MODEL_ICONS_DIR / name if name else None


def model_path(model: dict) -> Path:
    engine = model["engine"]
    if engine == "rife":
        return runtime_path(model).parent / model["model_dir"]
    if engine == "realcugan":
        return runtime_path(model).parent / model["model_dir"]
    if engine == "realesrgan":
        return runtime_path(model).parent / "models"
    return runtime_path(model)


def is_ready(model: dict) -> bool:
    if sys.platform == "darwin" and model["engine"] == "onnx":
        try:
            from .mac_runtime import ready

            return ready({"id": "quick"})
        except Exception:
            return False
    executable = runtime_path(model)
    data = model_path(model)
    if not executable.exists() or not data.exists():
        return False
    if model["engine"] == "realesrgan":
        names = {
            model["model_name"],
            f"{model['model_name']}-x4",
        }
        return (
            any((data / f"{name}.param").exists()
                and (data / f"{name}.bin").exists() for name in names)
        )
    if model["engine"] in ("rife", "realcugan"):
        return any(data.glob("*.param"))
    return True


def available_backends(model: dict, gpu_available: bool):
    if model["engine"] in ("rife", "realcugan", "realesrgan"):
        return ("Vulkan", "CPU") if gpu_available else ("CPU",)
    if sys.platform == "darwin":
        try:
            from .mac_runtime import ready

            if ready({"id": model["id"]}):
                return ("Core ML",)
        except Exception:
            pass
    return ("DirectML", "CPU") if gpu_available else ("CPU",)


def ffmpeg_tool(name: str) -> Path | None:
    env = os.environ.get(f"VERO_{name.upper()}")
    candidates = [Path(env)] if env else []
    candidates.extend(
        [
            VIDEO_RUNTIME / "ffmpeg" / "bin" / f"{name}.exe",
            VIDEO_RUNTIME / "ffmpeg" / "bin" / name,
            VIDEO_RUNTIME / "ffmpeg" / f"{name}.exe",
            VIDEO_RUNTIME / "ffmpeg" / name,
        ]
    )
    found = shutil.which(name)
    if found:
        candidates.append(Path(found))
    return next((path for path in candidates if path.is_file()), None)
