"""FastAPI + WebSocket server for SAAKSHI live camera object, direction, and distance detection."""

from __future__ import annotations

import asyncio
import io
import json
from contextlib import asynccontextmanager
from typing import List, Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .config import (
    DEFAULT_ALERT_COOLDOWN_S,
    DEFAULT_CONFIDENCE,
    DEFAULT_HORIZONTAL_FOV_DEG,
    FRONTEND_DIR,
)
from .pipeline import VisionPipeline, decode_base64_image, decode_image_bytes
from .reasoning import AlertDeduplicator, answer_voice_command_with_action

_pipeline: Optional[VisionPipeline] = None


def get_pipeline() -> VisionPipeline:
    """Lazily initialize and return the singleton VisionPipeline."""
    global _pipeline
    if _pipeline is None:
        _pipeline = VisionPipeline()
    return _pipeline


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Preload YOLOv8n at startup so the first live camera frame is fast.
    get_pipeline()
    yield


app = FastAPI(
    title="SAAKSHI Live Assistive Vision API",
    description="Real-time object detection with direction and metric distance for visually impaired navigation.",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class Base64FrameRequest(BaseModel):
    image: str
    conf: float = Field(default=DEFAULT_CONFIDENCE, ge=0.1, le=0.95)
    fov: float = Field(default=DEFAULT_HORIZONTAL_FOV_DEG, ge=30.0, le=120.0)


class VoiceCommandRequest(BaseModel):
    command: str
    detections: Optional[List[dict]] = None


class TTSRequest(BaseModel):
    text: str
    lang: str = "en"


@app.get("/health")
def health_check() -> dict:
    pipeline = get_pipeline()
    return {
        "status": "healthy",
        "model": str(pipeline.detector.weights_path.name),
        "classes": len(pipeline.detector.names),
    }


@app.post("/api/detect-frame")
async def detect_frame_upload(
    file: UploadFile = File(...),
    conf: float = Form(DEFAULT_CONFIDENCE),
    fov: float = Form(DEFAULT_HORIZONTAL_FOV_DEG),
) -> dict:
    raw = await file.read()
    frame = decode_image_bytes(raw)
    if frame is None:
        raise HTTPException(status_code=400, detail="Could not decode uploaded image.")

    pipeline = get_pipeline()
    return await asyncio.to_thread(pipeline.process_frame, frame, conf, fov)


@app.post("/api/detect-base64")
async def detect_frame_base64(payload: Base64FrameRequest) -> dict:
    frame = decode_base64_image(payload.image)
    if frame is None:
        raise HTTPException(status_code=400, detail="Invalid base64 image payload.")

    pipeline = get_pipeline()
    return await asyncio.to_thread(pipeline.process_frame, frame, payload.conf, payload.fov)


@app.post("/api/voice-command")
def voice_command(request: VoiceCommandRequest) -> dict:
    pipeline = get_pipeline()
    detections = (
        request.detections if request.detections is not None else pipeline.latest_detections
    )
    result = answer_voice_command_with_action(
        request.command,
        detections,
        known_labels=pipeline.detector.names.values(),
    )
    return {
        "command": request.command,
        "intent": result["intent"],
        "action": result["action"],
        "response": result["response"],
        "total_objects": len(detections),
    }


@app.post("/api/tts")
def text_to_speech(request: TTSRequest) -> Response:
    try:
        from gtts import gTTS
    except ImportError as exc:
        raise HTTPException(status_code=501, detail="gTTS is not installed.") from exc

    text = request.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Text must not be empty.")

    buf = io.BytesIO()
    tts = gTTS(text=text, lang=request.lang, slow=False)
    tts.write_to_fp(buf)
    buf.seek(0)
    return Response(content=buf.read(), media_type="audio/mpeg")


@app.websocket("/ws/live-camera")
async def live_camera_ws(websocket: WebSocket) -> None:
    await websocket.accept()
    pipeline = get_pipeline()
    deduplicator = AlertDeduplicator(cooldown_seconds=DEFAULT_ALERT_COOLDOWN_S)

    try:
        while True:
            message = await websocket.receive()

            if message.get("type") == "websocket.disconnect":
                break

            conf = DEFAULT_CONFIDENCE
            fov = DEFAULT_HORIZONTAL_FOV_DEG
            frame = None

            if message.get("bytes") is not None:
                frame = decode_image_bytes(message["bytes"])
            elif message.get("text") is not None:
                try:
                    data = json.loads(message["text"])
                except json.JSONDecodeError:
                    await websocket.send_json({"error": "Invalid JSON message."})
                    continue

                if data.get("reset"):
                    deduplicator.reset()
                    await websocket.send_json({"status": "reset_ok"})
                    continue

                conf = float(data.get("conf", DEFAULT_CONFIDENCE))
                fov = float(data.get("fov", DEFAULT_HORIZONTAL_FOV_DEG))
                if "cooldown" in data:
                    deduplicator.cooldown_seconds = max(0.5, float(data["cooldown"]))
                frame = decode_base64_image(data.get("image", ""))

            if frame is None:
                await websocket.send_json({"error": "Could not decode frame."})
                continue

            result = await asyncio.to_thread(
                pipeline.process_frame,
                frame,
                conf,
                fov,
                deduplicator,
            )
            await websocket.send_json(result)

    except WebSocketDisconnect:
        return


# Serve the WCAG-accessible frontend from fronted/
if FRONTEND_DIR.exists():
    @app.get("/")
    def serve_index() -> FileResponse:
        return FileResponse(FRONTEND_DIR / "index.html")

    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
