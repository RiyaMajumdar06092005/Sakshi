"""YOLOv8 object detection wrapper using backend/models/yolov8n.pt."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import List

import numpy as np
from ultralytics import YOLO

from .config import DEFAULT_CONFIDENCE, DEFAULT_IMG_SIZE, DEFAULT_IOU, YOLO_WEIGHTS_PATH


@dataclass
class RawDetection:
    """Single bounding-box detection produced by YOLOv8."""

    class_id: int
    label: str
    confidence: float
    bbox: tuple[float, float, float, float]  # x1, y1, x2, y2 in pixels


class ObjectDetector:
    """Loads and runs YOLOv8n object detection on BGR image frames."""

    def __init__(self, weights_path: Path = YOLO_WEIGHTS_PATH) -> None:
        if not weights_path.exists():
            raise FileNotFoundError(f"YOLOv8 weights not found at {weights_path}")
        self.weights_path = weights_path
        self.model = YOLO(str(weights_path))
        self.names: dict[int, str] = self.model.names

    def detect(
        self,
        frame_bgr: np.ndarray,
        conf: float = DEFAULT_CONFIDENCE,
        iou: float = DEFAULT_IOU,
        imgsz: int = DEFAULT_IMG_SIZE,
    ) -> List[RawDetection]:
        """Run object detection on a BGR frame and return structured detections."""
        results = self.model.predict(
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
