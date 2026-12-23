"""Background processing thread for one enhancement task."""

import threading
import traceback
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from . import models, pipeline
from .engine import CancelledError, Engine
from .face_engine import FaceEnhancer


class Worker(QThread):
    tile_progress = Signal(int, int)
    active_backend = Signal(str)
    result_ready = Signal(str)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, file, options, model, source_image=None, parent=None):
        super().__init__(parent)
        self._file = Path(file)
        self._options = options
        self._model = model
        self._source_image = source_image.copy() if source_image else None
        self._cancel = threading.Event()

    def cancel(self):
        self._cancel.set()

    def run(self):
        if self._model.get("face"):
            engine = FaceEnhancer(
                self._model["face"],
                str(models.onnx_path(self._model)),
                str(models.face_detector_path()),
                backend=self._options["backend"],
                dml_available=self._options["dml_available"],
                strength=self._options["strength"],
            )
        else:
            engine = Engine(
                str(models.onnx_path(self._model)),
                out_scale=self._model["scale"],
                backend=self._options["backend"],
                dml_available=self._options["dml_available"],
                tile=self._options["tile"],
                margin=self._options["margin"],
                strength=self._options["strength"],
                unshuffle=self._model.get("unshuffle", 1),
                noise_level=self._model.get("noise_level"),
                align=self._model.get("align", 1),
                fixed=self._model.get("fixed"),
                fixed_margin=self._model.get("fixed_margin", 16),
            )
        try:
            engine.load()
        except Exception as exc:
            self.failed.emit(f"引擎启动失败：{exc}")
            return
        requested_gpu = (
            self._options.get("backend") == "dml"
            and self._options.get("dml_available")
        )
        directml = engine.active_backend == "DmlExecutionProvider"
        if directml:
            label = (
                "DirectML GPU · 人脸检测 CPU"
                if self._model.get("face") else "DirectML GPU"
            )
        elif requested_gpu:
            label = "CPU 回退（DirectML 不可用）"
        else:
            label = "CPU"
        self.active_backend.emit(label)

        out_dir = self._options.get("out_dir")
        if self._cancel.is_set():
            self.cancelled.emit()
            return
        try:
            original = pipeline.load_image(self._file)
            exif, icc = pipeline.source_metadata(original)
            src = self._source_image if self._source_image is not None else original
            progress_total = 1

            def report_tile(done, total):
                nonlocal progress_total
                progress_total = max(1, total)
                if done >= total and total > 1:
                    done = total - 1
                self.tile_progress.emit(done, total)

            result = engine.enhance(
                src, self._options["scale"],
                progress=report_tile, cancel=self._cancel)
            dest = pipeline.output_path(
                self._file, out_dir or self._file.parent, self._options["fmt"])
            pipeline.save_image(result, exif, icc, dest, self._options["fmt"])
            self.tile_progress.emit(progress_total, progress_total)
            self.result_ready.emit(str(dest))
        except CancelledError:
            self.cancelled.emit()
        except Exception as exc:
            self.failed.emit(f"{exc}\n{traceback.format_exc(limit=2)}")
        finally:
            if hasattr(engine, "release"):
                engine.release()
