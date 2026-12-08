"""Directional bearing, zone, and clock-face calculation for detected objects."""

from __future__ import annotations

import math
from dataclasses import dataclass

from .config import DEFAULT_HORIZONTAL_FOV_DEG


@dataclass
class DirectionResult:
    """Spatial direction descriptors for a bounding box inside a camera frame."""

    zone: str  # "left" | "center" | "right" (backward-compatible 3-zone)
    detailed: str  # "far left" | "slightly left" | "directly ahead" | "slightly right" | "far right"
    clock: str  # e.g., "11 o'clock", "12 o'clock", "1 o'clock"
    angle_deg: float  # negative = left, 0 = straight ahead, positive = right
    vertical: str  # "upper" | "eye level" | "low"


def compute_direction(
    bbox: tuple[float, float, float, float],
    frame_width: int,
    frame_height: int,
    horizontal_fov_deg: float = DEFAULT_HORIZONTAL_FOV_DEG,
) -> DirectionResult:
    """Compute directional cues (coarse zone, detailed phrase, clock-face, angle)."""
    x1, y1, x2, y2 = bbox
    center_x = (x1 + x2) / 2.0
    center_y = (y1 + y2) / 2.0

    # 3-zone split matching ContextResoning_Engine.ipynb
    if center_x < frame_width / 3.0:
        zone = "left"
    elif center_x < 2.0 * frame_width / 3.0:
        zone = "center"
    else:
        zone = "right"

    # Normalized offset [-1, 1] from frame center
    norm_x = (center_x - frame_width / 2.0) / max(1.0, frame_width / 2.0)
    norm_x = max(-1.0, min(1.0, norm_x))

    tan_half = math.tan(math.radians(horizontal_fov_deg / 2.0))
    angle_deg = round(math.degrees(math.atan(norm_x * tan_half)), 1)

    if norm_x < -0.55:
        detailed = "far left"
    elif norm_x < -0.18:
        detailed = "slightly left"
    elif norm_x <= 0.18:
        detailed = "directly ahead"
    elif norm_x <= 0.55:
        detailed = "slightly right"
    else:
        detailed = "far right"

    if angle_deg <= -22.0:
        clock = "10 o'clock"
    elif angle_deg <= -8.0:
        clock = "11 o'clock"
    elif angle_deg < 8.0:
        clock = "12 o'clock"
    elif angle_deg < 22.0:
        clock = "1 o'clock"
    else:
        clock = "2 o'clock"

    norm_y = center_y / max(1.0, float(frame_height))
    if norm_y < 0.35:
        vertical = "upper"
    elif norm_y <= 0.70:
        vertical = "eye level"
    else:
        vertical = "low"

    return DirectionResult(
        zone=zone,
        detailed=detailed,
        clock=clock,
        angle_deg=angle_deg,
        vertical=vertical,
    )
