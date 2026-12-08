"""Context reasoning, prioritization, alert deduplication, and natural voice Q&A."""

from __future__ import annotations

import re
import time
from dataclasses import asdict, dataclass
from typing import Iterable, List, Optional

from .config import DEFAULT_ALERT_COOLDOWN_S
from .depth_estimator import DepthResult
from .direction_engine import DirectionResult

DISTANCE_PRIORITY_MAP = {
    "very close": 4,
    "near": 3,
    "medium": 2,
    "far": 1,
    "unknown": 0,
}

# Common natural-language synonyms mapped to COCO class labels.
OBJECT_ALIASES: dict[str, tuple[str, ...]] = {
    "person": ("person", "people", "human", "man", "woman", "boy", "girl", "someone", "anyone", "pedestrian"),
    "cell phone": ("cell phone", "phone", "smartphone", "mobile", "iphone", "android"),
    "bicycle": ("bicycle", "bike", "cycle"),
    "motorcycle": ("motorcycle", "motorbike", "scooter", "bike"),
    "couch": ("couch", "sofa", "settee"),
    "dining table": ("dining table", "table", "desk"),
    "tv": ("tv", "television", "monitor", "screen"),
    "backpack": ("backpack", "bag", "schoolbag", "rucksack"),
    "handbag": ("handbag", "purse", "bag"),
    "suitcase": ("suitcase", "luggage", "bag"),
    "cup": ("cup", "mug", "glass"),
    "wine glass": ("wine glass", "glass"),
    "refrigerator": ("refrigerator", "fridge"),
    "chair": ("chair", "seat", "stool"),
    "potted plant": ("potted plant", "plant", "flowerpot"),
    "laptop": ("laptop", "computer", "notebook"),
    "keyboard": ("keyboard",),
    "mouse": ("mouse",),
    "bottle": ("bottle", "water bottle"),
    "book": ("book", "books"),
    "dog": ("dog", "puppy"),
    "cat": ("cat", "kitten"),
    "car": ("car", "vehicle", "auto", "taxi"),
    "bus": ("bus",),
    "truck": ("truck", "lorry"),
}


@dataclass
class EnrichedDetection:
    """Detected object enriched with direction, metric distance, priority, and message."""

    object: str
    confidence: float
    bbox: list[float]  # [x1, y1, x2, y2] in pixels
    bbox_norm: list[float]  # [x1/w, y1/h, x2/w, y2/h]
    position: str  # "left" | "center" | "right"
    direction: str  # "far left" | "slightly left" | "directly ahead" | ...
    clock: str
    angle_deg: float
    vertical: str
    distance_m: float
    distance: str  # "very close" | "near" | "medium" | "far"
    depth_method: str
    priority: float
    message: str

    def to_dict(self) -> dict:
        return asdict(self)


def format_distance_phrase(distance_m: float) -> str:
    """Format distance in natural spoken English without repetitive units."""
    if distance_m < 1.0:
        cm = int(round(distance_m * 100 / 5) * 5)
        return f"{cm} centimeters"
    return f"{distance_m:.1f} meters"


def generate_object_message(
    label: str,
    direction: DirectionResult,
    depth: DepthResult,
) -> str:
    """Build a concise, non-repetitive audio guidance sentence without clock timing."""
    dist_phrase = format_distance_phrase(depth.distance_m)
    dir_phrase = direction.detailed

    if depth.category == "very close":
        return f"Warning, {label} very close, {dir_phrase}, {dist_phrase}."
    return f"{label} {dir_phrase}, {dist_phrase}."


def format_detection_placement(d: dict, include_label: bool = True) -> str:
    """Format a detection dict into a concise placement + distance phrase without clock timing."""
    label = d.get("object", "object")
    direction = d.get("direction") or d.get("position", "ahead")
    vertical = d.get("vertical")
    dist_m = d.get("distance_m")

    dist_text = (
        format_distance_phrase(float(dist_m))
        if dist_m is not None
        else d.get("distance", "unknown distance")
    )

    parts = [direction]
    if vertical and vertical != "eye level":
        parts.append(vertical)
    placement = ", ".join(parts)

    if include_label:
        return f"{label} is {placement}, {dist_text} away"
    return f"{placement}, {dist_text} away"


def compute_priority(direction: DirectionResult, depth: DepthResult) -> float:
    """Higher score = more urgent for the user."""
    base = float(DISTANCE_PRIORITY_MAP.get(depth.category, 0))
    if direction.zone == "center":
        base += 0.6
    elif direction.detailed in ("slightly left", "slightly right"):
        base += 0.25
    proximity_bonus = max(0.0, (10.0 - min(depth.distance_m, 10.0)) * 0.05)
    return round(base + proximity_bonus, 3)


def enrich_detection(
    label: str,
    confidence: float,
    bbox: tuple[float, float, float, float],
    frame_width: int,
    frame_height: int,
    direction: DirectionResult,
    depth: DepthResult,
) -> EnrichedDetection:
    """Combine raw detection, direction, and depth into a prioritized record."""
    x1, y1, x2, y2 = bbox
    w = max(1, frame_width)
    h = max(1, frame_height)

    return EnrichedDetection(
        object=label,
        confidence=round(confidence, 3),
        bbox=[round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)],
        bbox_norm=[
            round(x1 / w, 4),
            round(y1 / h, 4),
            round(x2 / w, 4),
            round(y2 / h, 4),
        ],
        position=direction.zone,
        direction=direction.detailed,
        clock=direction.clock,
        angle_deg=direction.angle_deg,
        vertical=direction.vertical,
        distance_m=depth.distance_m,
        distance=depth.category,
        depth_method=depth.method,
        priority=compute_priority(direction, depth),
        message=generate_object_message(label, direction, depth),
    )


class AlertDeduplicator:
    """Presence-aware deduplicator: speaks when an object newly enters view,
    escalates to 'very close', or re-enters after leaving, avoiding repetition."""

    def __init__(
        self,
        cooldown_seconds: float = DEFAULT_ALERT_COOLDOWN_S,
        absent_reset_seconds: float = 2.5,
    ) -> None:
        self.cooldown_seconds = cooldown_seconds
        self.absent_reset_seconds = absent_reset_seconds
        self._last_seen: dict[tuple[str, str], float] = {}
        self._last_announced_at: dict[tuple[str, str], float] = {}
        self._last_announced_category: dict[tuple[str, str], str] = {}

    def filter_new_alerts(
        self,
        detections: Iterable[EnrichedDetection],
        now: Optional[float] = None,
    ) -> List[EnrichedDetection]:
        current = time.monotonic() if now is None else now
        det_list = list(detections)

        # Track unique (object, position) currently in frame to avoid repeating
        # multiple identical items or unchanged objects sitting in view.
        seen_in_frame: set[tuple[str, str]] = set()
        fresh: List[EnrichedDetection] = []

        for det in det_list:
            key = (det.object, det.position)
            if key in seen_in_frame:
                continue
            seen_in_frame.add(key)

            prev_seen = self._last_seen.get(key)
            prev_announced = self._last_announced_at.get(key)
            prev_category = self._last_announced_category.get(key)

            was_absent = prev_seen is None or (current - prev_seen) >= self.absent_reset_seconds
            escalated_close = (
                det.distance == "very close"
                and prev_category != "very close"
                and (prev_announced is None or (current - prev_announced) >= 2.5)
            )
            cooldown_elapsed = (
                prev_announced is None
                or (current - prev_announced) >= max(self.cooldown_seconds, 12.0)
            )

            self._last_seen[key] = current

            if was_absent and (prev_announced is None or (current - prev_announced) >= self.cooldown_seconds):
                self._last_announced_at[key] = current
                self._last_announced_category[key] = det.distance
                fresh.append(det)
            elif escalated_close:
                self._last_announced_at[key] = current
                self._last_announced_category[key] = det.distance
                fresh.append(det)
            elif not was_absent and prev_announced is None and cooldown_elapsed:
                self._last_announced_at[key] = current
                self._last_announced_category[key] = det.distance
                fresh.append(det)

        # Clean up objects that have been gone for a while
        stale_cutoff = current - max(self.absent_reset_seconds * 4, 15.0)
        stale_keys = [k for k, t in self._last_seen.items() if t < stale_cutoff]
        for k in stale_keys:
            self._last_seen.pop(k, None)
            self._last_announced_at.pop(k, None)
            self._last_announced_category.pop(k, None)

        return fresh

    def reset(self) -> None:
        self._last_seen.clear()
        self._last_announced_at.clear()
        self._last_announced_category.clear()


def build_scene_summary(detections: List[EnrichedDetection], max_items: int = 3) -> str:
    """Create a concise spoken scene summary from prioritized detections."""
    if not detections:
        return "Path looks clear. No obstacles detected."
    top = detections[:max_items]
    return " ".join(item.message for item in top)


def extract_requested_objects(
    command: str,
    detections: List[dict],
    known_labels: Optional[Iterable[str]] = None,
) -> List[str]:
    """Identify specific object class names mentioned in the user's spoken question."""
    cmd = f" {re.sub(r'[^a-z0-9 ]+', ' ', command.lower())} "
    matched: list[str] = []

    def add_match(label: str) -> None:
        if label not in matched:
            matched.append(label)

    # 1. Check rich synonym table first (supports plurals like 'chairs', 'bottles').
    for canonical, aliases in OBJECT_ALIASES.items():
        for alias in aliases:
            if re.search(rf"\b{re.escape(alias)}s?\b", cmd):
                add_match(canonical)
                break

    # 2. Check all currently detected labels & any known model labels.
    candidate_labels = set(d.get("object", "").lower() for d in detections if d.get("object"))
    if known_labels is not None:
        candidate_labels |= {str(lbl).lower() for lbl in known_labels}

    for lbl in sorted(candidate_labels, key=len, reverse=True):
        if re.search(rf"\b{re.escape(lbl)}s?\b", cmd):
            add_match(lbl)

    return matched


WAKE_WORD_PATTERNS = (
    r"\bopen\s+sakshi\b",
    r"\bopen\s+saakshi\b",
    r"\bopen\s+sakhshi\b",
    r"\bopen\s+sakhi\b",
    r"\bhey\s+sakshi\b",
    r"\bhey\s+saakshi\b",
    r"\bhi\s+sakshi\b",
    r"\bhello\s+sakshi\b",
    r"\bactivate\s+sakshi\b",
    r"\bwake\s+up\s+sakshi\b",
)

SLEEP_WORD_PATTERNS = (
    r"\bclose\s+sakshi\b",
    r"\bclose\s+saakshi\b",
    r"\bstop\s+sakshi\b",
    r"\bbye\s+sakshi\b",
    r"\bexit\s+sakshi\b",
    r"\bsleep\s+sakshi\b",
)


def strip_wake_phrase(command: str) -> tuple[bool, bool, str]:
    """Detect wake/sleep phrases and return (has_wake, has_sleep, remaining_command)."""
    lowered = command.lower().strip()
    has_wake = any(re.search(pat, lowered) for pat in WAKE_WORD_PATTERNS)
    has_sleep = any(re.search(pat, lowered) for pat in SLEEP_WORD_PATTERNS)
    remainder = lowered
    for pat in WAKE_WORD_PATTERNS + SLEEP_WORD_PATTERNS:
        remainder = re.sub(pat, " ", remainder)
    remainder = re.sub(r"\s+", " ", remainder).strip(" ,.!?")
    return has_wake, has_sleep, remainder


def identify_voice_intent(command: str) -> str:
    """Classify user voice command intent."""
    cmd = command.lower().strip()
    if any(
        phrase in cmd
        for phrase in (
            "turn on camera",
            "start camera",
            "open camera",
            "turn on live camera",
            "start live camera",
            "enable camera",
            "camera on",
        )
    ):
        return "start_camera"
    if any(
        phrase in cmd
        for phrase in (
            "turn off camera",
            "stop camera",
            "close camera",
            "turn off live camera",
            "stop live camera",
            "disable camera",
            "camera off",
        )
    ):
        return "stop_camera"
    if any(
        w in cmd
        for w in (
            "describe",
            "surroundings",
            "everything",
            "around",
            "scan",
            "all objects",
            "any object",
            "any objects",
            "what do you see",
            "what is there",
            "placed",
            "where are",
        )
    ):
        return "describe_scene"
    if any(w in cmd for w in ("front", "ahead", "forward")):
        return "front"
    if "left" in cmd:
        return "left"
    if "right" in cmd:
        return "right"
    if any(w in cmd for w in ("close", "near", "nearest", "closest", "danger", "warning")):
        return "nearest"
    if any(w in cmd for w in ("where", "distance", "far", "find", "locate", "is there")):
        return "describe_scene"
    if "help" in cmd:
        return "help"
    return "unknown"


def answer_voice_command_with_action(
    command: str,
    detections: List[dict],
    known_labels: Optional[Iterable[str]] = None,
    camera_active: Optional[bool] = None,
) -> dict:
    """Return spoken response with object placement & exact distance plus optional action."""
    has_wake, has_sleep, remainder = strip_wake_phrase(command)
    if has_sleep:
        return {
            "intent": "sleep_sakshi",
            "action": "sleep_sakshi",
            "response": "Sakshi going to standby. Say open sakshi anytime.",
        }
    if has_wake and not remainder:
        return {
            "intent": "wake_sakshi",
            "action": "wake_sakshi",
            "response": "Sakshi is open and ready. Ask me where any object is.",
        }

    effective_cmd = remainder if has_wake and remainder else command
    intent = identify_voice_intent(effective_cmd)
    if intent == "start_camera":
        return {
            "intent": intent,
            "action": "start_camera",
            "response": "Turning on live camera.",
        }
    if intent == "stop_camera":
        return {
            "intent": intent,
            "action": "stop_camera",
            "response": "Turning off live camera.",
        }
    if intent == "help":
        return {
            "intent": intent,
            "action": None,
            "response": (
                "Ask where any object is placed, like where is the chair, "
                "what is ahead, left, right, or closest."
            ),
        }

    # Check if the user asked about specific object(s) (e.g. "where is the bottle?").
    requested_objects = extract_requested_objects(effective_cmd, detections, known_labels)
    if requested_objects:
        if camera_active is False and not detections:
            return {
                "intent": "find_object",
                "action": "wake_sakshi" if has_wake else None,
                "response": (
                    f"Camera is off, so I cannot see the {requested_objects[0]} yet. "
                    "Turn on live camera first."
                ),
            }

        matches = [
            d
            for d in detections
            if d.get("object", "").lower() in requested_objects
        ]
        if intent in ("left", "right"):
            matches = [d for d in matches if d.get("position") == intent]
        elif intent == "front":
            matches = [d for d in matches if d.get("position") == "center"]

        if matches:
            ordered = sorted(matches, key=lambda d: d.get("distance_m", 999.0))[:3]
            if len(ordered) == 1:
                msg = format_detection_placement(ordered[0], include_label=True) + "."
            else:
                label = ordered[0].get("object", "object")
                ordinals = ["Nearest", "Second", "Third"]
                parts = [
                    f"{ordinals[i]} is {format_detection_placement(item, include_label=False)}"
                    for i, item in enumerate(ordered)
                ]
                msg = f"I see {len(matches)} {label}s. " + ". ".join(parts) + "."
            return {
                "intent": "find_object",
                "action": "wake_sakshi" if has_wake else None,
                "response": msg,
            }

        target_name = " or ".join(requested_objects)
        if not detections:
            return {
                "intent": "find_object",
                "action": "wake_sakshi" if has_wake else None,
                "response": f"No {target_name} in view right now.",
            }
        visible = sorted(detections, key=lambda d: d.get("distance_m", 999.0))[:2]
        visible_text = "; ".join(
            format_detection_placement(d, include_label=True) for d in visible
        )
        return {
            "intent": "find_object",
            "action": "wake_sakshi" if has_wake else None,
            "response": f"No {target_name} in view. Nearest visible: {visible_text}.",
        }

    if intent == "unknown":
        return {
            "intent": intent,
            "action": "wake_sakshi" if has_wake else None,
            "response": "Please ask where an object is, or say what is ahead, left, or right.",
        }

    if camera_active is False and not detections:
        return {
            "intent": intent,
            "action": "wake_sakshi" if has_wake else None,
            "response": "Live camera is off. Say turn on camera to scan objects.",
        }

    if intent == "describe_scene":
        selected = detections
    elif intent == "front":
        selected = [d for d in detections if d.get("position") == "center"]
    elif intent == "nearest":
        selected = sorted(detections, key=lambda d: d.get("distance_m", 999.0))[:2]
    else:
        selected = [d for d in detections if d.get("position") == intent]

    if not selected:
        if intent == "front":
            msg = "Nothing detected directly ahead."
        elif intent in ("left", "right"):
            msg = f"Nothing detected on your {intent}."
        else:
            msg = "No objects detected right now."
        return {
            "intent": intent,
            "action": "wake_sakshi" if has_wake else None,
            "response": msg,
        }

    ordered = sorted(selected, key=lambda d: d.get("priority", 0), reverse=True)[:3]
    msg = "; ".join(format_detection_placement(item, include_label=True) for item in ordered) + "."
    return {
        "intent": intent,
        "action": "wake_sakshi" if has_wake else None,
        "response": msg,
    }


def answer_voice_command(
    command: str,
    detections: List[dict],
    known_labels: Optional[Iterable[str]] = None,
) -> str:
    """Answer a spoken user query given the latest detected objects."""
    return answer_voice_command_with_action(
        command,
        detections,
        known_labels=known_labels,
    )["response"]
