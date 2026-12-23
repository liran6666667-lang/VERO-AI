"""Bridge the unchanged Qt widgets to the bundled arm64 image processor."""
import json
import os
import platform
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from PySide6.QtCore import QThread, Signal

CONTENTS = Path(sys.executable).resolve().parent.parent
FROZEN = getattr(sys, "frozen", False)
HELPER = (CONTENTS / "MacOS" / "VEROEngine" if FROZEN else
          Path(os.environ.get("VERO_HELPER", "VEROEngine")).resolve())
RESOURCES = CONTENTS / "Resources" if FROZEN else HELPER.parent.parent / "Resources"
EXTERNAL = Path.home() / "Library/Application Support/VERO/Models"
MODES = {"realesrgan-x4plus": "general", "realesrgan-anime": "anime",
         "realesrgan-x2plus": "light", "drunet-color": "clean",
         "drunet-jpeg": "jpeg", "scunet-real": "photo",
         "gfpgan": "portrait", "codeformer": "codeformer", "quick": "quick"}


def hardware():
    def query(key, default):
        try:
            return subprocess.check_output(["/usr/sbin/sysctl", "-n", key],
                                           text=True, timeout=3).strip()
        except (OSError, subprocess.SubprocessError):
            return default
    name = query("machdep.cpu.brand_string", "Apple Silicon")
    cores = os.cpu_count()
    memory = int(query("hw.memsize", "0")) // 2**30
    # The original 3.0 controls use "dml" as the accelerated segment ID.
    # It maps to Core ML .all on the Mac, never to a Windows provider.
    return {"cpu": {"name": name, "cores": cores, "threads": cores},
            "gpus": [{"name": name, "vram_gb": memory, "driver": None}],
            "dml_available": platform.machine() == "arm64", "recommended": "dml",
            "providers": ["CoreMLExecutionProvider", "CPUExecutionProvider"]}


def mode_for(model):
    if model["id"] == "gfpgan" and (EXTERNAL / "gfpgan.onnx").is_file():
        return "gfpgan"
    return MODES[model["id"]]


def ready(model):
    mode = mode_for(model)
    if mode in ("gfpgan", "codeformer"):
        return any((root / (mode + ".onnx")).is_file()
                   for root in (RESOURCES / "Models", EXTERNAL))
    resource = {"portrait": "light", "jpeg": "clean"}.get(mode, mode)
    return not FROZEN or (RESOURCES / "Models" / (resource + ".mlmodelc")).is_dir()


class Worker(QThread):
    tile_progress = Signal(int, int)
    active_backend = Signal(str)
    result_ready = Signal(str)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, file, options, model, source_image=None, parent=None):
        super().__init__(parent)
        self.src = Path(file).resolve()
        self.options = options
        self.mode = mode_for(model)
        self.edited = source_image
        self.stop = threading.Event()
        self.proc = None

    def cancel(self):
        self.stop.set()
        if self.proc is not None:
            try:
                self.proc.terminate()
            except ProcessLookupError:
                pass

    def run(self):
        try:
            with tempfile.TemporaryDirectory(prefix="vero-") as work:
                self._process(Path(work))
        except Exception as exc:
            if self.stop.is_set():
                self.cancelled.emit()
            else:
                self.failed.emit(str(exc))

    def _process(self, work):
        opt = self.options
        edit = ""
        if self.edited is not None:
            edit = str(work / "edited.png")
            self.edited.save(edit, compress_level=1)
        if self.stop.is_set():
            self.cancelled.emit()
            return
        if opt["strength"] <= 0:
            self.active_backend.emit("CPU（原图）")
        elif opt["backend"] == "cpu":
            self.active_backend.emit("CPU")
        else:
            self.active_backend.emit("Core ML 自动")
        args = [str(HELPER), str(self.src), edit, self.mode, str(opt["strength"]),
                str(opt["scale"]), {"tiff": "tif"}.get(opt["fmt"], opt["fmt"]),
                "cpu" if opt["backend"] == "cpu" else "auto",
                str(opt.get("out_dir") or self.src.parent), str(opt["tile"])]
        result, error = None, None
        with subprocess.Popen(args, stdout=subprocess.PIPE, encoding="utf-8",
                              stdin=subprocess.DEVNULL) as process:
            self.proc = process
            if self.stop.is_set():
                self.cancel()
            for line in process.stdout:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if "progress" in event:
                    self.tile_progress.emit(event["progress"], 1000)
                if "result" in event:
                    result = event["result"]
                if "error" in event:
                    error = event["error"]
            code = process.wait()
            self.proc = None
        if result:
            self.result_ready.emit(result)
        elif self.stop.is_set() or code == 2:
            self.cancelled.emit()
        elif code or error:
            self.failed.emit(error or f"图像处理未完成（{code}），请尝试低显存模式。")
        else:
            self.failed.emit("未收到图像结果，请重新尝试。")
