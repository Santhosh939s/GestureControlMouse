"""
server.py — Flask REST bridge for the live gesture dashboard website.
Runs in a background thread, exposes /api/gesture for the browser to poll.
"""
import os
import threading
from flask import Flask, jsonify, send_from_directory
from flask_cors import CORS

app = Flask(__name__, static_folder=os.path.join(os.path.dirname(__file__), "website"))
CORS(app)

_state_lock = threading.Lock()

# ── Shared state (written by main loop, read by Flask) ───────────────────────
gesture_state: dict = {
    "gesture":  "NONE",
    "label":    "No hand detected",
    "fps":      0,
    "paused":   False,
    "active":   False,   # True when webcam is running
}


def update_state(**kwargs):
    """Thread-safe update of the shared gesture state."""
    with _state_lock:
        gesture_state.update(kwargs)


@app.route("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.route("/api/gesture")
def get_gesture():
    with _state_lock:
        snapshot = dict(gesture_state)
    return jsonify(snapshot)


def run_server(host: str = "localhost", port: int = 5000):
    """Start Flask (blocking). Call in a daemon thread."""
    import logging
    log = logging.getLogger("werkzeug")
    log.setLevel(logging.ERROR)          # suppress request logs
    try:
        app.run(host=host, port=port, debug=False, use_reloader=False)
    except OSError as exc:
        print(f"  [Web Dashboard] Could not bind {host}:{port} ({exc}). Continuing without dashboard.", flush=True)
