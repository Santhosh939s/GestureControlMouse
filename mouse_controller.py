"""
mouse_controller.py — Translates GestureState into real mouse actions via PyAutoGUI
"""
import math
import pyautogui
import config
from gesture_classifier import Gesture, GestureState


pyautogui.FAILSAFE = True
pyautogui.PAUSE    = 0         # Remove built-in delay (we control timing via FPS)


class MouseController:
    """
    Consumes GestureState objects and drives the OS mouse accordingly.
    Applies deadzone filtering and velocity-adaptive EMA smoothing.
    """

    def __init__(self):
        self._smooth_x: float = config.SCREEN_W / 2
        self._smooth_y: float = config.SCREEN_H / 2
        self._dragging: bool  = False

    def release(self):
        """Ensure any held mouse button is released cleanly (e.g., on pause or exit)."""
        self._end_drag()

    def update(self, state: GestureState) -> str:
        """
        Apply the gesture to the mouse. Returns a human-readable status label
        for the overlay.
        """
        if state.gesture == Gesture.NONE:
            self._end_drag()
            return "No hand detected"

        if state.gesture == Gesture.IDLE:
            self._end_drag()
            return "Idle"

        try:
            # Only update cursor position during MOVE and DRAG so click taps
            # remain locked onto the target under the cursor.
            if state.gesture in (Gesture.MOVE, Gesture.DRAG):
                self._move_cursor(state.cursor_x, state.cursor_y)

            if state.gesture == Gesture.MOVE:
                self._end_drag()
                return "Move"

            if state.gesture == Gesture.LEFT_CLICK:
                self._end_drag()
                pyautogui.click()
                return "LEFT CLICK ●"

            if state.gesture == Gesture.RIGHT_CLICK:
                self._end_drag()
                pyautogui.rightClick()
                return "RIGHT CLICK ◎"

            if state.gesture == Gesture.DRAG:
                if not self._dragging:
                    pyautogui.mouseDown()
                    self._dragging = True
                return "DRAG ✥"

            if state.gesture == Gesture.SCROLL_UP:
                self._end_drag()
                amount = max(1, state.scroll_delta) * config.SCROLL_SPEED
                pyautogui.scroll(amount)
                return "Scroll ↑"

            if state.gesture == Gesture.SCROLL_DOWN:
                self._end_drag()
                amount = max(1, state.scroll_delta) * config.SCROLL_SPEED
                pyautogui.scroll(-amount)
                return "Scroll ↓"
        except pyautogui.FailSafeException:
            self._end_drag()
            return "FailSafe (corner)"

        return "—"

    # ─── Private ──────────────────────────────────────────────────────────────

    def _move_cursor(self, norm_x: float, norm_y: float):
        """Map normalised (0–1) hand position to screen coords with adaptive smoothing."""
        ax = config.ACTIVE_LEFT
        bx = config.ACTIVE_RIGHT
        ay = config.ACTIVE_TOP
        by = config.ACTIVE_BOTTOM

        # Clamp and re-normalise within active region
        rx = max(0.0, min(1.0, (norm_x - ax) / max(bx - ax, 1e-6)))
        ry = max(0.0, min(1.0, (norm_y - ay) / max(by - ay, 1e-6)))

        # Frame is already mirrored via cv2.flip(frame, 1) in main loop.
        # Keep 1px margin from exact corners to avoid accidental PyAutoGUI failsafe.
        target_x = max(1.0, min(config.SCREEN_W - 2.0, rx * config.SCREEN_W))
        target_y = max(1.0, min(config.SCREEN_H - 2.0, ry * config.SCREEN_H))

        dist = math.hypot(target_x - self._smooth_x, target_y - self._smooth_y)
        if dist < config.CURSOR_DEADZONE_PX:
            return

        # Velocity-adaptive EMA: steady at low speed, responsive on fast sweeps
        t = min(1.0, dist / 140.0)
        alpha = config.SMOOTHING_FACTOR + t * (config.SMOOTHING_MAX_ALPHA - config.SMOOTHING_FACTOR)
        self._smooth_x = alpha * target_x + (1.0 - alpha) * self._smooth_x
        self._smooth_y = alpha * target_y + (1.0 - alpha) * self._smooth_y

        pyautogui.moveTo(int(self._smooth_x), int(self._smooth_y))

    def _end_drag(self):
        if self._dragging:
            try:
                pyautogui.mouseUp()
            except pyautogui.FailSafeException:
                pass
            self._dragging = False
