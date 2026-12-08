"""Django REST Framework views for SAKSHI live camera object, direction, and distance API."""

from __future__ import annotations

import io
import threading
from typing import Optional

from django.conf import settings
from django.http import HttpResponse
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from app.config import (
    DEFAULT_ALERT_COOLDOWN_S,
    DEFAULT_CONFIDENCE,
    DEFAULT_HORIZONTAL_FOV_DEG,
)
from app.pipeline import VisionPipeline, decode_base64_image, decode_image_bytes
from app.reasoning import AlertDeduplicator, answer_voice_command_with_action
from .auth_views import get_user_from_request

_pipeline_lock = threading.Lock()
_state_lock = threading.Lock()
_pipeline: Optional[VisionPipeline] = None
_deduplicators: dict[str, AlertDeduplicator] = {}


def get_pipeline() -> VisionPipeline:
    """Thread-safe lazy singleton for VisionPipeline."""
    global _pipeline
    if _pipeline is None:
        with _pipeline_lock:
            if _pipeline is None:
                _pipeline = VisionPipeline()
    return _pipeline


def get_deduplicator(session_id: str, cooldown: float) -> AlertDeduplicator:
    """Thread-safe retrieval/creation of per-client AlertDeduplicator."""
    with _state_lock:
        dedup = _deduplicators.get(session_id)
        if dedup is None:
            dedup = AlertDeduplicator(cooldown_seconds=cooldown)
            _deduplicators[session_id] = dedup
        else:
            dedup.cooldown_seconds = max(0.5, cooldown)
        return dedup


def _require_authenticated_user(request) -> Optional[Response]:
    """Enforce Bearer token authentication on protected API routes."""
    if not getattr(settings, "SAKSHI_REQUIRE_AUTH", True):
        return None
    user = get_user_from_request(request)
    if user is None:
        return Response(
            {"error": "Authentication required."},
            status=status.HTTP_401_UNAUTHORIZED,
        )
    return None


@api_view(["GET"])
def health_check(request) -> Response:
    pipeline = get_pipeline()
    return Response(
        {
            "status": "healthy",
            "model": str(pipeline.detector.weights_path.name),
            "classes": len(pipeline.detector.names),
        }
    )


@api_view(["POST"])
@parser_classes([MultiPartParser, FormParser])
def detect_frame_upload(request) -> Response:
    auth_err = _require_authenticated_user(request)
    if auth_err is not None:
        return auth_err

    uploaded = request.FILES.get("file")
    if uploaded is None:
        return Response(
            {"error": "Missing image file field 'file'."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    frame = decode_image_bytes(uploaded.read())
    if frame is None:
        return Response(
            {"error": "Could not decode uploaded image."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    conf = float(request.data.get("conf", DEFAULT_CONFIDENCE))
    fov = float(request.data.get("fov", DEFAULT_HORIZONTAL_FOV_DEG))
    pipeline = get_pipeline()
    result = pipeline.process_frame(frame, conf=conf, fov_deg=fov)
    return Response(result)


@api_view(["POST"])
@parser_classes([JSONParser])
def detect_frame_base64(request) -> Response:
    auth_err = _require_authenticated_user(request)
    if auth_err is not None:
        return auth_err

    data = request.data or {}
    session_id = str(data.get("session_id", "default"))

    if data.get("reset"):
        with _state_lock:
            if session_id in _deduplicators:
                _deduplicators[session_id].reset()
        return Response({"status": "reset_ok"})

    frame = decode_base64_image(str(data.get("image", "")))
    if frame is None:
        return Response(
            {"error": "Invalid base64 image payload."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    conf = float(data.get("conf", DEFAULT_CONFIDENCE))
    fov = float(data.get("fov", DEFAULT_HORIZONTAL_FOV_DEG))
    cooldown = float(data.get("cooldown", DEFAULT_ALERT_COOLDOWN_S))

    pipeline = get_pipeline()
    dedup = get_deduplicator(session_id, cooldown)
    result = pipeline.process_frame(frame, conf=conf, fov_deg=fov, deduplicator=dedup)
    return Response(result)


@api_view(["POST"])
@parser_classes([JSONParser])
def voice_command(request) -> Response:
    auth_err = _require_authenticated_user(request)
    if auth_err is not None:
        return auth_err

    data = request.data or {}
    command = str(data.get("command", "")).strip()
    if not command:
        return Response(
            {"error": "Voice command text is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    pipeline = get_pipeline()
    detections = data.get("detections")
    if detections is None:
        detections = pipeline.latest_detections

    camera_active = data.get("camera_active")
    result = answer_voice_command_with_action(
        command,
        detections,
        known_labels=pipeline.detector.names.values(),
        camera_active=camera_active,
    )
    return Response(
        {
            "command": command,
            "intent": result["intent"],
            "action": result["action"],
            "response": result["response"],
            "total_objects": len(detections),
        }
    )


@api_view(["POST"])
@parser_classes([JSONParser])
def text_to_speech(request) -> HttpResponse:
    auth_err = _require_authenticated_user(request)
    if auth_err is not None:
        return auth_err

    try:
        from gtts import gTTS
    except ImportError:
        return Response(
            {"error": "gTTS is not installed."},
            status=status.HTTP_501_NOT_IMPLEMENTED,
        )

    data = request.data or {}
    text = str(data.get("text", "")).strip()
    lang = str(data.get("lang", "en"))
    if not text:
        return Response(
            {"error": "Text must not be empty."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    buf = io.BytesIO()
    tts = gTTS(text=text, lang=lang, slow=False)
    tts.write_to_fp(buf)
    buf.seek(0)
    return HttpResponse(buf.read(), content_type="audio/mpeg")
