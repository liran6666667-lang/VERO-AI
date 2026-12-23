"""Real-ESRGAN (RRDBNet) ONNX inference with tiling, overlap and strength blend."""

from pathlib import Path

import numpy as np
import onnxruntime as ort
from PIL import Image


class CancelledError(Exception):
    pass


_SESSION_CACHE = {}


def _session(path, providers):
    key = (str(path), tuple(providers))
    sess = _SESSION_CACHE.get(key)
    if sess is None:
        sess = ort.InferenceSession(str(path), providers=list(providers))
        _SESSION_CACHE[key] = sess
    return sess


class Engine:
    """Runs a scale-aware ONNX enhancer on DML or CPU, tile by tile."""

    def __init__(self, onnx_path, out_scale, backend="dml", dml_available=True,
                 tile=128, margin=16, strength=1.0, unshuffle=1,
                 noise_level=None, align=1, fixed=None, fixed_margin=16):
        self.path = Path(onnx_path)
        self.out_scale = int(out_scale)
        self.unshuffle = int(unshuffle)
        # x2plus feeds a 12-channel pixel-unshuffled input, so its conv-space scale is 4.
        self.model_scale = self.out_scale * self.unshuffle
        self.noise_level = noise_level
        self.align = max(1, int(align))
        self.backend = backend
        self.dml_available = dml_available
        if fixed:  # window-attention models export one fixed tile size
            margin = int(fixed_margin)
            tile = int(fixed) - 2 * margin
        # Models with stride/downsample layers need windows aligned to the stride.
        self.tile = max(self.align, int(tile) // self.align * self.align)
        self.margin = int(margin) // self.align * self.align
        self.strength = float(strength)
        self.active_backend = None

    def load(self):
        if self.backend == "dml" and self.dml_available:
            providers = ("DmlExecutionProvider", "CPUExecutionProvider")
        else:
            providers = ("CPUExecutionProvider",)
        try:
            self._sess = _session(self.path, providers)
        except Exception:
            if providers[0] == "DmlExecutionProvider":
                self._sess = _session(self.path, ("CPUExecutionProvider",))
            else:
                raise
        self._providers = tuple(providers)
        self.active_backend = self._sess.get_providers()[0]

    def release(self):
        self._sess = None
        providers = getattr(self, "_providers", None)
        if providers is not None:
            _SESSION_CACHE.pop((str(self.path), providers), None)
        self.active_backend = None

    def enhance(self, image, target_scale, progress=None, cancel=None) -> Image.Image:
        target_scale = max(1, int(target_scale))
        src = image.convert("RGB")
        alpha = image.getchannel("A") if "A" in image.getbands() else None
        size = (src.width * target_scale, src.height * target_scale)
        arr = np.asarray(src, dtype=np.float32) / 255.0
        out = self._run(arr, progress, cancel)
        img = Image.fromarray((np.clip(out, 0, 1) * 255).round().astype(np.uint8), "RGB")
        if img.size != size:
            img = img.resize(size, Image.LANCZOS)
        if self.strength < 1.0:
            base = np.asarray(src.resize(size, Image.LANCZOS), dtype=np.float32)
            img = Image.fromarray(
                np.clip(base * (1 - self.strength) + np.asarray(img, np.float32) * self.strength,
                        0, 255).round().astype(np.uint8), "RGB")
        if alpha is not None:
            img.putalpha(alpha.resize(size, Image.LANCZOS))
        return img

    def _run(self, arr, progress, cancel):
        h, w = arr.shape[:2]
        us = self.unshuffle
        s = self.out_scale
        ms = self.model_scale
        h0, w0 = h + (-h) % us, w + (-w) % us
        if h0 != h or w0 != w:
            arr = np.pad(arr, ((0, h0 - h), (0, w0 - w), (0, 0)), mode="symmetric")
        x = self._unshuffle(arr) if us > 1 else arr
        tile, margin = self.tile, self.margin
        xh, xw = x.shape[:2]
        hp, wp = (-xh) % tile, (-xw) % tile
        x = np.pad(x, ((0, hp), (0, wp), (0, 0)), mode="symmetric")
        ph, pw = x.shape[:2]
        x = np.pad(x, ((margin, margin), (margin, margin), (0, 0)), mode="symmetric")
        out = np.empty((ph * ms, pw * ms, 3), dtype=np.float32)
        total = (ph // tile) * (pw // tile)
        if progress is not None:
            progress(0, total)
        done = 0
        mss = margin * ms
        for y in range(0, ph, tile):
            for x0 in range(0, pw, tile):
                if cancel is not None and cancel.is_set():
                    raise CancelledError()
                win = x[y:y + tile + 2 * margin, x0:x0 + tile + 2 * margin]
                xr = self._to_input(win)
                res = self._sess.run(None, {"input": xr})[0][0]
                res = np.transpose(res, (1, 2, 0))
                out[y * ms:(y + tile) * ms, x0 * ms:(x0 + tile) * ms] = \
                    res[mss:mss + tile * ms, mss:mss + tile * ms]
                done += 1
                if progress is not None:
                    progress(done, total)
        return out[: h * s, : w * s]

    def _to_input(self, win):
        if self.noise_level is not None:  # DRUNet takes an extra sigma-map channel
            h, w = win.shape[:2]
            win = np.concatenate(
                [win, np.full((h, w, 1), self.noise_level, np.float32)], axis=2)
        return np.transpose(win, (2, 0, 1))[None]

    @staticmethod
    def _unshuffle(x):
        """(h,w,3) -> (h/2,w/2,12), same channel order as torch pixel_unshuffle(2)."""
        h, w, _ = x.shape
        return (x.reshape(h // 2, 2, w // 2, 2, 3)
                .transpose(0, 2, 1, 3, 4)
                .transpose(0, 1, 4, 2, 3)
                .reshape(h // 2, w // 2, 12))
