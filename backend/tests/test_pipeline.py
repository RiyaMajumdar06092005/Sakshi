"""Automated verification for SAAKSHI detection, direction, distance, and Django REST API."""

from __future__ import annotations

import base64
import json
import os
import sys
from pathlib import Path

import cv2
import django
import numpy as np

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "saakshi_django.settings")
django.setup()

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client

from app.depth_estimator import DistanceEstimator, categorize_distance
from app.direction_engine import compute_direction
from app.reasoning import (
    AlertDeduplicator,
    answer_voice_command,
    answer_voice_command_with_action,
    enrich_detection,
)


def test_direction_engine() -> None:
    w, h = 640, 480
    d_left = compute_direction((20, 100, 120, 400), w, h)
    assert d_left.zone == "left"
    assert d_left.angle_deg < 0
    assert d_left.clock in ("10 o'clock", "11 o'clock")

    d_center = compute_direction((270, 120, 370, 360), w, h)
    assert d_center.zone == "center"
    assert d_center.detailed == "directly ahead"
    assert d_center.clock == "12 o'clock"
    assert abs(d_center.angle_deg) < 5.0
    assert d_center.vertical == "eye level"

    d_right = compute_direction((500, 300, 610, 460), w, h)
    assert d_right.zone == "right"
    assert d_right.angle_deg > 0
    assert d_right.clock in ("1 o'clock", "2 o'clock")
    assert d_right.vertical == "low"


def test_depth_estimator() -> None:
    est = DistanceEstimator(horizontal_fov_deg=65.0)
    w, h = 640, 480

    near_person = est.estimate_object_distance("person", (220, 40, 400, 420), w, h)
    assert 0.8 <= near_person.distance_m <= 3.0
    assert near_person.category in ("very close", "near")

    far_person = est.estimate_object_distance("person", (300, 200, 320, 240), w, h)
    assert far_person.distance_m > near_person.distance_m
    assert categorize_distance(1.0) == "very close"
    assert categorize_distance(2.5) == "near"
    assert categorize_distance(4.5) == "medium"
    assert categorize_distance(9.0) == "far"


def test_reasoning_and_dedup() -> None:
    w, h = 640, 480
    est = DistanceEstimator()
    d1 = compute_direction((260, 50, 380, 440), w, h)
    z1 = est.estimate_object_distance("person", (260, 50, 380, 440), w, h)
    e1 = enrich_detection("person", 0.92, (260, 50, 380, 440), w, h, d1, z1)

    dedup = AlertDeduplicator(cooldown_seconds=5.0, absent_reset_seconds=2.5)
    # First arrival: announced once
    assert len(dedup.filter_new_alerts([e1], now=100.0)) == 1
    # Still continuously in view: never repeats while present
    assert len(dedup.filter_new_alerts([e1], now=102.0)) == 0
    assert len(dedup.filter_new_alerts([e1], now=104.0)) == 0
    assert len(dedup.filter_new_alerts([e1], now=106.0)) == 0
    # Empty frame -> object leaves for >2.5s -> re-enters at 112.0 -> announced again
    assert len(dedup.filter_new_alerts([], now=108.0)) == 0
    assert len(dedup.filter_new_alerts([e1], now=112.0)) == 1

    reply_ahead = answer_voice_command("What is ahead?", [e1.to_dict()])
    assert "person" in reply_ahead.lower()
    assert "meters" in reply_ahead.lower()
    assert "o'clock" not in reply_ahead.lower()

    reply_where_person = answer_voice_command("Where is the person placed?", [e1.to_dict()])
    assert "person" in reply_where_person.lower()
    assert "ahead" in reply_where_person.lower()
    assert "o'clock" not in reply_where_person.lower()
    assert "meters" in reply_where_person.lower()

    reply_missing = answer_voice_command("Where is my phone?", [e1.to_dict()], known_labels=["person", "cell phone", "chair"])
    assert "cell phone" in reply_missing.lower()
    assert "person" in reply_missing.lower()

    reply_left = answer_voice_command("What is on my left?", [e1.to_dict()])
    assert "nothing detected on your left" in reply_left.lower()

    wake_only = answer_voice_command_with_action("Open Sakshi", [e1.to_dict()])
    assert wake_only["action"] == "wake_sakshi"

    wake_query = answer_voice_command_with_action("Open Sakshi where is the person", [e1.to_dict()])
    assert wake_query["action"] == "wake_sakshi"
    assert "person" in wake_query["response"].lower()
    assert "meters" in wake_query["response"].lower()

    sleep_res = answer_voice_command_with_action("Close Sakshi", [e1.to_dict()])
    assert sleep_res["action"] == "sleep_sakshi"


def test_django_api() -> None:
    import ultralytics
    from django.contrib.auth.models import User

    sample_img_path = Path(ultralytics.__file__).resolve().parent / "assets" / "bus.jpg"
    if sample_img_path.exists():
        img = cv2.imread(str(sample_img_path))
    else:
        img = np.zeros((480, 640, 3), dtype=np.uint8)

    ok, encoded = cv2.imencode(".jpg", img)
    assert ok
    jpg_bytes = encoded.tobytes()
    b64_url = "data:image/jpeg;base64," + base64.b64encode(jpg_bytes).decode("ascii")

    client = Client(HTTP_HOST="127.0.0.1")

    # Public health endpoint
    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert r_health.json()["model"] in ("yolov8n.onnx", "yolov8n.pt")

    # Protected endpoints must reject unauthenticated callers
    assert client.post("/api/voice-command", data=json.dumps({"command": "hello"}), content_type="application/json").status_code == 401
    assert client.post("/api/detect-base64", data=json.dumps({"image": b64_url}), content_type="application/json").status_code == 401

    # Auth tests: register -> duplicate 409 -> bad login 401 -> valid login -> /api/auth/me
    test_email = "test_sakshi_user@example.com"
    User.objects.filter(email=test_email).delete()

    r_reg = client.post(
        "/api/auth/register",
        data=json.dumps({"name": "Riya", "email": test_email, "password": "secret123"}),
        content_type="application/json",
    )
    assert r_reg.status_code == 201
    assert r_reg.json()["user"]["email"] == test_email

    r_dup = client.post(
        "/api/auth/register",
        data=json.dumps({"name": "Riya", "email": test_email, "password": "secret123"}),
        content_type="application/json",
    )
    assert r_dup.status_code == 409

    r_bad_login = client.post(
        "/api/auth/login",
        data=json.dumps({"email": test_email, "password": "wrong"}),
        content_type="application/json",
    )
    assert r_bad_login.status_code == 401

    r_login = client.post(
        "/api/auth/login",
        data=json.dumps({"email": test_email, "password": "secret123"}),
        content_type="application/json",
    )
    assert r_login.status_code == 200
    login_token = r_login.json()["token"]
    auth_header = f"Bearer {login_token}"

    assert client.get("/api/auth/me").status_code == 401
    r_me = client.get("/api/auth/me", HTTP_AUTHORIZATION=auth_header)
    assert r_me.status_code == 200
    assert r_me.json()["user"]["name"] == "Riya"

    # Authenticated vision & voice endpoints
    uploaded = SimpleUploadedFile("frame.jpg", jpg_bytes, content_type="image/jpeg")
    r_det = client.post("/api/detect-frame", {"file": uploaded}, HTTP_AUTHORIZATION=auth_header)
    assert r_det.status_code == 200
    det_json = r_det.json()
    assert "objects" in det_json and "inference_ms" in det_json
    if sample_img_path.exists():
        assert det_json["total_objects"] > 0
        first = det_json["objects"][0]
        assert first["distance_m"] > 0
        assert first["position"] in ("left", "center", "right")
        assert "o'clock" not in first["message"].lower()
        print("Sample Django YOLO+Depth+Direction detection:", first)

    r_b64 = client.post(
        "/api/detect-base64",
        data=json.dumps({"session_id": "test_cam", "image": b64_url, "conf": 0.4}),
        content_type="application/json",
        HTTP_AUTHORIZATION=auth_header,
    )
    assert r_b64.status_code == 200

    r_voice = client.post(
        "/api/voice-command",
        data=json.dumps({"command": "Describe my surroundings"}),
        content_type="application/json",
        HTTP_AUTHORIZATION=auth_header,
    )
    assert r_voice.status_code == 200
    assert "response" in r_voice.json()

    r_cam_on = client.post(
        "/api/voice-command",
        data=json.dumps({"command": "turn on live camera"}),
        content_type="application/json",
        HTTP_AUTHORIZATION=auth_header,
    )
    assert r_cam_on.status_code == 200
    assert r_cam_on.json()["action"] == "start_camera"

    r_cam_off = client.post(
        "/api/voice-command",
        data=json.dumps({"command": "turn off camera"}),
        content_type="application/json",
        HTTP_AUTHORIZATION=auth_header,
    )
    assert r_cam_off.status_code == 200
    assert r_cam_off.json()["action"] == "stop_camera"

    User.objects.filter(email=test_email).delete()


if __name__ == "__main__":
    test_direction_engine()
    test_depth_estimator()
    test_reasoning_and_dedup()
    test_django_api()
    print("ALL DJANGO TESTS PASSED")
