"""
keyboard_controller.py — OS Keyboard, Hotkey, Window Focus & Safe App Launcher via PyAutoGUI
"""
import os
import subprocess
import threading
import time
import urllib.parse
import webbrowser
from typing import Iterable, List
import pyautogui
import pygetwindow as gw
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
    "plus": "add",
    "minus": "subtract",
}

for _n in range(1, 13):
    KEY_ALIASES[f"f{_n}"] = f"f{_n}"

VALID_KEYS = set(pyautogui.KEYBOARD_KEYS)

# Safe allowlisted Windows apps, folders, and web shortcuts
SAFE_APPS = {
    "notepad": ["notepad.exe"],
    "calculator": ["calc.exe"],
    "calc": ["calc.exe"],
    "paint": ["mspaint.exe"],
    "explorer": ["explorer.exe"],
    "file explorer": ["explorer.exe"],
    "files": ["explorer.exe"],
    "downloads": ["explorer.exe", os.path.join(os.path.expanduser("~"), "Downloads")],
    "documents": ["explorer.exe", os.path.join(os.path.expanduser("~"), "Documents")],
    "desktop": ["explorer.exe", os.path.join(os.path.expanduser("~"), "Desktop")],
    "cmd": ["cmd.exe"],
    "command prompt": ["cmd.exe"],
    "terminal": ["wt.exe"],
    "powershell": ["powershell.exe"],
    "task manager": ["taskmgr.exe"],
    "settings": ["cmd", "/c", "start", "ms-settings:"],
    "vs code": ["cmd", "/c", "start", "code"],
    "vscode": ["cmd", "/c", "start", "code"],
    "visual studio code": ["cmd", "/c", "start", "code"],
    "code": ["cmd", "/c", "start", "code"],
    "chrome": ["cmd", "/c", "start", "chrome"],
    "google chrome": ["cmd", "/c", "start", "chrome"],
    "edge": ["cmd", "/c", "start", "msedge"],
    "word": ["cmd", "/c", "start", "winword"],
    "excel": ["cmd", "/c", "start", "excel"],
    "powerpoint": ["cmd", "/c", "start", "powerpnt"],
    "spotify": ["cmd", "/c", "start", "spotify:"],
    "whatsapp": ["cmd", "/c", "start", "whatsapp:"],
    "browser": ["url:https://www.google.com"],
    "youtube": ["url:https://www.youtube.com"],
    "google": ["url:https://www.google.com"],
    "gmail": ["url:https://mail.google.com"],
    "github": ["url:https://github.com"],
    "chatgpt": ["url:https://chatgpt.com"],
    "gemini": ["url:https://gemini.google.com"],
    "claude": ["url:https://claude.ai"],
}


def normalize_key(name: str) -> str:
    """Normalize a spoken or LLM-provided key name into a valid PyAutoGUI key."""
    cleaned = name.strip().lower().replace("_", " ").replace("-", " ")
    mapped = KEY_ALIASES.get(cleaned, cleaned.replace(" ", ""))
    return mapped


class KeyboardController:
    """Thread-safe OS keyboard typing, hotkeys, window switcher, and safe app launcher."""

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
        count = max(1, min(int(presses), 30))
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
        """Safely launch an allowlisted desktop app, folder, or URL."""
        key = app_name.strip().lower()
        # Direct website domain detection (e.g. "open reddit.com")
        if "." in key and " " not in key and not key.endswith(".exe"):
            return self.open_url(key)

        cmd = SAFE_APPS.get(key)
        if cmd is None:
            for alias, target in SAFE_APPS.items():
                if alias in key or key in alias:
                    cmd = target
                    key = alias
                    break

        if cmd is None:
            # Fallback: try switching to an open window matching that name
            win_res = self.focus_window(app_name)
            if win_res.startswith("Switched"):
                return win_res
            return f"App not found in allowlist: {app_name}"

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

    def open_url(self, url: str) -> str:
        target = url.strip()
        if not target.startswith(("http://", "https://")):
            target = "https://" + target
        webbrowser.open(target)
        return f"Opened {target}"

    def search_web(self, query: str) -> str:
        q = query.strip()
        if not q:
            return "Empty search query"
        url = "https://www.google.com/search?q=" + urllib.parse.quote_plus(q)
        webbrowser.open(url)
        return f'Searching Google: "{q}"'

    def search_youtube(self, query: str) -> str:
        q = query.strip()
        if not q:
            return "Empty YouTube query"
        url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(q)
        webbrowser.open(url)
        return f'Searching YouTube: "{q}"'

    def focus_window(self, title_query: str) -> str:
        """Find and activate a running window whose title contains title_query."""
        q = title_query.strip().lower()
        if not q:
            return "Empty window query"
        aliases = {
            "vscode": "visual studio code",
            "vs code": "visual studio code",
            "browser": "chrome",
            "terminal": "powershell",
        }
        q = aliases.get(q, q)
        try:
            for win in gw.getAllWindows():
                if win.title and q in win.title.lower():
                    if win.isMinimized:
                        win.restore()
                    win.activate()
                    return f"Switched to: {win.title[:40]}"
        except Exception as exc:
            return f"Window switch error: {exc}"
        return f"No open window matching '{title_query}'"

    def adjust_brightness(self, delta: int) -> str:
        """Adjust laptop screen brightness by delta (-100..+100)."""
        ps = (
            "$b = (Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightness).CurrentBrightness; "
            f"$n = [Math]::Max(5, [Math]::Min(100, $b + ({int(delta)}))); "
            "(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods).WmiSetBrightness(1, $n)"
        )
        threading.Thread(
            target=lambda: subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            ),
            daemon=True,
        ).start()
        return "Brightness Up" if delta > 0 else "Brightness Down"
