"""YOLOv8n object detector using lightweight ONNX Runtime (with PyTorch fallback)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import List

import numpy as np
from PIL import Image

from .config import (
    DEFAULT_CONFIDENCE,
    DEFAULT_IMG_SIZE,
    DEFAULT_IOU,
    YOLO_ONNX_PATH,
    YOLO_WEIGHTS_PATH,
)

COCO_CLASSES: dict[int, str] = {
    0: "person", 1: "bicycle", 2: "car", 3: "motorcycle", 4: "airplane",
    5: "bus", 6: "train", 7: "truck", 8: "boat", 9: "traffic light",
    10: "fire hydrant", 11: "stop sign", 12: "parking meter", 13: "bench",
    14: "bird", 15: "cat", 16: "dog", 17: "horse", 18: "sheep", 19: "cow",
    20: "elephant", 21: "bear", 22: "zebra", 23: "giraffe", 24: "backpack",
    25: "umbrella", 26: "handbag", 27: "tie", 28: "suitcase", 29: "frisbee",
    30: "skis", 31: "snowboard", 32: "sports ball", 33: "kite", 34: "baseball bat",
    35: "baseball glove", 36: "skateboard", 37: "surfboard", 38: "tennis racket",
    39: "bottle", 40: "wine glass", 41: "cup", 42: "fork", 43: "knife",
    44: "spoon", 45: "bowl", 46: "banana", 47: "apple", 48: "sandwich",
    49: "orange", 50: "broccoli", 51: "carrot", 52: "hot dog", 53: "pizza",
    54: "donut", 55: "cake", 56: "chair", 57: "couch", 58: "potted plant",
    59: "bed", 60: "dining table", 61: "toilet", 62: "tv", 63: "laptop",
    64: "mouse", 65: "remote", 66: "keyboard", 67: "cell phone", 68: "microwave",
    69: "oven", 70: "toaster", 71: "sink", 72: "refrigerator", 73: "book",
    74: "clock", 75: "vase", 76: "scissors", 77: "teddy bear", 78: "hair drier",
    79: "toothbrush",
}


@dataclass
class RawDetection:
    """Single bounding-box detection produced by YOLOv8."""

    class_id: int
    label: str
    confidence: float
    bbox: tuple[float, float, float, float]  # x1, y1, x2, y2 in pixels


def _nms_boxes(
    boxes: np.ndarray,
    scores: np.ndarray,
    class_ids: np.ndarray,
    iou_threshold: float,
) -> list[int]:
    """Class-aware greedy Non-Maximum Suppression in pure NumPy."""
    if len(boxes) == 0:
        return []

    # Offset boxes by class_id so NMS only suppresses overlapping same-class detections.
    max_coord = float(np.max(boxes)) + 1.0
    offsets = class_ids.astype(np.float32) * max_coord
    adj_boxes = boxes + offsets[:, None]

    x1 = adj_boxes[:, 0]
    y1 = adj_boxes[:, 1]
    x2 = adj_boxes[:, 2]
    y2 = adj_boxes[:, 3]
    areas = np.maximum(0.0, x2 - x1) * np.maximum(0.0, y2 - y1)

    order = scores.argsort()[::-1]
    keep: list[int] = []

    while order.size > 0:
        i = int(order[0])
        keep.append(i)
        if order.size == 1:
            break

        rest = order[1:]
        xx1 = np.maximum(x1[i], x1[rest])
        yy1 = np.maximum(y1[i], y1[rest])
        xx2 = np.minimum(x2[i], x2[rest])
        yy2 = np.minimum(y2[i], y2[rest])

        inter = np.maximum(0.0, xx2 - xx1) * np.maximum(0.0, yy2 - yy1)
        union = areas[i] + areas[rest] - inter
        ious = np.where(union > 0.0, inter / union, 0.0)
        order = rest[ious <= iou_threshold]

    return keep


class ObjectDetector:
    """Loads and runs YOLOv8n object detection via ONNX Runtime (or PyTorch fallback)."""

    def __init__(
        self,
        onnx_path: Path = YOLO_ONNX_PATH,
        weights_path: Path = YOLO_WEIGHTS_PATH,
    ) -> None:
        self.names: dict[int, str] = COCO_CLASSES
        self._backend = "onnx"
        self._session = None
        self._input_name = ""
        self._torch_model = None

        if onnx_path.exists():
            import onnxruntime as ort

            self.weights_path = onnx_path
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 2
            self._session = ort.InferenceSession(
                str(onnx_path),
                sess_options=opts,
                providers=["CPUExecutionProvider"],
            )
            self._input_name = self._session.get_inputs()[0].name
            self._backend = "onnx"
        elif weights_path.exists():
            from ultralytics import YOLO

            self.weights_path = weights_path
            self._torch_model = YOLO(str(weights_path))
            self.names = self._torch_model.names
            self._backend = "torch"
        else:
            raise FileNotFoundError(
                f"Neither {onnx_path} nor {weights_path} was found."
            )

    def _detect_onnx(
        self,
        frame_bgr: np.ndarray,
        conf: float,
        iou: float,
        imgsz: int,
    ) -> List[RawDetection]:
        orig_h, orig_w = frame_bgr.shape[:2]
        frame_rgb = frame_bgr[:, :, ::-1]

        # Letterbox resize to imgsz x imgsz while preserving aspect ratio
        scale = min(imgsz / orig_w, imgsz / orig_h)
        new_w = int(round(orig_w * scale))
        new_h = int(round(orig_h * scale))
        pad_x = (imgsz - new_w) / 2.0
        pad_y = (imgsz - new_h) / 2.0

        pil_img = Image.fromarray(frame_rgb).resize((new_w, new_h), Image.BILINEAR)
        canvas = Image.new("RGB", (imgsz, imgsz), (114, 114, 114))
        canvas.paste(pil_img, (int(round(pad_x)), int(round(pad_y))))

        blob = np.asarray(canvas, dtype=np.float32) / 255.0
        blob = np.transpose(blob, (2, 0, 1))[None, ...]  # 1 x 3 x H x W

        outputs = self._session.run(None, {self._input_name: blob})
        preds = np.squeeze(outputs[0], axis=0).T  # (8400, 84)

        scores_mat = preds[:, 4:]
        class_ids = np.argmax(scores_mat, axis=1)
        confidences = scores_mat[np.arange(len(preds)), class_ids]

        mask = confidences >= conf
        if not np.any(mask):
            return []

        preds = preds[mask]
        class_ids = class_ids[mask]
        confidences = confidences[mask]

        cx, cy, bw, bh = preds[:, 0], preds[:, 1], preds[:, 2], preds[:, 3]
        x1 = np.clip((cx - bw / 2.0 - pad_x) / scale, 0.0, float(orig_w))
        y1 = np.clip((cy - bh / 2.0 - pad_y) / scale, 0.0, float(orig_h))
        x2 = np.clip((cx + bw / 2.0 - pad_x) / scale, 0.0, float(orig_w))
        y2 = np.clip((cy + bh / 2.0 - pad_y) / scale, 0.0, float(orig_h))

        boxes = np.stack([x1, y1, x2, y2], axis=1).astype(np.float32)
        keep = _nms_boxes(boxes, confidences.astype(np.float32), class_ids, iou)

        detections: List[RawDetection] = []
        for idx in keep:
            cid = int(class_ids[idx])
            bx1, by1, bx2, by2 = (float(v) for v in boxes[idx])
            detections.append(
                RawDetection(
                    class_id=cid,
                    label=str(self.names.get(cid, f"object_{cid}")),
                    confidence=round(float(confidences[idx]), 4),
                    bbox=(bx1, by1, bx2, by2),
                )
            )
        return detections

    def detect(
        self,
        frame_bgr: np.ndarray,
        conf: float = DEFAULT_CONFIDENCE,
        iou: float = DEFAULT_IOU,
        imgsz: int = DEFAULT_IMG_SIZE,
    ) -> List[RawDetection]:
        """Run object detection on a BGR frame and return structured detections."""
        if self._backend == "onnx":
            return self._detect_onnx(frame_bgr, conf=conf, iou=iou, imgsz=imgsz)

        results = self._torch_model.predict(
            source=frame_bgr,
            conf=conf,
            iou=iou,
            imgsz=imgsz,
            verbose=False,
        )
        if not results:
            return []
        result = results[0]
        if result.boxes is None or len(result.boxes) == 0:
            return []

        detections: List[RawDetection] = []
        boxes_xyxy = result.boxes.xyxy.cpu().numpy()
        confs = result.boxes.conf.cpu().numpy()
        cls_ids = result.boxes.cls.cpu().numpy().astype(int)

        for xyxy, score, cid in zip(boxes_xyxy, confs, cls_ids):
            x1, y1, x2, y2 = (float(v) for v in xyxy)
            label = str(self.names.get(int(cid), f"object_{cid}"))
            detections.append(
                RawDetection(
                    class_id=int(cid),
                    label=label,
                    confidence=round(float(score), 4),
                    bbox=(x1, y1, x2, y2),
                )
            )
        return detections
