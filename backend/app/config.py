"""Configuration settings for the SAAKSHI live camera detection backend."""

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BASE_DIR.parent
MODELS_DIR = BASE_DIR / "models"
FRONTEND_DIR = PROJECT_ROOT / "fronted"

YOLO_WEIGHTS_PATH = MODELS_DIR / "yolov8n.pt"
YOLO_ONNX_PATH = MODELS_DIR / "yolov8n.onnx"

# Detection defaults
DEFAULT_CONFIDENCE = 0.40
DEFAULT_IOU = 0.45
DEFAULT_IMG_SIZE = 640

# Camera geometry defaults (standard ~65 deg horizontal FOV webcam/phone)
DEFAULT_HORIZONTAL_FOV_DEG = 65.0
DEFAULT_CAMERA_HEIGHT_M = 1.35  # Approx chest/hand-held height for pedestrian use

# Distance category thresholds in meters
VERY_CLOSE_THRESHOLD_M = 1.5
NEAR_THRESHOLD_M = 3.5
MEDIUM_THRESHOLD_M = 6.0

# Alert deduplication window (seconds)
DEFAULT_ALERT_COOLDOWN_S = 4.0
