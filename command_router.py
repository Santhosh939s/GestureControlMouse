"""
command_router.py — Hybrid Voice Command Engine:
  Stage 1: Instant deterministic rule/regex parser (< 1 ms) for mouse, keyboard & shortcuts
  Stage 2: Local small LLM fallback (qwen3:1.7b via Ollama) for natural-language & multi-step tasks
"""
import json
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional
import requests

import config
from keyboard_controller import KeyboardController, normalize_key
from mouse_controller import MouseController


LLM_SYSTEM_PROMPT = """Convert voice command to JSON array of Windows actions. Output ONLY JSON.
Actions: click, double_click, right_click, mouse_down, mouse_up, scroll(steps:int,+up/-down), type(text,press_enter:bool), key(key,presses), hotkey(keys:[...]), open_app(app), search_web(query), pause_mouse, resume_mouse, sleep_voice.
Examples:
"select everything and copy it"->[{"action":"hotkey","keys":["ctrl","a"]},{"action":"hotkey","keys":["ctrl","c"]}]
"open new tab and search weather"->[{"action":"hotkey","keys":["ctrl","t"]},{"action":"type","text":"weather","press_enter":true}]
"scroll down and click"->[{"action":"scroll","steps":-500},{"action":"click"}]
"write hi team"->[{"action":"type","text":"hi team","press_enter":false}]"""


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

            # Verify requested model exists locally
            try:
                r = requests.get(f"{config.OLLAMA_HOST}/api/tags", timeout=3)
                models = [m.get("name", "") for m in r.json().get("models", [])]
                base = config.LLM_MODEL.split(":")[0]
                if any(config.LLM_MODEL == m or m.startswith(base + ":") for m in models):
                    self.llm_status = "ready"
                    # Pre-warm model & KV cache in background so first voice query is fast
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
                            timeout=40,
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

    # ─── Stage 1: Deterministic Rule Engine ───────────────────────────────────

    @staticmethod
    def _clean_text(text: str) -> str:
        t = text.strip()
        # Collapse extra whitespace
        t = re.sub(r"\s+", " ", t)
        return t

    def _parse_rules(self, text: str) -> Optional[List[Dict[str, Any]]]:
        low = text.lower().strip(" .,!?")

        # ── Voice sleep ───────────────────────────────────────────────────────
        if low in ("sleep", "go to sleep", "stop listening", "sleep now", "bye jarvis", "goodbye jarvis"):
            return [{"action": "sleep_voice"}]

        # ── Direct Dictation / Typing (preserve original casing after prefix) ─
        m = re.match(
            r"^(?:please\s+)?(?:type|write|dictate|enter\s+text|input)\s+(.+)$",
            text,
            flags=re.IGNORECASE,
        )
        if m:
            payload = m.group(1).strip()
            press_enter = False
            m_enter = re.match(r"^(.+?)\s+(?:and\s+)?(?:press|hit)\s+enter$", payload, flags=re.IGNORECASE)
            if m_enter:
                payload = m_enter.group(1).strip()
                press_enter = True
            return [{"action": "type", "text": payload, "press_enter": press_enter}]

        # ── Web Search / Find in Page ─────────────────────────────────────────
        m = re.match(r"^(?:please\s+)?(?:search\s+for|google|search\s+web\s+for|search)\s+(.+)$", low)
        if m:
            return [{"action": "search_web", "query": m.group(1).strip()}]

        m = re.match(r"^(?:find|search\s+page\s+for)\s+(.+)$", low)
        if m:
            return [
                {"action": "hotkey", "keys": ["ctrl", "f"]},
                {"action": "type", "text": m.group(1).strip(), "press_enter": True},
            ]

        # ── Open App / Site ───────────────────────────────────────────────────
        m = re.match(r"^(?:please\s+)?(?:open|launch|start)\s+(.+)$", low)
        if m:
            target = m.group(1).strip()
            if target in ("new tab", "a new tab", "tab"):
                return [{"action": "hotkey", "keys": ["ctrl", "t"]}]
            return [{"action": "open_app", "app": target}]

        # ── Mouse Commands ────────────────────────────────────────────────────
        if low in ("click", "left click", "single click", "click here", "tap"):
            return [{"action": "click"}]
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

        if low in ("scroll up", "up scroll"):
            return [{"action": "scroll", "steps": 450}]
        if low in ("scroll up a lot", "scroll way up", "big scroll up"):
            return [{"action": "scroll", "steps": 1100}]
        if low in ("scroll down", "down scroll"):
            return [{"action": "scroll", "steps": -450}]
        if low in ("scroll down a lot", "scroll way down", "big scroll down"):
            return [{"action": "scroll", "steps": -1100}]
        if low in ("scroll to top", "scroll top", "go to top"):
            return [{"action": "hotkey", "keys": ["ctrl", "home"]}]
        if low in ("scroll to bottom", "scroll bottom", "go to bottom"):
            return [{"action": "hotkey", "keys": ["ctrl", "end"]}]

        if low in ("move left", "cursor left"):
            return [{"action": "move_rel", "dx": -140, "dy": 0}]
        if low in ("move right", "cursor right"):
            return [{"action": "move_rel", "dx": 140, "dy": 0}]
        if low in ("move up", "cursor up"):
            return [{"action": "move_rel", "dx": 0, "dy": -140}]
        if low in ("move down", "cursor down"):
            return [{"action": "move_rel", "dx": 0, "dy": 140}]

        # ── Direct Hotkeys & Common Keyboard Shortcuts ────────────────────────
        SHORTCUTS: Dict[str, List[str]] = {
            "copy": ["ctrl", "c"],
            "copy that": ["ctrl", "c"],
            "paste": ["ctrl", "v"],
            "paste it": ["ctrl", "v"],
            "paste here": ["ctrl", "v"],
            "cut": ["ctrl", "x"],
            "undo": ["ctrl", "z"],
            "redo": ["ctrl", "y"],
            "select all": ["ctrl", "a"],
            "save": ["ctrl", "s"],
            "save file": ["ctrl", "s"],
            "find": ["ctrl", "f"],
            "new tab": ["ctrl", "t"],
            "close tab": ["ctrl", "w"],
            "reopen tab": ["ctrl", "shift", "t"],
            "next tab": ["ctrl", "tab"],
            "previous tab": ["ctrl", "shift", "tab"],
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
            "minimize": ["win", "down"],
            "minimize window": ["win", "down"],
            "maximize": ["win", "up"],
            "maximize window": ["win", "up"],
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
        }
        if low in SHORTCUTS:
            return [{"action": "hotkey", "keys": SHORTCUTS[low]}]

        if low in ("clear line", "delete line"):
            return [
                {"action": "hotkey", "keys": ["ctrl", "a"]},
                {"action": "key", "key": "backspace", "presses": 1},
            ]

        # ── Single Key Presses ────────────────────────────────────────────────
        SINGLE_KEYS = {
            "enter": "enter",
            "press enter": "enter",
            "hit enter": "enter",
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
            "page up": "pageup",
            "page down": "pagedown",
            "volume up": "volumeup",
            "louder": "volumeup",
            "volume down": "volumedown",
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
            return [{"action": "key", "key": SINGLE_KEYS[low], "presses": 1}]

        # "press <combo or key>" e.g. "press control c", "press alt f4", "press f5"
        m = re.match(r"^(?:press|hit|tap)\s+(.+)$", low)
        if m:
            expr = m.group(1).strip()
            parts = [p for p in re.split(r"[\s+]+", expr) if p]
            if len(parts) == 1:
                return [{"action": "key", "key": parts[0], "presses": 1}]
            # Check if multi-word single key like "page down" or "volume up"
            if normalize_key(expr) in (
                "pageup", "pagedown", "volumeup", "volumedown", "volumemute",
                "capslock", "printscreen", "up", "down", "left", "right"
            ):
                return [{"action": "key", "key": expr, "presses": 1}]
            return [{"action": "hotkey", "keys": parts}]

        return None

    def _parse_chained_rules(self, text: str) -> Optional[List[Dict[str, Any]]]:
        """Split simple multi-step commands like 'copy and switch window and paste'."""
        # Don't split inside dictation commands ("type apples and bananas")
        if re.match(r"^(?:please\s+)?(?:type|write|dictate|enter\s+text|input|search|google|find)\b", text, flags=re.I):
            return None
        parts = [p.strip() for p in re.split(r"\s+(?:and\s+then|then|and)\s+", text, flags=re.I) if p.strip()]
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
        # Strip optional markdown code fences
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

        for step in actions[:10]:  # safety cap on chained actions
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
            elif act == "search_web":
                query = str(step.get("query", ""))
                summaries.append(self.keyboard.search_web(query))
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
                time.sleep(0.08)

        return (" → ".join(summaries) if summaries else "Done"), should_sleep
