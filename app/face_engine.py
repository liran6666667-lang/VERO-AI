"""Face restoration pipeline: SCRFD detect, 5-point align, GFPGAN/CodeFormer ONNX."""

from pathlib import Path

import numpy as np
import onnxruntime as ort
from PIL import Image, ImageDraw, ImageFilter

from .engine import CancelledError


class FaceNotFoundError(Exception):
    pass


_FACE_TEMPLATE = np.array([
    [192.98138, 239.94708],
    [318.90277, 240.19360],
    [256.63416, 314.01935],
    [201.26117, 371.41043],
    [313.08905, 371.15118],
], dtype=np.float64)

_SESSIONS = {}


def _session(path, providers):
    key = (str(path), tuple(providers))
    sess = _SESSIONS.get(key)
    if sess is None:
        sess = ort.InferenceSession(str(path), providers=list(providers))
        _SESSIONS[key] = sess
    return sess


def _estimate_affine(src, dst):
    src = np.asarray(src, dtype=np.float64)
    dst = np.asarray(dst, dtype=np.float64)
    a = np.pad(src, ((0, 0), (0, 1)), constant_values=1.0)
    coeff, *_ = np.linalg.lstsq(a, dst, rcond=None)
    return tuple(float(v) for v in coeff.T.reshape(-1))


def _iou(box, other):
    x1 = max(box[0], other[0])
    y1 = max(box[1], other[1])
    x2 = min(box[2], other[2])
    y2 = min(box[3], other[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    area = (box[2] - box[0]) * (box[3] - box[1])
    area_other = (other[2] - other[0]) * (other[3] - other[1])
    return inter / max(1e-9, area + area_other - inter)


def _nms(dets, threshold):
    keep = []
    while len(dets):
        best = dets[0]
        keep.append(best)
        dets = [d for d in dets[1:] if _iou(best["box"], d["box"]) < threshold]
    return keep


def _distance2bbox(points, distance):
    return np.stack([
        points[:, 0] - distance[:, 0],
        points[:, 1] - distance[:, 1],
        points[:, 0] + distance[:, 2],
        points[:, 1] + distance[:, 3],
    ], axis=-1)


def _distance2kps(points, distance):
    preds = []
    for i in range(0, distance.shape[1], 2):
        preds.append(points[:, i % 2] + distance[:, i])
        preds.append(points[:, i % 2 + 1] + distance[:, i + 1])
    return np.stack(preds, axis=-1)


class FaceEnhancer:
    """Detects and restores faces, then scales the whole image to target size."""

    def __init__(self, kind, model_path, detector_path, backend="dml",
                 dml_available=True, strength=1.0):
        self.kind = kind
        self.path = Path(model_path)
        self.detector_path = Path(detector_path)
        self.backend = backend
        self.dml_available = dml_available
        self.strength = float(strength)
        self.active_backend = None

    def load(self):
        self._detector = _session(self.detector_path, ("CPUExecutionProvider",))
        providers = ("DmlExecutionProvider", "CPUExecutionProvider") \
            if self.backend == "dml" and self.dml_available \
            else ("CPUExecutionProvider",)
        try:
            self._enhancer = _session(self.path, providers)
        except Exception:
            if providers[0] == "DmlExecutionProvider":
                self._enhancer = _session(self.path, ("CPUExecutionProvider",))
            else:
                raise
        self.active_backend = self._enhancer.get_providers()[0]

    def enhance(self, image, target_scale, progress=None, cancel=None):
        target_scale = max(1, int(target_scale))
        image = image.convert("RGB").copy()
        detections = self._detect(image)
        if not detections:
            raise FaceNotFoundError("未检测到人脸，请换一张包含清晰人脸的图片。")
        total = len(detections)
        if progress is not None:
            progress(0, total)
        for done, det in enumerate(detections, 1):
            if cancel is not None and cancel.is_set():
                raise CancelledError()
            self._restore_one(image, det)
            if progress is not None:
                progress(done, total)
        size = (image.width * target_scale, image.height * target_scale)
        if image.size != size:
            image = image.resize(size, Image.LANCZOS)
        return image

    def _detect(self, image):
        src = image.convert("RGB")
        max_side = 640
        scale = min(1.0, max_side / max(src.width, src.height))
        resized_w = max(32, round(src.width * scale))
        resized_h = max(32, round(src.height * scale))
        small = src.resize((resized_w, resized_h), Image.BILINEAR)
        arr = np.asarray(small, dtype=np.float32).transpose(2, 0, 1)[None]
        arr = (arr - 127.5) / 128.0
        pad_h = (-resized_h) % 32
        pad_w = (-resized_w) % 32
        if pad_h or pad_w:
            arr = np.pad(arr, ((0, 0), (0, 0), (0, pad_h), (0, pad_w)))
        requested = []
        for stride in (8, 16, 32):
            requested.extend((
                f"score_{stride}", f"box_{stride}", f"lmk5pt_{stride}"))
        outputs = self._detector.run(
            requested, {self._detector.get_inputs()[0].name: arr})
        input_h, input_w = arr.shape[2:]
        dets = []
        for idx, stride in enumerate((8, 16, 32)):
            height, width = input_h // stride, input_w // stride
            anchors = np.stack(
                np.mgrid[:height, :width][::-1], axis=-1
            ).astype(np.float32)
            anchors = (anchors * stride).reshape(-1, 2)
            anchors = np.stack([anchors] * 2, axis=1).reshape(-1, 2)
            raw_scores = outputs[idx * 3].reshape(-1)
            raw_boxes = outputs[idx * 3 + 1].reshape(-1, 4)
            raw_kps = outputs[idx * 3 + 2].reshape(-1, 10)
            boxes = _distance2bbox(anchors, raw_boxes)
            kps = _distance2kps(anchors, raw_kps).reshape(-1, 5, 2)
            dets.extend(_detections(boxes, kps, raw_scores,
                                    resized_w, resized_h,
                                    src.width, src.height))
        dets.sort(key=lambda d: d["score"], reverse=True)
        return _nms(dets, 0.35)

    def _restore_one(self, image, det):
        x1, y1, x2, y2 = det["box"]
        width, height = x2 - x1, y2 - y1
        side = max(width, height) * 1.3
        cx = (x1 + x2) / 2
        cy = (y1 + y2) / 2
        left = int(max(0, cx - side / 2))
        top = int(max(0, cy - side / 2))
        right = int(min(image.width, left + side))
        bottom = int(min(image.height, top + side))
        left = int(min(left, max(0, image.width - side)))
        top = int(min(top, max(0, image.height - side)))
        crop = image.crop((left, top, right, bottom))
        local = det["kps"] - np.array([left, top], dtype=np.float32)
        forward = _estimate_affine(local, _FACE_TEMPLATE)
        restored = self._run(crop)
        if self.strength < 1.0:
            base = crop.resize((512, 512), Image.LANCZOS)
            restored = Image.blend(base, restored, self.strength)
        mask = Image.new("L", (512, 512), 0)
        draw = ImageDraw.Draw(mask)
        draw.ellipse((78, 40, 434, 472), fill=255)
        mask = mask.filter(ImageFilter.GaussianBlur(8))
        inv_mask = mask.transform(
            crop.size, Image.AFFINE, forward, Image.BILINEAR, fillcolor=0)
        patched = crop.copy()
        patched.paste(restored.resize(crop.size, Image.BICUBIC), (0, 0), inv_mask)
        image.paste(patched, (left, top))

    def _run(self, crop):
        small = crop.resize((512, 512), Image.LANCZOS)
        arr = np.asarray(small, dtype=np.float32).transpose(2, 0, 1)[None]
        arr = (arr / 255.0 - 0.5) / 0.5
        if self.kind == "codeformer":
            fidelity = np.array([1.0 - self.strength * 0.7], dtype=np.float64)
            outputs = self._enhancer.run(None, {"x": arr, "w": fidelity})
            restored = outputs[0][0]
        else:
            restored = self._enhancer.run(None, {"input": arr})[0][0]
        restored = np.clip((restored + 1.0) / 2.0, 0.0, 1.0)
        restored = (restored * 255.0).round().astype(np.uint8).transpose(1, 2, 0)
        return Image.fromarray(restored, "RGB")


def _detections(boxes, kps, scores, resized_w, resized_h, src_w, src_h):
    dets = []
    sx = src_w / resized_w
    sy = src_h / resized_h
    for box, kp, score in zip(boxes, kps, scores):
        if float(score) < 0.55:
            continue
        x1, y1 = box[0] * sx, box[1] * sy
        x2, y2 = box[2] * sx, box[3] * sy
        if x2 <= x1 or y2 <= y1:
            continue
        dets.append({
            "box": (x1, y1, x2, y2),
            "kps": kp * np.array([sx, sy], dtype=np.float32),
            "score": float(score),
        })
    return dets
