"""
keyboard_controller.py — OS Keyboard, Hotkey, and Safe App Launcher via PyAutoGUI
"""
import os
import subprocess
import threading
import time
import urllib.parse
import webbrowser
from typing import Iterable, List
import pyautogui
import pyperclip
import config


# Friendly spoken key aliases -> PyAutoGUI key names
KEY_ALIASES = {
    "return": "enter",
    "newline": "enter",
    "enter": "enter",
    "esc": "esc",
    "escape": "esc",
    "tab": "tab",
    "space": "space",
    "spacebar": "space",
    "backspace": "backspace",
    "back space": "backspace",
    "del": "delete",
    "delete": "delete",
    "up": "up",
    "arrow up": "up",
    "up arrow": "up",
    "down": "down",
    "arrow down": "down",
    "down arrow": "down",
    "left": "left",
    "arrow left": "left",
    "left arrow": "left",
    "right": "right",
    "arrow right": "right",
    "right arrow": "right",
    "home": "home",
    "end": "end",
    "page up": "pageup",
    "pageup": "pageup",
    "page down": "pagedown",
    "pagedown": "pagedown",
    "control": "ctrl",
    "ctrl": "ctrl",
    "alt": "alt",
    "option": "alt",
    "shift": "shift",
    "win": "win",
    "windows": "win",
    "super": "win",
    "command": "win",
    "caps": "capslock",
    "capslock": "capslock",
    "caps lock": "capslock",
    "print screen": "printscreen",
    "printscreen": "printscreen",
    "screenshot": "printscreen",
    "volume up": "volumeup",
    "volumeup": "volumeup",
    "louder": "volumeup",
    "volume down": "volumedown",
    "volumedown": "volumedown",
    "quieter": "volumedown",
    "mute": "volumemute",
    "volumemute": "volumemute",
    "volume mute": "volumemute",
    "play": "playpause",
    "pause media": "playpause",
    "playpause": "playpause",
    "next track": "nexttrack",
    "previous track": "prevtrack",
    "insert": "insert",
}

# Add F1..F12
for _n in range(1, 13):
    KEY_ALIASES[f"f{_n}"] = f"f{_n}"

VALID_KEYS = set(pyautogui.KEYBOARD_KEYS)

# Safe allowlisted Windows apps / URIs
SAFE_APPS = {
    "notepad": ["notepad.exe"],
    "calculator": ["calc.exe"],
    "calc": ["calc.exe"],
    "paint": ["mspaint.exe"],
    "explorer": ["explorer.exe"],
    "file explorer": ["explorer.exe"],
    "files": ["explorer.exe"],
    "cmd": ["cmd.exe"],
    "command prompt": ["cmd.exe"],
    "terminal": ["wt.exe"],
    "powershell": ["powershell.exe"],
    "task manager": ["taskmgr.exe"],
    "settings": ["cmd", "/c", "start", "ms-settings:"],
    "chrome": ["cmd", "/c", "start", "chrome"],
    "google chrome": ["cmd", "/c", "start", "chrome"],
    "edge": ["cmd", "/c", "start", "msedge"],
    "browser": ["url:https://www.google.com"],
    "youtube": ["url:https://www.youtube.com"],
    "google": ["url:https://www.google.com"],
    "gmail": ["url:https://mail.google.com"],
    "github": ["url:https://github.com"],
}


def normalize_key(name: str) -> str:
    """Normalize a spoken or LLM-provided key name into a valid PyAutoGUI key."""
    cleaned = name.strip().lower().replace("_", " ").replace("-", " ")
    mapped = KEY_ALIASES.get(cleaned, cleaned.replace(" ", ""))
    return mapped


class KeyboardController:
    """Thread-safe OS keyboard typing, hotkeys, and safe app/browser launcher."""

    def __init__(self):
        self._lock = threading.Lock()

    def type_text(self, text: str, press_enter: bool = False) -> str:
        """Type text at the currently focused cursor/input field."""
        if not text:
            return "Nothing to type"
        with self._lock:
            if config.USE_CLIPBOARD_FOR_TEXT and len(text) > 1:
                try:
                    prev_clip = pyperclip.paste()
                except Exception:
                    prev_clip = None
                try:
                    pyperclip.copy(text)
                    time.sleep(0.03)
                    pyautogui.hotkey("ctrl", "v")
                    time.sleep(0.03)
                finally:
                    if prev_clip is not None:
                        try:
                            pyperclip.copy(prev_clip)
                        except Exception:
                            pass
            else:
                pyautogui.write(text, interval=config.TYPING_INTERVAL)

            if press_enter:
                pyautogui.press("enter")
        return f'Typed: "{text}"'

    def press_key(self, key: str, presses: int = 1) -> str:
        """Press a single key (e.g. 'enter', 'tab', 'backspace', 'esc')."""
        norm = normalize_key(key)
        if norm not in VALID_KEYS:
            return f"Unknown key: {key}"
        count = max(1, min(int(presses), 20))
        with self._lock:
            pyautogui.press(norm, presses=count)
        return f"Key: {norm}" + (f" x{count}" if count > 1 else "")

    def hotkey(self, keys: Iterable[str]) -> str:
        """Press a simultaneous key combination (e.g. ['ctrl', 'c'])."""
        normalized: List[str] = [normalize_key(k) for k in keys if k and str(k).strip()]
        if not normalized:
            return "Empty hotkey"
        invalid = [k for k in normalized if k not in VALID_KEYS]
        if invalid:
            return f"Unsupported keys: {', '.join(invalid)}"
        with self._lock:
            pyautogui.hotkey(*normalized)
        return f"Hotkey: {'+'.join(normalized)}"

    def open_app(self, app_name: str) -> str:
        """Safely launch an allowlisted desktop app or web shortcut."""
        key = app_name.strip().lower()
        cmd = SAFE_APPS.get(key)
        if cmd is None:
            # Partial match fallback
            for alias, target in SAFE_APPS.items():
                if alias in key or key in alias:
                    cmd = target
                    key = alias
                    break

        if cmd is None:
            return f"App not in safe allowlist: {app_name}"

        if len(cmd) == 1 and cmd[0].startswith("url:"):
            webbrowser.open(cmd[0][4:])
            return f"Opened {key} in browser"

        try:
            subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "DETACHED_PROCESS", 0),
            )
            return f"Launched {key}"
        except Exception as exc:
            return f"Could not open {key}: {exc}"

    def search_web(self, query: str) -> str:
        """Open Google search for a query in the default browser."""
        q = query.strip()
        if not q:
            return "Empty search query"
        url = "https://www.google.com/search?q=" + urllib.parse.quote_plus(q)
        webbrowser.open(url)
        return f'Searching Google: "{q}"'
