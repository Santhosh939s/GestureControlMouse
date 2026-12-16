"""
gesture_classifier.py — Scale-invariant, hysteresis-backed gesture engine
"""
from dataclasses import dataclass
from enum import Enum, auto
from typing import List, Optional
import config
from hand_detector import HandDetector, Landmark


class Gesture(Enum):
    NONE        = auto()   # No hand / unknown
    IDLE        = auto()   # Fist / neutral / waiting
    MOVE        = auto()   # Index only → move cursor
    LEFT_CLICK  = auto()   # Index–Thumb pinch tap
    RIGHT_CLICK = auto()   # Index–Middle tap
    DRAG        = auto()   # Pinch hold
    SCROLL_UP   = auto()   # Two fingers moving up
    SCROLL_DOWN = auto()   # Two fingers moving down


@dataclass
class GestureState:
    gesture: Gesture = Gesture.NONE
    cursor_x: float  = 0.5     # normalised 0–1
    cursor_y: float  = 0.5
    scroll_delta: int = 0


class GestureClassifier:
    """
    Stateful gesture classifier. Call `classify(landmarks)` each frame.
    Uses palm-scale normalisation and pinch hysteresis for stability.
    """

    def __init__(self):
        self._pinching               = False
        self._pinch_hold_frames      = 0
        self._click_cooldown         = 0
        self._right_click_cooldown   = 0
        self._prev_middle_y: Optional[float] = None

    # ─── Public API ───────────────────────────────────────────────────────────

    def reset(self):
        """Reset transient hold/scroll tracking state (keeps cooldowns)."""
        self._pinching = False
        self._pinch_hold_frames = 0
        self._prev_middle_y = None

    def classify(self, landmarks: Optional[List[Landmark]]) -> GestureState:
        """Main entry — returns a GestureState for the current frame."""
        self._tick_cooldowns()

        if landmarks is None:
            self.reset()
            return GestureState(gesture=Gesture.NONE)

        fingers = HandDetector.fingers_up(landmarks)
        index_up, middle_up, ring_up, pinky_up = fingers

        idx_tip   = landmarks[HandDetector.INDEX_TIP]
        mid_tip   = landmarks[HandDetector.MIDDLE_TIP]
        thumb_tip = landmarks[HandDetector.THUMB_TIP]

        scale         = HandDetector.hand_scale(landmarks)
        pinch_ratio   = HandDetector.distance(idx_tip, thumb_tip) / scale
        idx_mid_ratio = HandDetector.distance(idx_tip, mid_tip) / scale

        state = GestureState(cursor_x=idx_tip.x, cursor_y=idx_tip.y)

        # ── Active pinch / click / drag state (with hysteresis) ───────────────
        if self._pinching:
            if pinch_ratio < config.PINCH_EXIT_RATIO and not middle_up:
                self._pinch_hold_frames += 1
                self._prev_middle_y = None
                if self._pinch_hold_frames >= config.DRAG_HOLD_FRAMES:
                    state.gesture = Gesture.DRAG
                    state.cursor_x = (idx_tip.x + thumb_tip.x) * 0.5
                    state.cursor_y = (idx_tip.y + thumb_tip.y) * 0.5
                else:
                    # Freeze cursor briefly while distinguishing tap vs drag
                    state.gesture = Gesture.IDLE
                return state
            else:
                # Pinch just released: tap fires LEFT_CLICK, drag ends cleanly
                held_frames = self._pinch_hold_frames
                self._pinching = False
                self._pinch_hold_frames = 0
                if 1 <= held_frames < config.DRAG_HOLD_FRAMES and self._click_cooldown == 0:
                    self._click_cooldown = config.CLICK_COOLDOWN_FRAMES
                    state.gesture = Gesture.LEFT_CLICK
                    return state

        elif not middle_up and pinch_ratio < config.PINCH_ENTER_RATIO:
            self._pinching = True
            self._pinch_hold_frames = 1
            self._prev_middle_y = None
            state.gesture = Gesture.IDLE
            return state

        # ── Two-finger gestures: Right-click & Scroll ─────────────────────────
        if index_up and middle_up and not ring_up and not pinky_up:
            if idx_mid_ratio < config.RIGHT_CLICK_RATIO:
                self._prev_middle_y = None
                if self._right_click_cooldown == 0:
                    self._right_click_cooldown = config.RIGHT_CLICK_COOLDOWN
                    state.gesture = Gesture.RIGHT_CLICK
                else:
                    state.gesture = Gesture.IDLE
                return state

            delta_steps = self._scroll_delta(mid_tip.y, scale)
            if delta_steps != 0:
                state.gesture = Gesture.SCROLL_UP if delta_steps < 0 else Gesture.SCROLL_DOWN
                state.scroll_delta = abs(delta_steps)
            else:
                state.gesture = Gesture.IDLE
            return state

        self._prev_middle_y = None

        # ── Move: index up, others down ───────────────────────────────────────
        if index_up and not middle_up and not ring_up and not pinky_up:
            state.gesture = Gesture.MOVE
            return state

        # ── Fallback (fist / relaxed / unknown) ───────────────────────────────
        state.gesture = Gesture.IDLE
        return state

    # ─── Private ──────────────────────────────────────────────────────────────

    def _tick_cooldowns(self):
        if self._click_cooldown > 0:
            self._click_cooldown -= 1
        if self._right_click_cooldown > 0:
            self._right_click_cooldown -= 1

    def _scroll_delta(self, current_y: float, scale: float) -> int:
        """Return signed scroll intensity based on scale-normalised Y velocity."""
        if self._prev_middle_y is None:
            self._prev_middle_y = current_y
            return 0
        delta = (current_y - self._prev_middle_y) / scale
        self._prev_middle_y = current_y
        thresh = config.SCROLL_THRESH_RATIO
        if abs(delta) <= thresh:
            return 0
        magnitude = min(4, max(1, int(abs(delta) / thresh)))
        return -magnitude if delta < 0 else magnitude
