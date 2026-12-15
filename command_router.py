"""
command_router.py — Hybrid Voice Command Engine:
  Stage 1: Fast NLP Rule & Repeat-Count Engine (< 1 ms) for mouse, keyboard, apps, & windows
  Stage 2: Local small LLM fallback (qwen3:1.7b via Ollama) for multi-step & AI-drafted tasks
"""
import json
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple
import requests

import config
from keyboard_controller import KeyboardController, normalize_key
from mouse_controller import MouseController


LLM_SYSTEM_PROMPT = """Convert voice command to JSON array of Windows actions. Output ONLY JSON.
Actions: click, double_click, right_click, mouse_down, mouse_up, move_rel(dx,dy), scroll(steps:int,+up/-down), type(text,press_enter:bool), key(key,presses), hotkey(keys:[...]), open_app(app), open_url(url), search_web(query), search_youtube(query), focus_window(title), brightness(delta), pause_mouse, resume_mouse, sleep_voice.
If user asks to draft/write an email, message, or code, generate the actual text in type(text).
Examples:
"select everything and copy it"->[{"action":"hotkey","keys":["ctrl","a"]},{"action":"hotkey","keys":["ctrl","c"]}]
"open new tab and search weather"->[{"action":"hotkey","keys":["ctrl","t"]},{"action":"type","text":"weather","press_enter":true}]
"scroll down and click"->[{"action":"scroll","steps":-500},{"action":"click"}]
"write a short thank you note"->[{"action":"type","text":"Thank you so much for your help!","press_enter":false}]"""


NUMBER_WORDS = {
    "once": 1, "one": 1,
    "twice": 2, "two": 2,
    "thrice": 3, "three": 3,
    "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}


@dataclass
class CommandResult:
    handled: bool
    source: str                 # "rule" | "llm" | "none"
    summary: str
    actions: List[Dict[str, Any]] = field(default_factory=list)
    should_sleep: bool = False


class CommandRouter:
    """Routes spoken text through instant rules first, then small local Ollama LLM."""

    def __init__(
        self,
        mouse: MouseController,
        keyboard: KeyboardController,
        on_pause_mouse: Optional[Callable[[bool], None]] = None,
    ):
        self.mouse = mouse
        self.keyboard = keyboard
        self.on_pause_mouse = on_pause_mouse

        self.llm_status: str = "checking" if config.LLM_ENABLED else "disabled"
        self._ollama_proc: Optional[subprocess.Popen] = None
        self._init_lock = threading.Lock()

        if config.LLM_ENABLED:
            threading.Thread(target=self._init_ollama_async, daemon=True).start()

    # ─── Ollama Lifecycle ─────────────────────────────────────────────────────

    def _is_ollama_up(self) -> bool:
        try:
            r = requests.get(f"{config.OLLAMA_HOST}/api/tags", timeout=1.5)
            return r.status_code == 200
        except Exception:
            return False

    def _init_ollama_async(self):
        with self._init_lock:
            if not self._is_ollama_up():
                if config.LLM_AUTO_START_OLLAMA and shutil.which("ollama"):
                    self.llm_status = "starting"
                    try:
                        self._ollama_proc = subprocess.Popen(
                            ["ollama", "serve"],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "DETACHED_PROCESS", 0),
                        )
                        for _ in range(20):
                            if self._is_ollama_up():
                                break
                            time.sleep(0.5)
                    except Exception:
                        self.llm_status = "offline"
                        return
                else:
                    self.llm_status = "offline"
                    return

            try:
                r = requests.get(f"{config.OLLAMA_HOST}/api/tags", timeout=3)
                models = [m.get("name", "") for m in r.json().get("models", [])]
                base = config.LLM_MODEL.split(":")[0]
                if any(config.LLM_MODEL == m or m.startswith(base + ":") for m in models):
                    self.llm_status = "ready"
                    try:
                        requests.post(
                            f"{config.OLLAMA_HOST}/api/chat",
                            json={
                                "model": config.LLM_MODEL,
                                "think": False,
                                "stream": False,
                                "keep_alive": getattr(config, "LLM_KEEP_ALIVE", "10m"),
                                "messages": [
                                    {"role": "system", "content": LLM_SYSTEM_PROMPT},
                                    {"role": "user", "content": "click"},
                                ],
                                "options": {"temperature": 0.0, "num_predict": 20},
                            },
                            timeout=45,
                        )
                    except Exception:
                        pass
                else:
                    self.llm_status = "model_missing"
            except Exception:
                self.llm_status = "offline"

    def shutdown(self):
        if self._ollama_proc and self._ollama_proc.poll() is None:
            try:
                self._ollama_proc.terminate()
            except Exception:
                pass

    # ─── Main Entry ───────────────────────────────────────────────────────────

    def handle(self, raw_text: str) -> CommandResult:
        """Parse and execute a spoken command string."""
        text = self._clean_text(raw_text)
        if not text:
            return CommandResult(handled=False, source="none", summary="Empty command")

        # Stage 1: Fast deterministic rule matching (single or chained)
        actions = self._parse_rules(text)
        if actions is None:
            actions = self._parse_chained_rules(text)
        if actions is not None:
            summary, should_sleep = self._execute_actions(actions)
            return CommandResult(
                handled=True,
                source="rule",
                summary=summary,
                actions=actions,
                should_sleep=should_sleep,
            )

        # Stage 2: Local Small LLM (qwen3:1.7b via Ollama)
        if config.LLM_ENABLED and self.llm_status == "ready":
            llm_actions = self._query_llm(text)
            if llm_actions:
                summary, should_sleep = self._execute_actions(llm_actions)
                return CommandResult(
                    handled=True,
                    source="llm",
                    summary=summary,
                    actions=llm_actions,
                    should_sleep=should_sleep,
                )

        return CommandResult(
            handled=False,
            source="none",
            summary=f'Unrecognized command: "{text}"',
        )

    # ─── Stage 1: Fast NLP Rule Engine ────────────────────────────────────────

    @staticmethod
    def _clean_text(text: str) -> str:
        t = re.sub(r"\s+", " ", text.strip())
        # Strip polite conversational starters while preserving payload
        t = re.sub(r"^(?:please|can you|could you|would you|kindly)\s+", "", t, flags=re.IGNORECASE)
        return t.strip()

    @staticmethod
    def _extract_repeat_suffix(low: str) -> Tuple[str, int]:
        """Extract trailing repeat count like 'scroll down 3 times' -> ('scroll down', 3)."""
        m = re.match(r"^(.+?)\s+(twice|thrice|once)$", low)
        if m:
            return m.group(1).strip(), NUMBER_WORDS[m.group(2)]
        m = re.match(r"^(.+?)\s+(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+times?$", low)
        if m:
            tok = m.group(2)
            cnt = int(tok) if tok.isdigit() else NUMBER_WORDS.get(tok, 1)
            return m.group(1).strip(), max(1, min(cnt, 10))
        return low, 1

    def _parse_rules(self, text: str) -> Optional[List[Dict[str, Any]]]:
        low_raw = text.lower().strip(" .,!?")
        low, repeat = self._extract_repeat_suffix(low_raw)

        # ── Voice sleep ───────────────────────────────────────────────────────
        if low in ("sleep", "go to sleep", "stop listening", "sleep now", "bye jarvis", "goodbye jarvis", "never mind", "nevermind"):
            return [{"action": "sleep_voice"}]

        # ── AI Drafting vs Literal Dictation ──────────────────────────────────
        # "write a short email..." / "draft ..." / "compose ..." -> let LLM generate text!
        if re.match(r"^(?:write\s+(?:a|an|me)\s+|draft\s+|compose\s+|generate\s+)", low):
            if config.LLM_ENABLED and self.llm_status == "ready":
                return None  # Hand off to Stage 2 LLM for creative generation

        # Literal typing ("type hello", "dictate ...", "enter text ...", "write hello world")
        m = re.match(
            r"^(?:type|write|dictate|enter\s+text|input)\s+(.+)$",
            text.strip(),
            flags=re.IGNORECASE,
        )
        if m:
            payload = m.group(1).strip()
            # Clean trailing Whisper period only if user dictated a single short phrase unless multi-sentence
            press_enter = False
            m_enter = re.match(r"^(.+?)[,\s]+(?:and\s+)?(?:press|hit)\s+enter[.!?]*$", payload, flags=re.IGNORECASE)
            if m_enter:
                payload = m_enter.group(1).strip()
                press_enter = True
            return [{"action": "type", "text": payload, "press_enter": press_enter}]

        # ── YouTube / Web Search / Find in Page ───────────────────────────────
        m = re.match(r"^(?:open\s+youtube\s+and\s+(?:search|play)|search\s+youtube\s+for|youtube\s+search|play\s+on\s+youtube)\s+(.+)$", low)
        if m:
            return [{"action": "search_youtube", "query": m.group(1).strip()}]
        m = re.match(r"^play\s+(.+?)\s+on\s+youtube$", low)
        if m:
            return [{"action": "search_youtube", "query": m.group(1).strip()}]

        m = re.match(r"^(?:search\s+google\s+for|search\s+for|google|search\s+web\s+for|search)\s+(.+)$", low)
        if m:
            return [{"action": "search_web", "query": m.group(1).strip()}]

        m = re.match(r"^(?:find|search\s+(?:this\s+)?page\s+for)\s+(.+)$", low)
        if m:
            return [
                {"action": "hotkey", "keys": ["ctrl", "f"]},
                {"action": "type", "text": m.group(1).strip(), "press_enter": True},
            ]

        # ── Switch / Focus Running Window ─────────────────────────────────────
        m = re.match(r"^(?:switch\s+to|focus|bring\s+up|go\s+to)\s+(.+)$", low)
        if m:
            target = m.group(1).strip()
            if target not in ("top", "bottom", "start", "end", "sleep"):
                return [{"action": "focus_window", "title": target}]

        # ── Open App / Site / New Tab ─────────────────────────────────────────
        m = re.match(r"^(?:open|launch|start)\s+(.+)$", low)
        if m:
            target = m.group(1).strip()
            if target in ("new tab", "a new tab", "tab"):
                return [{"action": "hotkey", "keys": ["ctrl", "t"]}]
            if target in ("new window", "a new window"):
                return [{"action": "hotkey", "keys": ["ctrl", "n"]}]
            if target in ("incognito", "incognito window", "private window"):
                return [{"action": "hotkey", "keys": ["ctrl", "shift", "n"]}]
            return [{"action": "open_app", "app": target}]

        # ── Mouse Commands (with repeat support) ──────────────────────────────
        if low in ("click", "left click", "single click", "click here", "tap", "click it", "press here"):
            if repeat == 2:
                return [{"action": "double_click"}]
            return [{"action": "click"} for _ in range(repeat)]
        if low in ("double click", "double tap"):
            return [{"action": "double_click"}]
        if low in ("right click", "context menu", "right tap"):
            return [{"action": "right_click"}]
        if low in ("middle click",):
            return [{"action": "middle_click"}]
        if low in ("drag", "start drag", "hold click", "mouse down"):
            return [{"action": "mouse_down"}]
        if low in ("drop", "release", "stop drag", "mouse up"):
            return [{"action": "mouse_up"}]
        if low in ("pause mouse", "freeze mouse", "stop mouse"):
            return [{"action": "pause_mouse"}]
        if low in ("resume mouse", "unfreeze mouse", "start mouse"):
            return [{"action": "resume_mouse"}]

        if low in ("scroll up", "up scroll", "scroll slightly up"):
            return [{"action": "scroll", "steps": 450 * repeat}]
        if low in ("scroll up a lot", "scroll way up", "big scroll up", "scroll faster up"):
            return [{"action": "scroll", "steps": 1100 * repeat}]
        if low in ("scroll down", "down scroll", "scroll slightly down"):
            return [{"action": "scroll", "steps": -450 * repeat}]
        if low in ("scroll down a lot", "scroll way down", "big scroll down", "scroll faster down"):
            return [{"action": "scroll", "steps": -1100 * repeat}]
        if low in ("scroll to top", "scroll top", "go to top", "top of page"):
            return [{"action": "hotkey", "keys": ["ctrl", "home"]}]
        if low in ("scroll to bottom", "scroll bottom", "go to bottom", "bottom of page"):
            return [{"action": "hotkey", "keys": ["ctrl", "end"]}]

        if low in ("move left", "cursor left"):
            return [{"action": "move_rel", "dx": -140 * repeat, "dy": 0}]
        if low in ("move right", "cursor right"):
            return [{"action": "move_rel", "dx": 140 * repeat, "dy": 0}]
        if low in ("move up", "cursor up"):
            return [{"action": "move_rel", "dx": 0, "dy": -140 * repeat}]
        if low in ("move down", "cursor down"):
            return [{"action": "move_rel", "dx": 0, "dy": 140 * repeat}]

        # ── Laptop Brightness ─────────────────────────────────────────────────
        if low in ("brightness up", "increase brightness", "brighter"):
            return [{"action": "brightness", "delta": 15 * repeat}]
        if low in ("brightness down", "decrease brightness", "dimmer", "lower brightness"):
            return [{"action": "brightness", "delta": -15 * repeat}]

        # ── Direct Hotkeys & Common Keyboard Shortcuts ────────────────────────
        SHORTCUTS: Dict[str, List[str]] = {
            "copy": ["ctrl", "c"],
            "copy that": ["ctrl", "c"],
            "copy this": ["ctrl", "c"],
            "paste": ["ctrl", "v"],
            "paste it": ["ctrl", "v"],
            "paste here": ["ctrl", "v"],
            "paste plain": ["ctrl", "shift", "v"],
            "paste without formatting": ["ctrl", "shift", "v"],
            "cut": ["ctrl", "x"],
            "undo": ["ctrl", "z"],
            "redo": ["ctrl", "y"],
            "select all": ["ctrl", "a"],
            "select everything": ["ctrl", "a"],
            "save": ["ctrl", "s"],
            "save file": ["ctrl", "s"],
            "save as": ["ctrl", "shift", "s"],
            "find": ["ctrl", "f"],
            "new tab": ["ctrl", "t"],
            "close tab": ["ctrl", "w"],
            "reopen tab": ["ctrl", "shift", "t"],
            "next tab": ["ctrl", "tab"],
            "previous tab": ["ctrl", "shift", "tab"],
            "address bar": ["ctrl", "l"],
            "history": ["ctrl", "h"],
            "downloads": ["ctrl", "j"],
            "bookmarks": ["ctrl", "shift", "o"],
            "developer tools": ["ctrl", "shift", "i"],
            "dev tools": ["ctrl", "shift", "i"],
            "refresh": ["ctrl", "r"],
            "reload": ["ctrl", "r"],
            "reload page": ["ctrl", "r"],
            "zoom in": ["ctrl", "+"],
            "zoom out": ["ctrl", "-"],
            "reset zoom": ["ctrl", "0"],
            "switch window": ["alt", "tab"],
            "next window": ["alt", "tab"],
            "close window": ["alt", "f4"],
            "close app": ["alt", "f4"],
            "close this": ["alt", "f4"],
            "minimize": ["win", "down"],
            "minimize window": ["win", "down"],
            "minimize this": ["win", "down"],
            "maximize": ["win", "up"],
            "maximize window": ["win", "up"],
            "maximize this": ["win", "up"],
            "snap left": ["win", "left"],
            "snap right": ["win", "right"],
            "show desktop": ["win", "d"],
            "task manager": ["ctrl", "shift", "esc"],
            "back": ["alt", "left"],
            "go back": ["alt", "left"],
            "forward": ["alt", "right"],
            "go forward": ["alt", "right"],
            "screenshot": ["win", "shift", "s"],
            "take screenshot": ["win", "shift", "s"],
            "new window": ["ctrl", "n"],
            "incognito": ["ctrl", "shift", "n"],
            "delete word": ["ctrl", "backspace"],
            "delete last word": ["ctrl", "backspace"],
            "select word": ["ctrl", "shift", "left"],
            "emoji": ["win", "."],
            "clipboard history": ["win", "v"],
            "new desktop": ["ctrl", "win", "d"],
            "next desktop": ["ctrl", "win", "right"],
            "previous desktop": ["ctrl", "win", "left"],
        }
        if low in SHORTCUTS:
            return [{"action": "hotkey", "keys": SHORTCUTS[low]} for _ in range(repeat)]

        if low in ("clear line", "delete line"):
            return [
                {"action": "hotkey", "keys": ["ctrl", "a"]},
                {"action": "key", "key": "backspace", "presses": 1},
            ]
        if low in ("select line",):
            return [
                {"action": "key", "key": "home", "presses": 1},
                {"action": "hotkey", "keys": ["shift", "end"]},
            ]

        # ── Single Key Presses ────────────────────────────────────────────────
        SINGLE_KEYS = {
            "enter": "enter",
            "press enter": "enter",
            "hit enter": "enter",
            "submit": "enter",
            "return": "enter",
            "escape": "esc",
            "press escape": "esc",
            "cancel": "esc",
            "tab": "tab",
            "press tab": "tab",
            "space": "space",
            "spacebar": "space",
            "press space": "space",
            "backspace": "backspace",
            "press backspace": "backspace",
            "delete": "delete",
            "press delete": "delete",
            "home": "home",
            "end": "end",
            "page up": "pageup",
            "page down": "pagedown",
            "up arrow": "up",
            "down arrow": "down",
            "left arrow": "left",
            "right arrow": "right",
            "volume up": "volumeup",
            "increase volume": "volumeup",
            "louder": "volumeup",
            "volume down": "volumedown",
            "decrease volume": "volumedown",
            "quieter": "volumedown",
            "mute": "volumemute",
            "unmute": "volumemute",
            "play pause": "playpause",
            "play music": "playpause",
            "pause music": "playpause",
            "next track": "nexttrack",
            "next song": "nexttrack",
            "previous track": "prevtrack",
            "previous song": "prevtrack",
        }
        if low in SINGLE_KEYS:
            return [{"action": "key", "key": SINGLE_KEYS[low], "presses": repeat}]

        # "press <combo or key>" e.g. "press control c", "press alt f4", "press f5"
        m = re.match(r"^(?:press|hit|tap)\s+(.+)$", low)
        if m:
            expr = m.group(1).strip()
            parts = [p for p in re.split(r"[\s+]+", expr) if p]
            if len(parts) == 1:
                return [{"action": "key", "key": parts[0], "presses": repeat}]
            if normalize_key(expr) in (
                "pageup", "pagedown", "volumeup", "volumedown", "volumemute",
                "capslock", "printscreen", "up", "down", "left", "right"
            ):
                return [{"action": "key", "key": expr, "presses": repeat}]
            return [{"action": "hotkey", "keys": parts} for _ in range(repeat)]

        return None

    def _parse_chained_rules(self, text: str) -> Optional[List[Dict[str, Any]]]:
        """Split simple multi-step commands like 'copy and switch window and paste'."""
        if re.match(r"^(?:type|write|dictate|enter\s+text|input|search|google|find)\b", text, flags=re.I):
            return None
        parts = [p.strip(" .,") for p in re.split(r"(?:\s*,\s*(?:and\s+)?|\s+(?:and\s+then|then|and)\s+)", text, flags=re.I) if p.strip(" .,")]
        if len(parts) < 2:
            return None
        combined: List[Dict[str, Any]] = []
        for part in parts:
            parsed = self._parse_rules(part)
            if not parsed:
                return None
            combined.extend(parsed)
        return combined

    # ─── Stage 2: Local Small LLM (Ollama) ────────────────────────────────────

    def _query_llm(self, text: str) -> List[Dict[str, Any]]:
        try:
            resp = requests.post(
                f"{config.OLLAMA_HOST}/api/chat",
                json={
                    "model": config.LLM_MODEL,
                    "think": False,
                    "stream": False,
                    "keep_alive": getattr(config, "LLM_KEEP_ALIVE", "10m"),
                    "messages": [
                        {"role": "system", "content": LLM_SYSTEM_PROMPT},
                        {"role": "user", "content": text},
                    ],
                    "options": {
                        "temperature": 0.0,
                        "num_predict": 140,
                    },
                },
                timeout=config.LLM_TIMEOUT_SEC,
            )
            if resp.status_code != 200:
                return []
            content = resp.json().get("message", {}).get("content", "").strip()
            return self._extract_json_actions(content)
        except Exception:
            return []

    @staticmethod
    def _extract_json_actions(raw: str) -> List[Dict[str, Any]]:
        """Extract a JSON list of action dicts from raw LLM output."""
        if not raw:
            return []
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE)
        start = cleaned.find("[")
        end = cleaned.rfind("]")
        if start == -1 or end == -1 or end <= start:
            return []
        try:
            parsed = json.loads(cleaned[start : end + 1])
            if isinstance(parsed, list):
                return [item for item in parsed if isinstance(item, dict) and "action" in item]
        except Exception:
            return []
        return []

    # ─── Action Executor ──────────────────────────────────────────────────────

    def _execute_actions(self, actions: List[Dict[str, Any]]) -> tuple:
        summaries: List[str] = []
        should_sleep = False

        for step in actions[:12]:
            act = str(step.get("action", "")).lower().strip()

            if act == "click":
                self.mouse.left_click()
                summaries.append("Left Click")
            elif act == "double_click":
                self.mouse.double_click()
                summaries.append("Double Click")
            elif act == "right_click":
                self.mouse.right_click()
                summaries.append("Right Click")
            elif act == "middle_click":
                self.mouse.middle_click()
                summaries.append("Middle Click")
            elif act == "mouse_down":
                self.mouse.start_drag()
                summaries.append("Drag Start")
            elif act == "mouse_up":
                self.mouse.end_drag()
                summaries.append("Drag Drop")
            elif act == "move_rel":
                dx = int(step.get("dx", 0))
                dy = int(step.get("dy", 0))
                self.mouse.move_relative(dx, dy)
                summaries.append(f"Move ({dx},{dy})")
            elif act == "scroll":
                steps = int(step.get("steps", 0))
                self.mouse.scroll(steps)
                summaries.append("Scroll Up" if steps > 0 else "Scroll Down")
            elif act == "type":
                txt = str(step.get("text", ""))
                enter = bool(step.get("press_enter", False))
                summaries.append(self.keyboard.type_text(txt, press_enter=enter))
            elif act == "key":
                key = str(step.get("key", ""))
                presses = int(step.get("presses", 1))
                summaries.append(self.keyboard.press_key(key, presses=presses))
            elif act == "hotkey":
                keys = step.get("keys", [])
                if isinstance(keys, list):
                    summaries.append(self.keyboard.hotkey(keys))
            elif act == "open_app":
                app = str(step.get("app", ""))
                summaries.append(self.keyboard.open_app(app))
            elif act == "open_url":
                url = str(step.get("url", ""))
                summaries.append(self.keyboard.open_url(url))
            elif act == "search_web":
                query = str(step.get("query", ""))
                summaries.append(self.keyboard.search_web(query))
            elif act == "search_youtube":
                query = str(step.get("query", ""))
                summaries.append(self.keyboard.search_youtube(query))
            elif act == "focus_window":
                title = str(step.get("title", ""))
                summaries.append(self.keyboard.focus_window(title))
            elif act == "brightness":
                delta = int(step.get("delta", 10))
                summaries.append(self.keyboard.adjust_brightness(delta))
            elif act == "pause_mouse":
                if self.on_pause_mouse:
                    self.on_pause_mouse(True)
                summaries.append("Mouse Paused")
            elif act == "resume_mouse":
                if self.on_pause_mouse:
                    self.on_pause_mouse(False)
                summaries.append("Mouse Resumed")
            elif act == "sleep_voice":
                should_sleep = True
                summaries.append("Jarvis Sleeping")

            if len(actions) > 1:
                time.sleep(0.06)

        return (" → ".join(summaries) if summaries else "Done"), should_sleep
