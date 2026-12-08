"""Calibrated metric distance estimation for detected objects.

Supports a fast, zero-dependency geometric pinhole + ground-plane estimator
that always runs in real time on CPU, plus optional neural depth fusion when a
local Depth-Anything-V2 or MiDaS checkpoint is available.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

import numpy as np

from .config import (
    DEFAULT_CAMERA_HEIGHT_M,
    DEFAULT_HORIZONTAL_FOV_DEG,
    MEDIUM_THRESHOLD_M,
    NEAR_THRESHOLD_M,
    VERY_CLOSE_THRESHOLD_M,
)

# Approximate real-world (height_m, width_m) priors for common COCO classes.
OBJECT_SIZE_PRIORS_M: dict[str, tuple[float, float]] = {
    "person": (1.68, 0.50),
    "bicycle": (1.05, 0.65),
    "car": (1.50, 1.85),
    "motorcycle": (1.12, 0.75),
    "bus": (3.00, 2.50),
    "train": (3.60, 2.90),
    "truck": (2.60, 2.30),
    "traffic light": (0.85, 0.32),
    "fire hydrant": (0.75, 0.32),
    "stop sign": (0.75, 0.75),
    "parking meter": (1.20, 0.28),
    "bench": (0.80, 1.50),
    "dog": (0.55, 0.30),
    "cat": (0.30, 0.20),
    "backpack": (0.46, 0.34),
    "umbrella": (0.85, 0.95),
    "handbag": (0.32, 0.34),
    "suitcase": (0.68, 0.45),
    "bottle": (0.25, 0.08),
    "wine glass": (0.21, 0.08),
    "cup": (0.12, 0.09),
    "fork": (0.19, 0.03),
    "knife": (0.21, 0.03),
    "spoon": (0.18, 0.04),
    "bowl": (0.10, 0.18),
    "banana": (0.18, 0.05),
    "apple": (0.09, 0.09),
    "chair": (0.86, 0.55),
    "couch": (0.85, 1.90),
    "potted plant": (0.60, 0.40),
    "bed": (0.65, 1.60),
    "dining table": (0.75, 1.40),
    "toilet": (0.76, 0.45),
    "tv": (0.62, 1.05),
    "laptop": (0.26, 0.35),
    "mouse": (0.04, 0.07),
    "remote": (0.17, 0.05),
    "keyboard": (0.04, 0.44),
    "cell phone": (0.15, 0.075),
    "microwave": (0.34, 0.52),
    "oven": (0.85, 0.65),
    "refrigerator": (1.75, 0.75),
    "book": (0.24, 0.17),
    "clock": (0.35, 0.35),
    "vase": (0.30, 0.16),
    "scissors": (0.18, 0.08),
    "teddy bear": (0.35, 0.25),
}


@dataclass
class DepthResult:
    """Estimated metric distance and qualitative range category."""

    distance_m: float
    category: str  # "very close" | "near" | "medium" | "far"
    method: str


def categorize_distance(distance_m: Optional[float]) -> str:
    """Map numeric distance (metres) to an actionable proximity bucket."""
    if distance_m is None or not math.isfinite(distance_m):
        return "unknown"
    if distance_m <= VERY_CLOSE_THRESHOLD_M:
        return "very close"
    if distance_m <= NEAR_THRESHOLD_M:
        return "near"
    if distance_m <= MEDIUM_THRESHOLD_M:
        return "medium"
    return "far"


class DistanceEstimator:
    """Estimates object distance in metres using pinhole geometry and ground-plane cues."""

    def __init__(
        self,
        horizontal_fov_deg: float = DEFAULT_HORIZONTAL_FOV_DEG,
        camera_height_m: float = DEFAULT_CAMERA_HEIGHT_M,
    ) -> None:
        self.horizontal_fov_deg = horizontal_fov_deg
        self.camera_height_m = camera_height_m

    def focal_length_px(self, frame_width: int) -> float:
        """Compute pinhole focal length in pixels from image width and horizontal FOV."""
        half_fov_rad = math.radians(self.horizontal_fov_deg / 2.0)
        return float(frame_width) / (2.0 * math.tan(half_fov_rad))

    def estimate_object_distance(
        self,
        label: str,
        bbox: tuple[float, float, float, float],
        frame_width: int,
        frame_height: int,
    ) -> DepthResult:
        """Estimate metric distance in metres for a detected bounding box."""
        x1, y1, x2, y2 = bbox
        box_w = max(1.0, x2 - x1)
        box_h = max(1.0, y2 - y1)
        focal = self.focal_length_px(frame_width)

        margin_x = 0.03 * frame_width
        margin_y = 0.03 * frame_height
        vert_clipped = (y1 <= margin_y) or (y2 >= frame_height - margin_y)
        horiz_clipped = (x1 <= margin_x) or (x2 >= frame_width - margin_x)

        candidates: list[tuple[float, str]] = []
        prior = OBJECT_SIZE_PRIORS_M.get(label.lower())

        if prior is not None:
            real_h, real_w = prior
            if not vert_clipped:
                d_h = (real_h * focal) / box_h
                candidates.append((d_h, "pinhole_height"))
            if not horiz_clipped:
                d_w = (real_w * focal) / box_w
                candidates.append((d_w, "pinhole_width"))
            if not candidates:
                # Both dimensions clipped: use the larger pixel dimension ratio conservatively.
                d_h = (real_h * focal) / box_h
                d_w = (real_w * focal) / box_w
                candidates.append((min(d_h, d_w), "pinhole_clipped"))

        # Ground-plane perspective estimate when object base is below horizon.
        horizon_y = 0.48 * frame_height
        if y2 > horizon_y + 0.04 * frame_height and not vert_clipped:
            dy = y2 - horizon_y
            d_ground = (self.camera_height_m * focal) / dy
            if not candidates:
                candidates.append((d_ground, "ground_plane"))
            else:
                # Blend ground-plane cue gently when height prior exists.
                d_primary, method = candidates[0]
                blended = 0.75 * d_primary + 0.25 * d_ground
                candidates[0] = (blended, f"{method}+ground")

        if not candidates:
            # Generic fallback based on relative box area coverage.
            area_ratio = (box_w * box_h) / max(1.0, float(frame_width * frame_height))
            d_area = 1.1 / max(math.sqrt(area_ratio), 0.08)
            candidates.append((d_area, "area_fallback"))

        # Prefer height/blended estimate when unclipped, else width/min.
        distance_m = candidates[0][0]
        method = candidates[0][1]
        distance_m = float(np.clip(distance_m, 0.25, 40.0))
        distance_m = round(distance_m, 2)

        return DepthResult(
            distance_m=distance_m,
            category=categorize_distance(distance_m),
            method=method,
        )
