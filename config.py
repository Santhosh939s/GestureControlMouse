"""
config.py — Tunable parameters for Hand Gesture Mouse Control
"""
import pyautogui

# ── Camera ────────────────────────────────────────────────────────────────────
CAMERA_DEFAULT_INDEX = 0          # Primary webcam index (auto-scans 0-5)
FRAME_WIDTH  = 640
FRAME_HEIGHT = 480

# ── Screen ────────────────────────────────────────────────────────────────────
SCREEN_W, SCREEN_H = pyautogui.size()

# Active region of the camera frame used for cursor mapping (centre crop)
# Values are fractions of the frame (0.0 – 1.0)
ACTIVE_LEFT   = 0.12
ACTIVE_RIGHT  = 0.88
ACTIVE_TOP    = 0.12
ACTIVE_BOTTOM = 0.88

# ── Smoothing (Velocity-Adaptive EMA + Deadzone) ──────────────────────────────
SMOOTHING_FACTOR     = 0.28       # Base EMA alpha for slow/precise movement
SMOOTHING_MAX_ALPHA  = 0.70       # Fast-sweep EMA alpha for responsive travel
CURSOR_DEADZONE_PX   = 2.5        # Ignore sub-pixel jitter below this distance

# ── Gesture Thresholds ────────────────────────────────────────────────────────
# Ratios normalized by hand scale (WRIST -> MIDDLE_MCP distance), so gestures
# stay consistent regardless of how close or far your hand is from the camera.
PINCH_ENTER_RATIO       = 0.30    # Index–Thumb pinch start threshold
PINCH_EXIT_RATIO        = 0.40    # Index–Thumb release threshold (hysteresis)
RIGHT_CLICK_RATIO       = 0.24    # Index–Middle tips touching threshold
DRAG_HOLD_FRAMES        = 10      # Frames pinch must be held before drag starts
SCROLL_THRESH_RATIO     = 0.045   # Vertical motion ratio to trigger scroll
SCROLL_SPEED            = 45      # Win32 wheel delta per scroll tick (120 = 1 notch)

# ── Debounce (Frames) ─────────────────────────────────────────────────────────
CLICK_COOLDOWN_FRAMES   = 10      # Min frames between consecutive left clicks
RIGHT_CLICK_COOLDOWN    = 18      # Min frames between consecutive right clicks

# ── MediaPipe ─────────────────────────────────────────────────────────────────
MP_MAX_HANDS            = 1
MP_MODEL_COMPLEXITY     = 0       # 0 = Lite (fastest FPS), 1 = Full
MP_DETECTION_CONFIDENCE = 0.55
MP_TRACKING_CONFIDENCE  = 0.55

# ── Overlay / Display ─────────────────────────────────────────────────────────
SHOW_OVERLAY            = True
SHOW_FPS                = True
WINDOW_TITLE            = "Hand Gesture Mouse Control  |  Press Q to quit"
WEB_HOST                = "localhost"
WEB_PORT                = 5000
