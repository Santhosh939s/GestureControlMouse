"""
config.py — Tunable parameters for Gesture + Voice Mouse & Keyboard Control (Jarvis)
"""
import os
import pyautogui

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ── Camera ────────────────────────────────────────────────────────────────────
CAMERA_DEFAULT_INDEX = 0          # Primary webcam index (auto-scans 0-5)
FRAME_WIDTH  = 640
FRAME_HEIGHT = 480

# ── Screen ────────────────────────────────────────────────────────────────────
SCREEN_W, SCREEN_H = pyautogui.size()

# Active region of the camera frame used for cursor mapping (centre crop)
# Values are fractions of the frame (0.0 – 1.0)
ACTIVE_LEFT   = 0.10
ACTIVE_RIGHT  = 0.90
ACTIVE_TOP    = 0.10
ACTIVE_BOTTOM = 0.90

# ── Smoothing ─────────────────────────────────────────────────────────────────
SMOOTHING_FACTOR  = 0.25          # EMA alpha: lower = smoother but laggier

# ── Gesture Thresholds ────────────────────────────────────────────────────────
# Distances are normalised (0–1) relative to frame size
PINCH_THRESHOLD         = 0.045   # Index–Thumb -> left click
RIGHT_CLICK_THRESHOLD   = 0.048   # Index–Middle tap -> right click
DRAG_HOLD_FRAMES        = 12      # Frames pinch must be held before drag starts
SCROLL_SPEED            = 15      # Clicks/units per scroll tick

# ── Debounce ──────────────────────────────────────────────────────────────────
CLICK_COOLDOWN_FRAMES   = 18      # Min frames between consecutive clicks
RIGHT_CLICK_COOLDOWN    = 22

# ── MediaPipe ─────────────────────────────────────────────────────────────────
MP_MAX_HANDS            = 1
MP_DETECTION_CONFIDENCE = 0.55
MP_TRACKING_CONFIDENCE  = 0.55

# ── Overlay / Display ─────────────────────────────────────────────────────────
SHOW_OVERLAY            = True
SHOW_FPS                = True
WINDOW_TITLE            = "Jarvis Gesture & Voice Control  |  Q: Quit  P: Pause  V: Wake"

# ── Voice & Wake Word (Hybrid Vosk Wake + Faster-Whisper Command STT) ─────────
VOICE_ENABLED           = True
VOICE_SAMPLE_RATE       = 16000
VOICE_DEVICE_INDEX      = None    # None = system default microphone
VOSK_MODEL_DIR          = os.path.join(BASE_DIR, "models", "vosk-model-small-en-us-0.15")
VOSK_MODEL_URL          = "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip"

# High-accuracy offline command transcriber (faster-whisper)
WHISPER_ENABLED         = True
WHISPER_MODEL           = "base.en"   # tiny.en (~40MB) or base.en (~75MB, best accuracy/speed)
WHISPER_COMPUTE_TYPE    = "int8"
WHISPER_CPU_THREADS     = 4
WHISPER_BEAM_SIZE       = 1
WHISPER_PROMPT          = (
    "Hey Jarvis, click, double click, right click, scroll up, scroll down, "
    "type, press enter, backspace, copy, paste, select all, undo, save, "
    "open Chrome, Notepad, VS Code, YouTube, switch to, search for."
)

# Wake words (lowercase). Includes common phonetic matches for "Jarvis".
WAKE_WORDS = [
    "hey jarvis",
    "hey jarvice",
    "hi jarvis",
    "ok jarvis",
    "okay jarvis",
    "jarvis",
    "jarvice",
]
SLEEP_WORDS = [
    "go to sleep",
    "jarvis sleep",
    "stop listening",
    "sleep now",
]
VOICE_ACTIVE_TIMEOUT_SEC = 18.0   # Seconds Jarvis stays awake after wake/command/click
WAKE_ON_CLICK            = False  # If True, any hand pinch-click also wakes Jarvis
CLICK_EXTENDS_WAKE       = True   # Clicking while awake resets the listening timer
AUDIO_CHIMES_ENABLED     = True   # Play subtle Windows beeps on wake / action / sleep
TTS_ENABLED              = False  # Spoken responses via pyttsx3 (optional; beeps are faster)

# ── Keyboard Control ──────────────────────────────────────────────────────────
TYPING_INTERVAL          = 0.008  # Delay between keystrokes for short text
USE_CLIPBOARD_FOR_TEXT   = True   # Use clipboard paste for multi-word / symbol typing

# ── Local Small LLM (Ollama) ──────────────────────────────────────────────────
LLM_ENABLED              = True
LLM_MODEL                = "qwen3:1.7b"
OLLAMA_HOST              = "http://localhost:11434"
LLM_AUTO_START_OLLAMA    = True   # Automatically launch `ollama serve` if installed
LLM_TIMEOUT_SEC          = 45.0
LLM_KEEP_ALIVE           = "10m"
