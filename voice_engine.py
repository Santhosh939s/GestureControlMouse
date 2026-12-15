"""
voice_engine.py — Always-on Offline Wake-Word ("Hey Jarvis") & Voice Command Listener
Uses Vosk (40MB offline speech model) + SoundDevice + CommandRouter.
"""
import json
import os
import queue
import re
import threading
import time
import urllib.request
import zipfile
from collections import deque
from typing import Callable, Deque, Dict, List, Optional

import sounddevice as sd
import vosk

import config
from command_router import CommandResult, CommandRouter

try:
    import winsound
except ImportError:
    winsound = None


def ensure_vosk_model() -> Optional[str]:
    """Ensure the offline Vosk English model exists locally; download if missing."""
    model_dir = config.VOSK_MODEL_DIR
    if os.path.isdir(model_dir) and os.path.exists(os.path.join(model_dir, "conf", "model.conf")):
        return model_dir

    parent = os.path.dirname(model_dir)
    os.makedirs(parent, exist_ok=True)
    zip_path = os.path.join(parent, "vosk-model-small-en-us-0.15.zip")

    try:
        print("  [Voice] Downloading offline Vosk speech model (~40 MB)...", flush=True)
        urllib.request.urlretrieve(config.VOSK_MODEL_URL, zip_path)
        print("  [Voice] Extracting speech model...", flush=True)
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(parent)
        if os.path.exists(zip_path):
            os.remove(zip_path)
        if os.path.isdir(model_dir):
            return model_dir
    except Exception as exc:
        print(f"  [Voice] Failed to download Vosk model: {exc}", flush=True)
    return None


def _play_chime(kind: str):
    """Play a subtle non-blocking audio chime on Windows."""
    if not config.AUDIO_CHIMES_ENABLED or winsound is None:
        return

    def _beep():
        try:
            if kind == "wake":
                winsound.Beep(740, 80)
                winsound.Beep(1040, 110)
            elif kind == "ok":
                winsound.Beep(920, 70)
            elif kind == "sleep":
                winsound.Beep(660, 75)
                winsound.Beep(440, 110)
            elif kind == "err":
                winsound.Beep(320, 120)
        except Exception:
            pass

    threading.Thread(target=_beep, daemon=True).start()


class VoiceEngine:
    """
    Runs offline speech recognition in a background thread.
    Listens passively for wake words ("Hey Jarvis"), wakes up, and dispatches
    commands to CommandRouter.
    """

    def __init__(self, router: CommandRouter):
        self.router = router

        self.state: str = "INITIALIZING"    # INITIALIZING | SLEEPING | AWAKE | PROCESSING | MUTED | DISABLED
        self.muted: bool = False
        self.wake_on_click: bool = config.WAKE_ON_CLICK
        self.last_transcript: str = ""
        self.last_partial: str = ""
        self.last_command: str = "Say 'Hey Jarvis' to wake"
        self.last_source: str = ""
        self.history: Deque[Dict[str, str]] = deque(maxlen=8)

        self._awake_until: float = 0.0
        self._wake_announced_partial: bool = False
        self._audio_q: queue.Queue = queue.Queue(maxsize=60)
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._tts_engine = None

        if config.TTS_ENABLED:
            self._init_tts()

    def _init_tts(self):
        try:
            import pyttsx3
            self._tts_engine = pyttsx3.init()
            self._tts_engine.setProperty("rate", 185)
        except Exception:
            self._tts_engine = None

    def _speak(self, text: str):
        if not config.TTS_ENABLED or self._tts_engine is None:
            return
        try:
            self._tts_engine.say(text)
            self._tts_engine.runAndWait()
        except Exception:
            pass

    # ─── Lifecycle ────────────────────────────────────────────────────────────

    def start(self):
        if not config.VOICE_ENABLED:
            self.state = "DISABLED"
            self.last_command = "Voice disabled in config"
            return

        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    # ─── Controls ─────────────────────────────────────────────────────────────

    def wake(self, reason: str = "Voice"):
        with self._lock:
            was_awake = self.state == "AWAKE"
            self._awake_until = time.time() + config.VOICE_ACTIVE_TIMEOUT_SEC
            if not self.muted and self.state not in ("DISABLED", "INITIALIZING"):
                self.state = "AWAKE"
                self.last_command = f"Listening ({reason})..."
        if not was_awake:
            _play_chime("wake")
            print(f"  [Jarvis] AWAKE ({reason}) — listening for commands...", flush=True)

    def sleep(self):
        with self._lock:
            if self.state == "AWAKE":
                self.state = "SLEEPING"
                self._awake_until = 0.0
                self.last_command = "Sleeping — say 'Hey Jarvis'"
        _play_chime("sleep")
        print("  [Jarvis] Sleeping.", flush=True)

    def toggle_mute(self) -> bool:
        with self._lock:
            self.muted = not self.muted
            if self.muted:
                self.state = "MUTED"
                self.last_command = "Microphone muted"
            else:
                self.state = "SLEEPING"
                self._awake_until = 0.0
                self.last_command = "Mic active — say 'Hey Jarvis'"
        return self.muted

    def set_wake_on_click(self, enabled: bool) -> bool:
        with self._lock:
            self.wake_on_click = bool(enabled)
        return self.wake_on_click

    def notify_click(self):
        """Called when the user clicks with hand gesture."""
        if self.muted or self.state in ("DISABLED", "INITIALIZING"):
            return
        if self.wake_on_click and self.state == "SLEEPING":
            self.wake(reason="Hand Click")
        elif config.CLICK_EXTENDS_WAKE and self.state == "AWAKE":
            with self._lock:
                self._awake_until = time.time() + config.VOICE_ACTIVE_TIMEOUT_SEC

    def execute_text_command(self, text: str) -> CommandResult:
        """Run a text/voice command through CommandRouter and update dashboard state."""
        cleaned = text.strip()
        if not cleaned:
            return CommandResult(False, "none", "Empty command")

        prev_state = self.state
        with self._lock:
            self.state = "PROCESSING"
            self.last_transcript = cleaned

        res = self.router.handle(cleaned)

        with self._lock:
            self.last_command = res.summary
            self.last_source = res.source
            self.history.appendleft({
                "heard": cleaned,
                "result": res.summary,
                "source": res.source,
                "time": time.strftime("%H:%M:%S"),
            })
            if res.should_sleep:
                self.state = "SLEEPING"
                self._awake_until = 0.0
            elif not self.muted and prev_state not in ("DISABLED", "INITIALIZING"):
                self.state = "AWAKE"
                self._awake_until = time.time() + config.VOICE_ACTIVE_TIMEOUT_SEC

        if res.should_sleep:
            _play_chime("sleep")
        elif res.handled:
            _play_chime("ok")
        else:
            _play_chime("err")

        return res

    def get_snapshot(self) -> Dict:
        with self._lock:
            remaining = max(0.0, self._awake_until - time.time()) if self.state == "AWAKE" else 0.0
            return {
                "voice_state": self.state,
                "muted": self.muted,
                "wake_on_click": self.wake_on_click,
                "wake_word": "Hey Jarvis",
                "awake_seconds_left": round(remaining, 1),
                "last_transcript": self.last_transcript,
                "last_partial": self.last_partial,
                "last_command": self.last_command,
                "last_source": self.last_source,
                "llm_status": self.router.llm_status,
                "llm_model": config.LLM_MODEL if config.LLM_ENABLED else "",
                "history": list(self.history),
            }

    # ─── Audio & Vosk Loop ────────────────────────────────────────────────────

    def _audio_callback(self, indata, frames, time_info, status):
        if self._stop_event.is_set() or self.muted:
            return
        try:
            self._audio_q.put_nowait(bytes(indata))
        except queue.Full:
            pass

    def _run_loop(self):
        vosk.SetLogLevel(-1)
        model_path = ensure_vosk_model()
        if not model_path:
            self.state = "DISABLED"
            self.last_command = "Speech model unavailable"
            return

        try:
            model = vosk.Model(model_path)
            recognizer = vosk.KaldiRecognizer(model, config.VOICE_SAMPLE_RATE)
        except Exception as exc:
            self.state = "DISABLED"
            self.last_command = f"Vosk init error: {exc}"
            return

        self.state = "SLEEPING" if not self.muted else "MUTED"
        self.last_command = "Say 'Hey Jarvis' to wake"
        print("  [Voice] Offline speech model loaded. Say 'Hey Jarvis' anytime!", flush=True)

        try:
            with sd.RawInputStream(
                samplerate=config.VOICE_SAMPLE_RATE,
                blocksize=4000,
                device=config.VOICE_DEVICE_INDEX,
                dtype="int16",
                channels=1,
                callback=self._audio_callback,
            ):
                while not self._stop_event.is_set():
                    # Check awake timeout
                    if self.state == "AWAKE" and time.time() > self._awake_until:
                        self.sleep()

                    try:
                        chunk = self._audio_q.get(timeout=0.15)
                    except queue.Empty:
                        continue

                    if self.muted:
                        continue

                    if recognizer.AcceptWaveform(chunk):
                        res = json.loads(recognizer.Result())
                        text = res.get("text", "").strip()
                        self._wake_announced_partial = False
                        with self._lock:
                            self.last_partial = ""
                        if text:
                            self._process_utterance(text)
                    else:
                        partial = json.loads(recognizer.PartialResult()).get("partial", "").strip()
                        with self._lock:
                            self.last_partial = partial
                        if partial and self.state == "SLEEPING" and not self._wake_announced_partial:
                            if self._contains_wake_word(partial):
                                self._wake_announced_partial = True
                                self.wake(reason="Hey Jarvis")
        except Exception as exc:
            print(f"  [Voice] Microphone stream error: {exc}", flush=True)
            self.state = "DISABLED"
            self.last_command = f"Mic error: {exc}"

    # ─── Wake Word & Utterance Matching ───────────────────────────────────────

    @staticmethod
    def _contains_wake_word(text: str) -> bool:
        low = text.lower().strip()
        for w in config.WAKE_WORDS:
            if re.search(rf"\b{re.escape(w)}\b", low):
                return True
        return False

    @staticmethod
    def _strip_wake_word(text: str) -> tuple:
        """
        Returns (found_wake_word: bool, remainder: str).
        Handles phrases like "hey jarvis scroll down" -> (True, "scroll down").
        """
        low = text.lower().strip()
        # Sort longest wake words first so "hey jarvis" matches before "jarvis"
        for w in sorted(config.WAKE_WORDS, key=len, reverse=True):
            m = re.search(rf"\b{re.escape(w)}\b[\s,.:;!?-]*(.*)$", low)
            if m:
                remainder = m.group(1).strip()
                return True, remainder
        return False, text.strip()

    def _process_utterance(self, text: str):
        found_wake, remainder = self._strip_wake_word(text)

        if found_wake:
            if self.state != "AWAKE":
                self.wake(reason="Hey Jarvis")
            else:
                with self._lock:
                    self._awake_until = time.time() + config.VOICE_ACTIVE_TIMEOUT_SEC
            if not remainder:
                # User only said "Hey Jarvis" — stay awake for next command / click
                return
            print(f"  [Jarvis] Heard: '{remainder}'", flush=True)
            res = self.execute_text_command(remainder)
            print(f"  [Jarvis] [{res.source}] -> {res.summary}", flush=True)
            return

        if self.state == "AWAKE":
            print(f"  [Jarvis] Heard: '{text}'", flush=True)
            res = self.execute_text_command(text)
            print(f"  [Jarvis] [{res.source}] -> {res.summary}", flush=True)
