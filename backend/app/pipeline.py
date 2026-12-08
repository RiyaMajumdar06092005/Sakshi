"""End-to-end frame processing pipeline: detection + direction + distance + reasoning."""

from __future__ import annotations

import base64
import io
import time
from typing import Optional

import numpy as np
from PIL import Image

from .config import DEFAULT_CONFIDENCE, DEFAULT_HORIZONTAL_FOV_DEG
from .depth_estimator import DistanceEstimator
from .detector import ObjectDetector
from .direction_engine import compute_direction
from .reasoning import (
    AlertDeduplicator,
    EnrichedDetection,
    build_scene_summary,
    enrich_detection,
)


def decode_image_bytes(raw_bytes: bytes) -> Optional[np.ndarray]:
    """Decode JPEG/PNG bytes into a BGR ndarray using Pillow."""
    if not raw_bytes:
        return None
    try:
        img = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
        rgb = np.asarray(img, dtype=np.uint8)
        return rgb[:, :, ::-1].copy()
    except Exception:
        return None


def decode_base64_image(data_url: str) -> Optional[np.ndarray]:
    """Decode a base64 image string (with or without data URL prefix) to BGR ndarray."""
    if not data_url:
        return None
    payload = data_url.split(",", 1)[1] if "," in data_url else data_url
    try:
        raw_bytes = base64.b64decode(payload)
    except Exception:
        return None
    return decode_image_bytes(raw_bytes)


class VisionPipeline:
    """Thread-safe/reusable pipeline for live frame analysis."""

    def __init__(self) -> None:
        self.detector = ObjectDetector()
        self.distance_estimator = DistanceEstimator()
        self.latest_detections: list[dict] = []

    def process_frame(
        self,
        frame_bgr: np.ndarray,
        conf: float = DEFAULT_CONFIDENCE,
        fov_deg: float = DEFAULT_HORIZONTAL_FOV_DEG,
        deduplicator: Optional[AlertDeduplicator] = None,
    ) -> dict:
        """Run object detection, direction, distance, and context reasoning on one frame."""
        t0 = time.perf_counter()
        frame_height, frame_width = frame_bgr.shape[:2]

        self.distance_estimator.horizontal_fov_deg = fov_deg
        raw_detections = self.detector.detect(frame_bgr, conf=conf)

        enriched: list[EnrichedDetection] = []
        for det in raw_detections:
            direction = compute_direction(
                bbox=det.bbox,
                frame_width=frame_width,
                frame_height=frame_height,
                horizontal_fov_deg=fov_deg,
            )
            depth = self.distance_estimator.estimate_object_distance(
                label=det.label,
                bbox=det.bbox,
                frame_width=frame_width,
                frame_height=frame_height,
            )
            enriched.append(
                enrich_detection(
                    label=det.label,
                    confidence=det.confidence,
                    bbox=det.bbox,
                    frame_width=frame_width,
                    frame_height=frame_height,
                    direction=direction,
                    depth=depth,
                )
            )

        # Sort highest priority first (closest + centered)
        enriched.sort(key=lambda item: item.priority, reverse=True)

        spoken_alert = ""
        if deduplicator is not None and enriched:
            fresh_alerts = deduplicator.filter_new_alerts(enriched)
            if fresh_alerts:
                spoken_alert = build_scene_summary(fresh_alerts, max_items=2)

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        objects_payload = [item.to_dict() for item in enriched]
        self.latest_detections = objects_payload

        highest_urgency = enriched[0].distance if enriched else "clear"

        return {
            "frame_width": frame_width,
            "frame_height": frame_height,
            "inference_ms": elapsed_ms,
            "total_objects": len(objects_payload),
            "highest_urgency": highest_urgency,
            "scene_summary": build_scene_summary(enriched, max_items=3),
            "spoken_alert": spoken_alert,
            "objects": objects_payload,
        }
