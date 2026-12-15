"""
server.py — Flask REST bridge for the live Gesture + Jarvis Voice Dashboard.
Runs in a background thread, exposes /api/gesture (and interactive voice/mouse endpoints).
"""
import logging
import os
import threading
from typing import Callable, Dict, Optional
from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS

app = Flask(__name__, static_folder=os.path.join(os.path.dirname(__file__), "website"))
CORS(app)

_state_lock = threading.Lock()

# ── Shared state (written by main/voice loops, read by Flask) ────────────────
gesture_state: dict = {
    "gesture": "NONE",
    "label": "No hand detected",
    "fps": 0,
    "paused": False,
    "active": False,
    "voice_state": "SLEEPING",
    "muted": False,
    "wake_on_click": False,
    "stt_engine": "loading",
    "wake_word": "Hey Jarvis",
    "awake_seconds_left": 0.0,
    "last_transcript": "",
    "last_partial": "",
    "last_command": "Say 'Hey Jarvis' to wake",
    "last_source": "",
    "llm_status": "checking",
    "llm_model": "qwen3:1.7b",
    "history": [],
}

# Interactive hooks wired by main.py
_callbacks: Dict[str, Optional[Callable]] = {
    "wake": None,
    "sleep": None,
    "toggle_mute": None,
    "toggle_wake_on_click": None,
    "toggle_pause": None,
    "run_command": None,
}


def register_callbacks(**kwargs):
    for key, fn in kwargs.items():
        if key in _callbacks:
            _callbacks[key] = fn


def update_state(**kwargs):
    with _state_lock:
        gesture_state.update(kwargs)


@app.route("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.route("/api/gesture")
@app.route("/api/state")
def get_gesture():
    with _state_lock:
        return jsonify(dict(gesture_state))


@app.route("/api/voice/wake", methods=["POST"])
def api_wake():
    fn = _callbacks.get("wake")
    if fn:
        fn("Dashboard")
    return jsonify({"ok": True})


@app.route("/api/voice/sleep", methods=["POST"])
def api_sleep():
    fn = _callbacks.get("sleep")
    if fn:
        fn()
    return jsonify({"ok": True})


@app.route("/api/voice/toggle_mute", methods=["POST"])
def api_toggle_mute():
    fn = _callbacks.get("toggle_mute")
    muted = fn() if fn else False
    return jsonify({"ok": True, "muted": muted})


@app.route("/api/voice/toggle_wake_on_click", methods=["POST"])
def api_toggle_wake_on_click():
    fn = _callbacks.get("toggle_wake_on_click")
    val = fn() if fn else False
    return jsonify({"ok": True, "wake_on_click": val})


@app.route("/api/mouse/toggle_pause", methods=["POST"])
def api_toggle_pause():
    fn = _callbacks.get("toggle_pause")
    paused = fn() if fn else False
    return jsonify({"ok": True, "paused": paused})


@app.route("/api/command", methods=["POST"])
def api_run_command():
    data = request.get_json(silent=True) or {}
    text = str(data.get("text", "")).strip()
    if not text:
        return jsonify({"ok": False, "error": "Empty command"}), 400
    fn = _callbacks.get("run_command")
    if not fn:
        return jsonify({"ok": False, "error": "Command router not ready"}), 503
    res = fn(text)
    return jsonify({
        "ok": res.handled,
        "source": res.source,
        "summary": res.summary,
    })


def run_server(host: str = "localhost", port: int = 5000):
    """Start Flask (blocking). Call in a daemon thread."""
    log = logging.getLogger("werkzeug")
    log.setLevel(logging.ERROR)
    app.run(host=host, port=port, debug=False, use_reloader=False)
