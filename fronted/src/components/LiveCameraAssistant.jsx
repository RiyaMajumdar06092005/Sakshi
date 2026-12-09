"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import AuthPage from "./AuthPage";

const LANGUAGES = [
  { code: "en-IN", gtts: "en", label: "English (India)" },
  { code: "hi-IN", gtts: "hi", label: "Hindi (हिन्दी)" },
  { code: "bn-IN", gtts: "bn", label: "Bengali (বাংলা)" },
  { code: "ta-IN", gtts: "ta", label: "Tamil (தமிழ்)" },
  { code: "mr-IN", gtts: "mr", label: "Marathi (मराठी)" },
];

const WAKE_REGEX = /\b(open|hey|hi|hello|activate|wake up)\s+(sakshi|saakshi|sakhshi|sakhi)\b/i;
const SLEEP_REGEX = /\b(close|stop|bye|exit|sleep)\s+(sakshi|saakshi|sakhshi|sakhi)\b/i;

function urgencyColor(urgency) {
  if (urgency === "very close") return "#ff4d4d";
  if (urgency === "near") return "#ffe600";
  return "#00f5d4";
}

export default function LiveCameraAssistant() {
  const router = useRouter();
  const [authChecked, setAuthChecked] = useState(false);
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [currentUser, setCurrentUser] = useState(null);

  const videoRef = useRef(null);
  const canvasRef = useRef(null);
  const audioRef = useRef(null);
  const captureCanvasRef = useRef(null);
  const mediaStreamRef = useRef(null);
  const recognitionRef = useRef(null);
  const frameTimerRef = useRef(null);
  const resumeListenTimerRef = useRef(null);

  const inFlightRef = useRef(false);
  const isLiveRef = useRef(false);
  const wakeModeRef = useRef(false);
  const sakshiActiveRef = useRef(false);
  const isSpeakingRef = useRef(false);
  const isListeningRef = useRef(false);

  const lastSpokenRef = useRef({ text: "", time: 0 });
  const lastCommandRef = useRef({ text: "", time: 0 });
  const sessionIdRef = useRef(`cam_${Math.random().toString(36).slice(2, 10)}`);

  const [backendStatus, setBackendStatus] = useState({
    ok: null,
    label: "Connecting…",
  });
  const [isLive, setIsLive] = useState(false);
  const [cameraStatusText, setCameraStatusText] = useState(
    'Camera is off. Click "Turn On Live Camera" or say "Open Sakshi".'
  );
  const [autoSpeak, setAutoSpeak] = useState(true);
  const [wakeMode, setWakeMode] = useState(false);
  const [sakshiActive, setSakshiActive] = useState(false);
  const [isListening, setIsListening] = useState(false);

  const [sttTranscript, setSttTranscript] = useState(
    'Tap "Talk to Sakshi" or turn on "Open Sakshi" to ask where anything is.'
  );
  const [ttsResponseText, setTtsResponseText] = useState(
    'Ready. Say "Open Sakshi" whenever you want to talk.'
  );
  const [qaHistory, setQaHistory] = useState([]);
  const [result, setResult] = useState(null);

  const [cameras, setCameras] = useState([]);
  const [selectedCamera, setSelectedCamera] = useState("");
  const [langCode, setLangCode] = useState("en-IN");
  const [speechRate, setSpeechRate] = useState(1.05);

  const autoSpeakRef = useRef(autoSpeak);
  const speechRateRef = useRef(speechRate);
  const langCodeRef = useRef(langCode);
  const lastResultRef = useRef(result);

  useEffect(() => {
    autoSpeakRef.current = autoSpeak;
  }, [autoSpeak]);
  useEffect(() => {
    speechRateRef.current = speechRate;
  }, [speechRate]);
  useEffect(() => {
    langCodeRef.current = langCode;
  }, [langCode]);
  useEffect(() => {
    lastResultRef.current = result;
  }, [result]);

  const startRecognitionLoopRef = useRef(null);

  const pauseRecognitionForSpeech = useCallback(() => {
    isSpeakingRef.current = true;
    clearTimeout(resumeListenTimerRef.current);
    if (recognitionRef.current && isListeningRef.current) {
      try {
        recognitionRef.current.abort();
      } catch {
        // Ignore abort errors
      }
      isListeningRef.current = false;
      setIsListening(false);
    }
  }, []);

  const resumeRecognitionAfterSpeech = useCallback(() => {
    isSpeakingRef.current = false;
    if (wakeModeRef.current) {
      clearTimeout(resumeListenTimerRef.current);
      resumeListenTimerRef.current = setTimeout(() => {
        if (!isSpeakingRef.current && wakeModeRef.current) {
          startRecognitionLoopRef.current?.();
        }
      }, 400);
    }
  }, []);

  const speak = useCallback(
    async (text, interrupt = false, force = false) => {
      if (!text) return;
      const normalized = text.trim();
      const now = performance.now();

      if (
        !force &&
        normalized === lastSpokenRef.current.text &&
        now - lastSpokenRef.current.time < 12000
      ) {
        return;
      }

      if (!interrupt && isSpeakingRef.current) {
        return;
      }

      setTtsResponseText(normalized);
      lastSpokenRef.current = { text: normalized, time: now };
      pauseRecognitionForSpeech();

      if (typeof window === "undefined" || !("speechSynthesis" in window)) {
        resumeRecognitionAfterSpeech();
        return;
      }

      if (interrupt) {
        window.speechSynthesis.cancel();
      } else if (window.speechSynthesis.speaking) {
        resumeRecognitionAfterSpeech();
        return;
      }

      const utter = new SpeechSynthesisUtterance(normalized);
      utter.rate = speechRateRef.current;
      utter.lang = langCodeRef.current || "en-IN";
      utter.onend = () => resumeRecognitionAfterSpeech();
      utter.onerror = () => resumeRecognitionAfterSpeech();
      window.speechSynthesis.speak(utter);
    },
    [pauseRecognitionForSpeech, resumeRecognitionAfterSpeech]
  );

  const populateCameras = useCallback(async () => {
    if (!navigator.mediaDevices?.enumerateDevices) return;
    try {
      const devices = await navigator.mediaDevices.enumerateDevices();
      setCameras(devices.filter((d) => d.kind === "videoinput"));
    } catch {
      // Ignore permission restrictions
    }
  }, []);

  const drawOverlay = useCallback((resData, sourceWidth, sourceHeight) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    const viewRect = canvas.getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    const cw = Math.max(1, Math.round(viewRect.width * dpr));
    const ch = Math.max(1, Math.round(viewRect.height * dpr));
    if (canvas.width !== cw || canvas.height !== ch) {
      canvas.width = cw;
      canvas.height = ch;
    }

    ctx.clearRect(0, 0, cw, ch);
    if (!sourceWidth || !sourceHeight) return;

    const scale = Math.min(cw / sourceWidth, ch / sourceHeight);
    const drawW = sourceWidth * scale;
    const drawH = sourceHeight * scale;
    const offsetX = (cw - drawW) / 2;
    const offsetY = (ch - drawH) / 2;

    ctx.save();
    ctx.strokeStyle = "rgba(255, 255, 255, 0.22)";
    ctx.setLineDash([6 * dpr, 6 * dpr]);
    ctx.lineWidth = 1.5 * dpr;
    [1 / 3, 2 / 3].forEach((frac) => {
      const gx = offsetX + drawW * frac;
      ctx.beginPath();
      ctx.moveTo(gx, offsetY);
      ctx.lineTo(gx, offsetY + drawH);
      ctx.stroke();
    });
    ctx.restore();

    const objects = resData?.objects || [];
    ctx.font = `700 ${Math.round(13 * dpr)}px "Segoe UI", sans-serif`;

    objects.forEach((obj) => {
      const [nx1, ny1, nx2, ny2] = obj.bbox_norm;
      const x = offsetX + nx1 * drawW;
      const y = offsetY + ny1 * drawH;
      const w = (nx2 - nx1) * drawW;
      const h = (ny2 - ny1) * drawH;
      const color = urgencyColor(obj.distance);

      ctx.strokeStyle = color;
      ctx.lineWidth = 3 * dpr;
      ctx.strokeRect(x, y, w, h);

      const sign = obj.angle_deg > 0 ? "+" : "";
      const labelText = `${obj.object.toUpperCase()} • ${obj.direction} (${sign}${obj.angle_deg}°) • ${obj.distance_m.toFixed(1)}m`;
      const padX = 7 * dpr;
      const textW = ctx.measureText(labelText).width;
      const boxH = 22 * dpr;
      const labelY = Math.max(offsetY, y - boxH - 2 * dpr);

      ctx.fillStyle = "rgba(5, 8, 15, 0.88)";
      ctx.fillRect(x, labelY, textW + padX * 2, boxH);
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.5 * dpr;
      ctx.strokeRect(x, labelY, textW + padX * 2, boxH);

      ctx.fillStyle = color;
      ctx.fillText(labelText, x + padX, labelY + 15 * dpr);
    });
  }, []);

  const captureFrameDataUrl = useCallback(() => {
    const video = videoRef.current;
    if (!video || !video.videoWidth || !video.videoHeight) return null;
    if (!captureCanvasRef.current) {
      captureCanvasRef.current = document.createElement("canvas");
    }
    const c = captureCanvasRef.current;
    const targetW = Math.min(640, video.videoWidth);
    const targetH = Math.round((video.videoHeight / video.videoWidth) * targetW);
    c.width = targetW;
    c.height = targetH;
    c.getContext("2d").drawImage(video, 0, 0, targetW, targetH);
    return c.toDataURL("image/jpeg", 0.78);
  }, []);

  const scheduleNextFrame = useCallback(() => {
    if (!isLiveRef.current) return;
    clearTimeout(frameTimerRef.current);
    frameTimerRef.current = setTimeout(sendNextFrame, 120);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const sendNextFrame = useCallback(async () => {
    if (!isLiveRef.current || inFlightRef.current) return;
    const dataUrl = captureFrameDataUrl();
    if (!dataUrl) {
      scheduleNextFrame();
      return;
    }

    inFlightRef.current = true;
    try {
      const token = localStorage.getItem("sakshi_token") || "";
      const res = await fetch("/api/detect-base64", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          session_id: sessionIdRef.current,
          image: dataUrl,
          conf: 0.4,
          fov: 65,
          cooldown: 6.0,
        }),
      });
      if (res.status === 401) {
        localStorage.removeItem("sakshi_token");
        localStorage.removeItem("sakshi_user");
        stopLiveCamera();
        router.replace("/auth");
        return;
      }
      if (res.ok && isLiveRef.current) {
        const data = await res.json();
        setResult(data);
        const video = videoRef.current;
        if (video) {
          drawOverlay(data, video.videoWidth, video.videoHeight);
        }
        const top = data.objects?.[0];
        if (top?.distance === "very close" && navigator.vibrate) {
          navigator.vibrate([160, 70, 160]);
        }
        if (autoSpeakRef.current && data.spoken_alert) {
          speak(data.spoken_alert, false, false);
        }
      }
    } catch {
      // Ignore transient network errors
    } finally {
      inFlightRef.current = false;
      scheduleNextFrame();
    }
  }, [captureFrameDataUrl, drawOverlay, scheduleNextFrame, speak]);

  const stopLiveCamera = useCallback(() => {
    isLiveRef.current = false;
    setIsLive(false);
    inFlightRef.current = false;
    clearTimeout(frameTimerRef.current);

    if (mediaStreamRef.current) {
      mediaStreamRef.current.getTracks().forEach((t) => t.stop());
      mediaStreamRef.current = null;
    }
    if (videoRef.current) {
      videoRef.current.srcObject = null;
    }
    if (canvasRef.current) {
      const c = canvasRef.current;
      c.getContext("2d").clearRect(0, 0, c.width, c.height);
    }

    setCameraStatusText("Live camera is OFF.");
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
  }, []);

  const startLiveCamera = useCallback(
    async (deviceIdOverride) => {
      if (!navigator.mediaDevices?.getUserMedia) {
        const msg = "Camera API is not supported in this browser.";
        setCameraStatusText(msg);
        speak(msg, true, true);
        return false;
      }

      try {
        const targetId = deviceIdOverride !== undefined ? deviceIdOverride : selectedCamera;
        const videoConstraints = targetId
          ? { deviceId: { exact: targetId }, width: { ideal: 1280 }, height: { ideal: 720 } }
          : { facingMode: { ideal: "environment" }, width: { ideal: 1280 }, height: { ideal: 720 } };

        const stream = await navigator.mediaDevices.getUserMedia({
          video: videoConstraints,
          audio: false,
        });
        mediaStreamRef.current = stream;

        if (videoRef.current) {
          videoRef.current.srcObject = stream;
          await videoRef.current.play();
        }

        isLiveRef.current = true;
        setIsLive(true);
        setCameraStatusText(
          "Live camera is ON — automatically detecting objects, direction, and distance."
        );
        // Reset per-session deduplicator so newly detected objects speak once cleanly.
        const token = localStorage.getItem("sakshi_token") || "";
        fetch("/api/detect-base64", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({ session_id: sessionIdRef.current, reset: true }),
        }).catch(() => {});
        await populateCameras();
        sendNextFrame();
        return true;
      } catch (err) {
        const msg = `Could not access camera: ${err.message || "Permission denied"}`;
        setCameraStatusText(msg);
        speak("Could not access the camera. Please allow camera permission.", true, true);
        return false;
      }
    },
    [populateCameras, selectedCamera, sendNextFrame, speak]
  );

  const processSttCommand = useCallback(
    async (transcript, fromWakeLoop = false) => {
      const clean = transcript.trim();
      if (!clean) return;

      // Ignore identical duplicate transcript within 4 seconds.
      const now = performance.now();
      if (
        clean.toLowerCase() === lastCommandRef.current.text &&
        now - lastCommandRef.current.time < 4000
      ) {
        return;
      }
      lastCommandRef.current = { text: clean.toLowerCase(), time: now };

      const hasWake = WAKE_REGEX.test(clean);
      const hasSleep = SLEEP_REGEX.test(clean);

      // In Wake-Word standby, ignore everything until user says "Open Sakshi".
      if (fromWakeLoop && wakeModeRef.current && !sakshiActiveRef.current) {
        if (!hasWake) {
          setSttTranscript(`(Standby — heard "${clean}", waiting for "Open Sakshi")`);
          return;
        }
      }

      if (hasSleep) {
        sakshiActiveRef.current = false;
        setSakshiActive(false);
        setSttTranscript(`"${clean}"`);
        const byeMsg = "Sakshi paused. Say open sakshi anytime.";
        setQaHistory((prev) => [{ question: clean, answer: byeMsg }, ...prev.slice(0, 3)]);
        speak(byeMsg, true, true);
        return;
      }

      // Activate Sakshi on wake word (and turn on Live Camera automatically if off).
      if (hasWake && !sakshiActiveRef.current) {
        sakshiActiveRef.current = true;
        setSakshiActive(true);
        if (!isLiveRef.current) {
          await startLiveCamera();
        }
      }

      setSttTranscript(`"${clean}"`);

      try {
        let latestDetections = lastResultRef.current?.objects ?? [];
        const token = localStorage.getItem("sakshi_token") || "";
        const authHeaders = {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        };

        if (isLiveRef.current) {
          const freshFrame = captureFrameDataUrl();
          if (freshFrame) {
            const detRes = await fetch("/api/detect-base64", {
              method: "POST",
              headers: authHeaders,
              body: JSON.stringify({
                session_id: sessionIdRef.current,
                image: freshFrame,
                conf: 0.4,
                fov: 65,
                cooldown: 6.0,
              }),
            });
            if (detRes.status === 401) {
              localStorage.removeItem("sakshi_token");
              localStorage.removeItem("sakshi_user");
              stopLiveCamera();
              router.replace("/auth");
              return;
            }
            if (detRes.ok) {
              const detData = await detRes.json();
              latestDetections = detData.objects ?? latestDetections;
              setResult(detData);
              if (videoRef.current) {
                drawOverlay(
                  detData,
                  videoRef.current.videoWidth,
                  videoRef.current.videoHeight
                );
              }
            }
          }
        }

        const res = await fetch("/api/voice-command", {
          method: "POST",
          headers: authHeaders,
          body: JSON.stringify({
            command: clean,
            detections: latestDetections,
            camera_active: isLiveRef.current,
          }),
        });
        if (res.status === 401) {
          localStorage.removeItem("sakshi_token");
          localStorage.removeItem("sakshi_user");
          stopLiveCamera();
          router.replace("/auth");
          return;
        }
        const data = await res.json();
        setQaHistory((prev) => [
          { question: clean, answer: data.response },
          ...prev.slice(0, 3),
        ]);

        if (data.action === "start_camera") {
          if (!isLiveRef.current) {
            await startLiveCamera();
            speak(data.response, true, true);
          } else {
            speak("Live camera is already on.", true, false);
          }
          return;
        }
        if (data.action === "stop_camera") {
          if (isLiveRef.current) {
            stopLiveCamera();
            speak(data.response, true, true);
          } else {
            speak("Live camera is already off.", true, false);
          }
          return;
        }
        if (data.action === "wake_sakshi") {
          sakshiActiveRef.current = true;
          setSakshiActive(true);
          if (!isLiveRef.current) await startLiveCamera();
        }

        speak(data.response, true, true);
      } catch {
        speak("Could not reach the assistant service.", true, true);
      }
    },
    [captureFrameDataUrl, drawOverlay, speak, startLiveCamera, stopLiveCamera]
  );

  const startSpeechRecognition = useCallback(
    (forceContinuous = false) => {
      const SpeechRec =
        typeof window !== "undefined" &&
        (window.SpeechRecognition || window.webkitSpeechRecognition);
      if (!SpeechRec) {
        const msg =
          "Speech-to-Text is not supported in this browser. Please use Google Chrome or Edge.";
        setSttTranscript(msg);
        speak(msg, true, true);
        return;
      }

      if (isSpeakingRef.current) return;

      if (isListeningRef.current && recognitionRef.current && !forceContinuous) {
        recognitionRef.current.stop();
        return;
      }
      if (isListeningRef.current) return;

      if (typeof window !== "undefined" && "speechSynthesis" in window) {
        window.speechSynthesis.cancel();
      }
      if (audioRef.current) {
        audioRef.current.pause();
      }

      const rec = new SpeechRec();
      rec.lang = langCodeRef.current || "en-IN";
      rec.interimResults = false;
      rec.continuous = wakeModeRef.current;
      recognitionRef.current = rec;

      isListeningRef.current = true;
      setIsListening(true);
      setSttTranscript(
        wakeModeRef.current && !sakshiActiveRef.current
          ? 'Standby: Say "Open Sakshi" to start interacting…'
          : "Listening… Ask where any object is placed."
      );

      rec.onresult = (event) => {
        if (isSpeakingRef.current) return;
        const idx = event.resultIndex;
        const latest = event.results[idx];
        if (!latest || !latest.isFinal) return;
        const transcript = latest[0]?.transcript?.trim();
        if (transcript) {
          processSttCommand(transcript, wakeModeRef.current);
        }
      };

      rec.onerror = (event) => {
        if (event.error === "aborted" || event.error === "no-speech") return;
        setSttTranscript(`Speech recognition error: ${event.error}.`);
        isListeningRef.current = false;
        setIsListening(false);
      };

      rec.onend = () => {
        isListeningRef.current = false;
        setIsListening(false);
        if (!isSpeakingRef.current && wakeModeRef.current) {
          clearTimeout(resumeListenTimerRef.current);
          resumeListenTimerRef.current = setTimeout(() => {
            if (!isSpeakingRef.current && !isListeningRef.current && wakeModeRef.current) {
              startRecognitionLoopRef.current?.();
            }
          }, 350);
        }
      };

      try {
        rec.start();
      } catch {
        isListeningRef.current = false;
        setIsListening(false);
      }
    },
    [processSttCommand, speak]
  );

  useEffect(() => {
    startRecognitionLoopRef.current = () => startSpeechRecognition(true);
  }, [startSpeechRecognition]);

  const toggleWakeMode = useCallback(() => {
    const next = !wakeModeRef.current;
    wakeModeRef.current = next;
    setWakeMode(next);
    if (next) {
      sakshiActiveRef.current = false;
      setSakshiActive(false);
      setSttTranscript('Standby: Say "Open Sakshi" to start interacting…');
      setTtsResponseText('Waiting for you to say "Open Sakshi".');
      startSpeechRecognition(true);
    } else {
      sakshiActiveRef.current = false;
      setSakshiActive(false);
      recognitionRef.current?.stop();
      setSttTranscript(
        'Tap "Talk to Sakshi" or turn on "Open Sakshi" to ask where anything is.'
      );
    }
  }, [startSpeechRecognition]);

  useEffect(() => {
    let active = true;
    async function verifyAuth() {
      const token = localStorage.getItem("sakshi_token");
      if (!token) {
        if (active) {
          setIsAuthenticated(false);
          setAuthChecked(true);
        }
        return;
      }
      try {
        const res = await fetch("/api/auth/me", {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (!res.ok) {
          localStorage.removeItem("sakshi_token");
          localStorage.removeItem("sakshi_user");
          if (active) {
            setIsAuthenticated(false);
            setAuthChecked(true);
          }
          return;
        }
        const data = await res.json();
        if (active) {
          setCurrentUser(data.user);
          setIsAuthenticated(true);
          setAuthChecked(true);
        }
      } catch {
        const cached = localStorage.getItem("sakshi_user");
        if (cached && active) {
          try {
            setCurrentUser(JSON.parse(cached));
            setIsAuthenticated(true);
            setAuthChecked(true);
            return;
          } catch {}
        }
        if (active) {
          setIsAuthenticated(false);
          setAuthChecked(true);
        }
      }
    }

    async function checkHealth() {
      try {
        const res = await fetch("/health");
        if (!res.ok) throw new Error();
        setBackendStatus({ ok: true, label: "Online" });
      } catch {
        setBackendStatus({ ok: false, label: "Offline" });
      }
    }

    verifyAuth();
    checkHealth();
    populateCameras();

    return () => {
      active = false;
      clearTimeout(resumeListenTimerRef.current);
      stopLiveCamera();
      recognitionRef.current?.abort();
    };
  }, [populateCameras, router, stopLiveCamera]);

  const handleLogout = useCallback(async () => {
    stopLiveCamera();
    recognitionRef.current?.abort();
    const token = localStorage.getItem("sakshi_token");
    localStorage.removeItem("sakshi_token");
    localStorage.removeItem("sakshi_user");
    if (token) {
      fetch("/api/auth/logout", {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
      }).catch(() => {});
    }
    setCurrentUser(null);
    setIsAuthenticated(false);
  }, [stopLiveCamera]);

  useEffect(() => {
    function onKeyDown(e) {
      if (document.activeElement?.tagName === "SELECT") return;
      const key = e.key.toLowerCase();
      if (key === " " || key === "c") {
        e.preventDefault();
        if (isLiveRef.current) stopLiveCamera();
        else startLiveCamera();
      } else if (key === "m") {
        setAutoSpeak((prev) => {
          const next = !prev;
          if (!next && "speechSynthesis" in window) window.speechSynthesis.cancel();
          return next;
        });
      } else if (key === "v") {
        startSpeechRecognition(false);
      } else if (key === "w") {
        toggleWakeMode();
      }
    }

    function onResize() {
      const video = videoRef.current;
      if (lastResultRef.current && isLiveRef.current && video?.videoWidth) {
        drawOverlay(lastResultRef.current, video.videoWidth, video.videoHeight);
      }
    }

    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("resize", onResize);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("resize", onResize);
    };
  }, [drawOverlay, speak, startLiveCamera, startSpeechRecognition, stopLiveCamera, toggleWakeMode]);

  const objects = result?.objects || [];
  const topObject = objects[0];

  if (!authChecked) {
    return (
      <main className="auth-shell" role="main">
        <div className="auth-card card">
          <div className="auth-header">
            <img
              src="/sakshi-logo.jpg"
              alt="SAKSHI logo"
              className="brand-logo"
              width={72}
              height={72}
            />
            <h1>SAKSHI</h1>
            <p className="auth-subtitle">Loading your workspace…</p>
          </div>
        </div>
      </main>
    );
  }

  if (!isAuthenticated) {
    return (
      <AuthPage
        initialMode="login"
        onAuthSuccess={(user) => {
          setCurrentUser(user);
          setIsAuthenticated(true);
          setAuthChecked(true);
        }}
      />
    );
  }

  return (
    <>
      <a className="skip-link" href="#main-content">
        Skip to main controls
      </a>

      <header className="top-bar" role="banner">
        <div className="brand">
          <img
            src="/sakshi-logo.jpg"
            alt="SAKSHI logo"
            className="brand-logo"
            width={48}
            height={48}
          />
          <div>
            <h1>SAKSHI</h1>
          </div>
        </div>

        <div className="status-pills" aria-label="System Status">
          {wakeMode && (
            <span className={`pill ${sakshiActive ? "pill-ok" : "pill-listening"}`}>
              {sakshiActive ? "Sakshi Active" : 'Waiting for "Open Sakshi"'}
            </span>
          )}
          <span
            className={`pill ${
              backendStatus.ok === null
                ? "pill-neutral"
                : backendStatus.ok
                ? "pill-ok"
                : "pill-error"
            }`}
          >
            {backendStatus.label}
          </span>
          {currentUser && (
            <span className="pill pill-neutral" title={currentUser.email}>
              👤 {currentUser.name}
            </span>
          )}
          <Link href="/login" className="header-link">
            Login
          </Link>
          <Link href="/register" className="header-link">
            Register
          </Link>
          <button type="button" className="logout-btn" onClick={handleLogout}>
            Logout
          </button>
        </div>
      </header>

      <main id="main-content" className="layout" role="main">
        <section className="camera-panel card" aria-labelledby="camera-heading">
          <div className="panel-header">
            <div>
              <h2 id="camera-heading">Live Camera Vision</h2>
              <p id="camera-status-text" className="muted" aria-live="polite">
                {cameraStatusText}
              </p>
            </div>

            <div className="live-toggle-wrap">
              <button
                type="button"
                className={`btn btn-primary btn-xl ${isLive ? "is-live" : ""}`}
                aria-pressed={isLive}
                aria-describedby="camera-status-text"
                onClick={() => (isLive ? stopLiveCamera() : startLiveCamera())}
              >
                <span className="btn-dot" aria-hidden="true" />
                <span>{isLive ? "Turn Off Live Camera" : "Turn On Live Camera"}</span>
              </button>
            </div>
          </div>

          <div className="viewport-frame">
            <video
              ref={videoRef}
              className="camera-video"
              autoPlay
              playsInline
              muted
              aria-label="Live camera preview"
            />
            <canvas ref={canvasRef} className="overlay-canvas" aria-hidden="true" />

            {!isLive && (
              <div className="idle-placeholder">
                <div className="idle-icon-ring" aria-hidden="true">
                  📷
                </div>
                <p className="idle-title">Camera Ready</p>
                <p className="idle-desc">
                  Turn on <strong>Live Camera</strong> or say{" "}
                  <strong>&quot;Open Sakshi&quot;</strong> to detect objects around you with
                  direction and distance.
                </p>
              </div>
            )}

            {topObject?.distance === "very close" && (
              <div className="urgent-banner" role="alert" aria-live="assertive">
                {topObject.message}
              </div>
            )}
          </div>

          <div
            className="action-bar"
            role="toolbar"
            aria-label="Voice Controls"
          >
            <button
              type="button"
              className={`btn btn-accent-outline ${wakeMode ? "is-listening" : ""}`}
              aria-pressed={wakeMode}
              onClick={toggleWakeMode}
            >
              {wakeMode
                ? sakshiActive
                  ? '🟢 Sakshi Active ("Close Sakshi" to pause)'
                  : '👂 Listening for "Open Sakshi"…'
                : '🗣️ Say "Open Sakshi"'}
            </button>

            <button
              type="button"
              className={`btn btn-accent-outline ${isListening ? "is-listening" : ""}`}
              aria-pressed={isListening}
              onClick={() => startSpeechRecognition(false)}
            >
              {isListening ? "🎙️ Listening…" : "🎙️ Talk to Sakshi"}
            </button>

            <button
              type="button"
              className="btn btn-secondary"
              aria-pressed={autoSpeak}
              onClick={() => {
                const next = !autoSpeak;
                setAutoSpeak(next);
                if (!next && "speechSynthesis" in window) {
                  window.speechSynthesis.cancel();
                }
              }}
            >
              {autoSpeak ? "🔊 Voice: ON" : "🔇 Voice: Muted"}
            </button>
          </div>

          <div className="summary-box" aria-live="polite">
            <span className="summary-label">Current Guidance</span>
            <p className="summary-text">
              {result?.scene_summary || "Waiting for live camera or voice command…"}
            </p>
          </div>
        </section>

        <aside className="side-column">
          <section className="card" aria-labelledby="voice-io-heading">
            <div className="section-head">
              <h2 id="voice-io-heading">Talk to Sakshi</h2>
              <span className={`pill ${isListening ? "pill-listening" : "pill-neutral"}`}>
                {isListening ? "Listening…" : "Mic Ready"}
              </span>
            </div>

            <div className="voice-io-block">
              <span className="summary-label">You</span>
              <p className="voice-text" aria-live="polite">
                {sttTranscript}
              </p>
            </div>

            <div className="voice-io-block">
              <span className="summary-label">Sakshi</span>
              <p className="voice-text voice-answer" aria-live="polite">
                {ttsResponseText}
              </p>
            </div>

            {qaHistory.length > 0 && (
              <ul className="qa-history" aria-label="Recent Voice Questions and Answers">
                {qaHistory.map((turn, i) => (
                  <li key={i} className="qa-turn">
                    <div>
                      <strong>Q:</strong> {turn.question}
                    </div>
                    <div>
                      <strong>A:</strong> {turn.answer}
                    </div>
                  </li>
                ))}
              </ul>
            )}

            <audio ref={audioRef} hidden />
          </section>

          <section className="card" aria-labelledby="detections-heading">
            <div className="section-head">
              <h2 id="detections-heading">Detected Objects</h2>
              <span className="pill pill-accent">
                {objects.length} {objects.length === 1 ? "object" : "objects"}
              </span>
            </div>

            <ul className="detections-list" aria-live="polite">
              {objects.length === 0 ? (
                <li className="empty-state">
                  {isLive
                    ? "Path looks clear. No objects detected in view."
                    : "No objects detected yet. Turn on Live Camera."}
                </li>
              ) : (
                objects.map((obj, idx) => {
                  const slug = obj.distance.replace(/\s+/g, "-");
                  const sign = obj.angle_deg > 0 ? "+" : "";
                  return (
                    <li
                      key={`${obj.object}-${idx}`}
                      className={`det-card urgency-${slug}`}
                    >
                      <div className="det-top">
                        <span className="det-name">{obj.object}</span>
                        <span className={`det-badge badge-${slug}`}>
                          {obj.distance} • {obj.distance_m.toFixed(1)} m
                        </span>
                      </div>
                      <div className="det-metrics">
                        <span>
                          Direction: <strong>{obj.direction}</strong> ({sign}
                          {obj.angle_deg}°)
                        </span>
                        <span>
                          Height: <strong>{obj.vertical}</strong>
                        </span>
                        <span>
                          Conf: <strong>{Math.round(obj.confidence * 100)}%</strong>
                        </span>
                      </div>
                    </li>
                  );
                })
              )}
            </ul>
          </section>

          <section className="card" aria-labelledby="settings-heading">
            <details className="settings-details">
              <summary id="settings-heading">
                <span>Voice &amp; Camera Settings</span>
                <span className="pill pill-neutral">Adjust</span>
              </summary>

              <div className="settings-grid">
                <div className="setting-row">
                  <label htmlFor="lang-select">Language</label>
                  <select
                    id="lang-select"
                    value={langCode}
                    onChange={(e) => setLangCode(e.target.value)}
                  >
                    {LANGUAGES.map((l) => (
                      <option key={l.code} value={l.code}>
                        {l.label}
                      </option>
                    ))}
                  </select>
                </div>

                {cameras.length > 1 && (
                  <div className="setting-row">
                    <label htmlFor="camera-select">Camera Source</label>
                    <select
                      id="camera-select"
                      value={selectedCamera}
                      onChange={(e) => {
                        const nextId = e.target.value;
                        setSelectedCamera(nextId);
                        if (isLive) {
                          stopLiveCamera();
                          startLiveCamera(nextId);
                        }
                      }}
                    >
                      <option value="">Default / Rear Camera</option>
                      {cameras.map((cam, idx) => (
                        <option key={cam.deviceId || idx} value={cam.deviceId}>
                          {cam.label || `Camera ${idx + 1}`}
                        </option>
                      ))}
                    </select>
                  </div>
                )}

                <div className="setting-row">
                  <label htmlFor="speech-rate-slider">
                    Voice Speed: <strong>{speechRate.toFixed(2)}×</strong>
                  </label>
                  <input
                    id="speech-rate-slider"
                    type="range"
                    min="0.75"
                    max="1.60"
                    step="0.05"
                    value={speechRate}
                    onChange={(e) => setSpeechRate(parseFloat(e.target.value))}
                  />
                </div>
              </div>
            </details>
          </section>
        </aside>
      </main>
    </>
  );
}
