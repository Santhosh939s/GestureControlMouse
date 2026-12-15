"""
main.py — Jarvis Gesture + Voice Mouse & Keyboard Control System
Entry point:
  - Opens webcam & tracks hand gestures for mouse control
  - Runs offline Vosk wake-word listener ("Hey Jarvis") + local Ollama small LLM
  - Drives OS mouse & keyboard via PyAutoGUI
  - Serves live interactive dashboard at http://localhost:5000

Controls:
  Q / ESC — quit
  V       — wake / sleep Jarvis voice listener
  M       — mute / unmute microphone
  P       — pause / resume hand-gesture mouse control
  S       — toggle overlay skeleton
"""
import time
import threading
import cv2
import numpy as np
import webbrowser

import config
import server as srv
from hand_detector import HandDetector
from gesture_classifier import GestureClassifier, Gesture
from mouse_controller import MouseController
from keyboard_controller import KeyboardController
from command_router import CommandRouter
from voice_engine import VoiceEngine

# ── Colour palette ────────────────────────────────────────────────────────────
GESTURE_COLOURS = {
    Gesture.MOVE:        (0,  200,  80),
    Gesture.LEFT_CLICK:  (60,  60, 220),
    Gesture.RIGHT_CLICK: (0,  165, 255),
    Gesture.DRAG:        (200, 100, 255),
    Gesture.SCROLL_UP:   (0,  220, 180),
    Gesture.SCROLL_DOWN: (0,  220, 180),
    Gesture.IDLE:        (120, 120, 120),
    Gesture.NONE:        (60,  60,  60),
}
VOICE_COLOURS = {
    "AWAKE":        (0,  230, 180),
    "PROCESSING":   (0,  190, 255),
    "SLEEPING":     (140, 140, 140),
    "MUTED":        (70,  70, 220),
    "DISABLED":     (80,  80, 140),
    "INITIALIZING": (0,  165, 255),
}
ACCENT  = (0,  220, 180)
DIM     = (130, 130, 130)
WHITE   = (230, 230, 230)
DARK    = (20,  20,  20)
WARN    = (0,  165, 255)


def open_camera():
    """
    Scans camera indices (0..5) using DirectShow, Media Foundation, and Default backends.
    Validates that the camera gives a LIVE (changing) video feed, avoiding frozen/virtual devices.
    """
    def is_live(cap, samples=5):
        """Returns True if camera feed is actually live (frames change over time)."""
        frames = []
        for _ in range(samples):
            ret, f = cap.read()
            if ret and f is not None:
                frames.append(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).astype(np.float32))
            time.sleep(0.04)
        if len(frames) < 2:
            return False
        diffs = [np.mean(np.abs(frames[i+1] - frames[i])) for i in range(len(frames)-1)]
        motion = np.mean(diffs)
        return motion > 0.01

    backends = [
        (cv2.CAP_DSHOW, "DirectShow"),
        (cv2.CAP_MSMF,  "MediaFoundation"),
        (cv2.CAP_ANY,   "Default"),
    ]

    print("  Searching for active webcam...", flush=True)
    for idx in range(6):
        for backend, bname in backends:
            cap = cv2.VideoCapture(idx, backend)
            if cap.isOpened():
                time.sleep(0.3)
                ret, frame = cap.read()
                if ret and frame is not None:
                    if is_live(cap):
                        print(f"  SUCCESS: Found live camera at index {idx} ({bname}) — resolution {frame.shape[1]}x{frame.shape[0]}", flush=True)
                        cap.set(cv2.CAP_PROP_FRAME_WIDTH,  config.FRAME_WIDTH)
                        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, config.FRAME_HEIGHT)
                        return cap
                    else:
                        print(f"  Camera {idx} ({bname}) opened but appears static/virtual, checking next...", flush=True)
                cap.release()

    return None


def draw_overlay(frame, landmarks, status_label, gesture, fps, paused, detector, voice_snap):
    h, w = frame.shape[:2]

    if landmarks and config.SHOW_OVERLAY:
        detector.draw(frame, landmarks)

    # Top bar
    cv2.rectangle(frame, (0, 0), (w, 58), DARK, -1)
    cv2.putText(frame, "JARVIS GESTURE + VOICE", (12, 26),
                cv2.FONT_HERSHEY_SIMPLEX, 0.65, ACCENT, 2, cv2.LINE_AA)

    v_state = voice_snap.get("voice_state", "SLEEPING")
    v_col = VOICE_COLOURS.get(v_state, DIM)
    if v_state == "AWAKE":
        v_badge = f"JARVIS: LISTENING ({voice_snap.get('awake_seconds_left', 0):.0f}s)"
    elif v_state == "SLEEPING":
        v_badge = "JARVIS: SLEEPING ('Hey Jarvis')"
    else:
        v_badge = f"JARVIS: {v_state}"

    cv2.putText(frame, v_badge, (12, 48),
                cv2.FONT_HERSHEY_SIMPLEX, 0.45, v_col, 1, cv2.LINE_AA)

    if config.SHOW_FPS:
        cv2.putText(frame, f"FPS: {fps:.0f}", (w - 95, 26),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, DIM, 1, cv2.LINE_AA)

    cv2.putText(frame, "localhost:5000", (w - 118, 48),
                cv2.FONT_HERSHEY_SIMPLEX, 0.4, (80, 160, 80), 1, cv2.LINE_AA)

    # Active voice command line
    partial = voice_snap.get("last_partial", "")
    cmd_text = f"Hearing: {partial}" if partial else voice_snap.get("last_command", "")
    if cmd_text:
        cv2.putText(frame, cmd_text[:68], (12, 76),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.44, WHITE if partial else DIM, 1, cv2.LINE_AA)

    # Bottom bar
    bar_h = 54
    cv2.rectangle(frame, (0, h - bar_h), (w, h), DARK, -1)
    col = GESTURE_COLOURS.get(gesture, DIM)
    cv2.circle(frame, (18, h - bar_h // 2), 7, col, -1)
    cv2.putText(frame, status_label, (32, h - bar_h // 2 + 6),
                cv2.FONT_HERSHEY_SIMPLEX, 0.65, col, 2, cv2.LINE_AA)

    if paused:
        cv2.putText(frame, "MOUSE PAUSED", (w - 165, h - bar_h // 2 + 6),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.58, WARN, 2, cv2.LINE_AA)

    # Active region box
    x1 = int(config.ACTIVE_LEFT  * w);  x2 = int(config.ACTIVE_RIGHT  * w)
    y1 = int(config.ACTIVE_TOP   * h);  y2 = int(config.ACTIVE_BOTTOM * h)
    cv2.rectangle(frame, (x1, y1), (x2, y2), (50, 50, 50), 1)
    cv2.putText(frame, "[mirrored view]", (x1 + 4, y1 + 18),
                cv2.FONT_HERSHEY_SIMPLEX, 0.38, (70, 70, 70), 1, cv2.LINE_AA)

    # Legend
    cv2.putText(frame, "V Wake  |  M Mute  |  P Pause Mouse  |  S Skeleton  |  Q Quit",
                (12, h - bar_h - 10),
                cv2.FONT_HERSHEY_SIMPLEX, 0.39, DIM, 1, cv2.LINE_AA)

    return frame


def main():
    print("=" * 64)
    print("  Jarvis — Hand Gesture & Voice Mouse/Keyboard Control")
    print("=" * 64)

    # ── Initialise gesture + voice pipeline ───────────────────────────────────
    detector   = HandDetector()
    classifier = GestureClassifier()
    controller = MouseController()
    keyboard   = KeyboardController()

    paused_lock = threading.Lock()
    paused = False

    def set_mouse_paused(val: bool):
        nonlocal paused
        with paused_lock:
            paused = bool(val)

    def toggle_mouse_paused() -> bool:
        nonlocal paused
        with paused_lock:
            paused = not paused
            return paused

    router = CommandRouter(
        mouse=controller,
        keyboard=keyboard,
        on_pause_mouse=set_mouse_paused,
    )
    voice_engine = VoiceEngine(router=router)

    srv.register_callbacks(
        wake=voice_engine.wake,
        sleep=voice_engine.sleep,
        toggle_mute=voice_engine.toggle_mute,
        toggle_wake_on_click=lambda: voice_engine.set_wake_on_click(not voice_engine.wake_on_click),
        toggle_pause=toggle_mouse_paused,
        run_command=voice_engine.execute_text_command,
    )

    # ── Start Flask server in background thread ────────────────────────────────
    flask_thread = threading.Thread(
        target=srv.run_server, kwargs={"host": "localhost", "port": 5000},
        daemon=True
    )
    flask_thread.start()
    print("  Dashboard -> http://localhost:5000", flush=True)

    # ── Start Voice Engine ("Hey Jarvis") ─────────────────────────────────────
    voice_engine.start()

    # ── Open browser after a short delay ──────────────────────────────────────
    def open_browser():
        time.sleep(1.5)
        webbrowser.open("http://localhost:5000")
    threading.Thread(target=open_browser, daemon=True).start()

    cap = open_camera()
    if cap is None:
        print("ERROR: Could not open any camera. Check connections.")
        voice_engine.stop()
        router.shutdown()
        return

    prev_t = time.time()
    srv.update_state(active=True)
    print("  Ready! Show your hand OR say 'Hey Jarvis' followed by a command.")
    print("  Hotkeys: V (Wake/Sleep), M (Mute), P (Pause Mouse), S (Skeleton), Q (Quit)")
    print("-" * 64)

    try:
        while True:
            ret, frame = cap.read()
            if not ret:
                continue

            frame = cv2.flip(frame, 1)

            now    = time.time()
            fps    = 1.0 / max(now - prev_t, 1e-6)
            prev_t = now

            with paused_lock:
                is_paused = paused

            landmarks = detector.process(frame)
            state     = classifier.classify(landmarks if not is_paused else None)

            if not is_paused:
                status = controller.update(state)
                if state.gesture in (Gesture.LEFT_CLICK, Gesture.RIGHT_CLICK):
                    voice_engine.notify_click()
            else:
                status = "MOUSE PAUSED"

            voice_snap = voice_engine.get_snapshot()

            # ── Push to web dashboard ──────────────────────────────────────────
            srv.update_state(
                gesture=state.gesture.name,
                label=status,
                fps=round(fps, 1),
                paused=is_paused,
                active=True,
                **voice_snap,
            )

            frame = draw_overlay(frame, landmarks, status, state.gesture, fps, is_paused, detector, voice_snap)
            cv2.imshow(config.WINDOW_TITLE, frame)

            key = cv2.waitKey(1) & 0xFF
            if key in (ord('q'), 27):
                break
            elif key == ord('p'):
                now_paused = toggle_mouse_paused()
                print(f"  [{'MOUSE PAUSED' if now_paused else 'MOUSE RESUMED'}]", flush=True)
            elif key == ord('s'):
                config.SHOW_OVERLAY = not config.SHOW_OVERLAY
            elif key == ord('v'):
                if voice_engine.state == "AWAKE":
                    voice_engine.sleep()
                else:
                    voice_engine.wake(reason="Hotkey V")
            elif key == ord('m'):
                m_state = voice_engine.toggle_mute()
                print(f"  [{'MIC MUTED' if m_state else 'MIC ACTIVE'}]", flush=True)
    finally:
        srv.update_state(active=False)
        voice_engine.stop()
        router.shutdown()
        cap.release()
        cv2.destroyAllWindows()
        print("\n  Goodbye!")


if __name__ == "__main__":
    main()
