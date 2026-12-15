"""
test_jarvis.py — Automated tests for CommandRouter, VoiceEngine, KeyboardController, and Flask API.
Uses mocks for OS mouse/keyboard dispatch so running tests does not move the user's cursor.
"""
from unittest.mock import MagicMock
import pytest

import config
from command_router import CommandRouter
from keyboard_controller import normalize_key
from voice_engine import VoiceEngine
import server as srv


@pytest.fixture
def router_and_mocks():
    mouse = MagicMock()
    keyboard = MagicMock()
    keyboard.type_text.side_effect = lambda text, press_enter=False: f'Typed: "{text}"'
    keyboard.press_key.side_effect = lambda key, presses=1: f"Key: {key}"
    keyboard.hotkey.side_effect = lambda keys: f"Hotkey: {'+'.join(keys)}"
    keyboard.open_app.side_effect = lambda app: f"Launched {app}"
    keyboard.search_web.side_effect = lambda q: f'Searching Google: "{q}"'
    pause_cb = MagicMock()

    old_llm = config.LLM_ENABLED
    config.LLM_ENABLED = False
    try:
        router = CommandRouter(mouse=mouse, keyboard=keyboard, on_pause_mouse=pause_cb)
        yield router, mouse, keyboard, pause_cb
    finally:
        config.LLM_ENABLED = old_llm


def test_key_aliases():
    assert normalize_key("Return") == "enter"
    assert normalize_key("escape") == "esc"
    assert normalize_key("Control") == "ctrl"
    assert normalize_key("volume up") == "volumeup"
    assert normalize_key("F5") == "f5"


def test_mouse_voice_commands(router_and_mocks):
    router, mouse, _, pause_cb = router_and_mocks

    assert router.handle("click").handled
    mouse.left_click.assert_called_once()

    assert router.handle("double click").handled
    mouse.double_click.assert_called_once()

    assert router.handle("right click").handled
    mouse.right_click.assert_called_once()

    assert router.handle("scroll down").handled
    mouse.scroll.assert_called_with(-450)

    assert router.handle("scroll up").handled
    mouse.scroll.assert_called_with(450)

    assert router.handle("drag").handled
    mouse.start_drag.assert_called_once()

    assert router.handle("drop").handled
    mouse.end_drag.assert_called_once()

    assert router.handle("pause mouse").handled
    pause_cb.assert_called_with(True)

    assert router.handle("resume mouse").handled
    pause_cb.assert_called_with(False)


def test_keyboard_voice_commands(router_and_mocks):
    router, _, keyboard, _ = router_and_mocks

    res = router.handle("type Hello World and press enter")
    assert res.handled and res.source == "rule"
    keyboard.type_text.assert_called_with("Hello World", press_enter=True)

    res = router.handle("copy")
    assert res.handled
    keyboard.hotkey.assert_called_with(["ctrl", "c"])

    res = router.handle("press control shift esc")
    assert res.handled
    keyboard.hotkey.assert_called_with(["control", "shift", "esc"])

    res = router.handle("press enter")
    assert res.handled
    keyboard.press_key.assert_called_with("enter", presses=1)

    res = router.handle("open notepad")
    assert res.handled
    keyboard.open_app.assert_called_with("notepad")

    res = router.handle("search for weather today")
    assert res.handled
    keyboard.search_web.assert_called_with("weather today")

    res = router.handle("select all and copy")
    assert res.handled and res.source == "rule"
    assert len(res.actions) == 2
    assert res.actions[0]["keys"] == ["ctrl", "a"]
    assert res.actions[1]["keys"] == ["ctrl", "c"]


def test_advanced_nlp_repeat_youtube_window(router_and_mocks):
    router, mouse, keyboard, _ = router_and_mocks
    keyboard.search_youtube.side_effect = lambda q: f'Searching YouTube: "{q}"'
    keyboard.focus_window.side_effect = lambda t: f"Switched to: {t}"
    keyboard.adjust_brightness.side_effect = lambda d: "Brightness Up" if d > 0 else "Brightness Down"

    # Polite filler + repeat count
    res = router.handle("please scroll down 3 times.")
    assert res.handled and res.source == "rule"
    mouse.scroll.assert_called_with(-1350)

    res = router.handle("press backspace twice")
    assert res.handled
    keyboard.press_key.assert_called_with("backspace", presses=2)

    res = router.handle("open youtube and search lo-fi beats")
    assert res.handled
    keyboard.search_youtube.assert_called_with("lo-fi beats")

    res = router.handle("switch to chrome")
    assert res.handled
    keyboard.focus_window.assert_called_with("chrome")

    res = router.handle("brightness up")
    assert res.handled
    keyboard.adjust_brightness.assert_called_with(15)


def test_whisper_punctuation_wake_word_stripping(router_and_mocks):
    router, mouse, _, _ = router_and_mocks
    ve = VoiceEngine(router=router)
    ve.state = "SLEEPING"

    # Whisper outputs capitalized, punctuated text
    ve._process_utterance("Hey Jarvis, scroll down.")
    mouse.scroll.assert_called_with(-450)
    assert ve.state == "AWAKE"


def test_wake_word_parsing_and_click_behavior(router_and_mocks):
    router, mouse, _, _ = router_and_mocks
    ve = VoiceEngine(router=router)
    ve.state = "SLEEPING"

    # Wake word only -> stays awake waiting for next command or click
    ve._process_utterance("hey jarvis")
    assert ve.state == "AWAKE"

    # Click while awake extends awake timeout
    ve._awake_until = 1.0
    ve.notify_click()
    assert ve._awake_until > 10.0

    # One-breath wake + command
    ve.state = "SLEEPING"
    ve._process_utterance("hey jarvis double click")
    mouse.double_click.assert_called_once()
    assert ve.state == "AWAKE"

    # Sleep command puts Jarvis to sleep
    ve._process_utterance("go to sleep")
    assert ve.state == "SLEEPING"

    # Wake on click when enabled
    ve.set_wake_on_click(True)
    ve.notify_click()
    assert ve.state == "AWAKE"


def test_llm_json_extraction():
    raw = '```json\n[{"action":"hotkey","keys":["ctrl","t"]},{"action":"type","text":"hi","press_enter":true}]\n```'
    parsed = CommandRouter._extract_json_actions(raw)
    assert len(parsed) == 2
    assert parsed[0]["action"] == "hotkey"
    assert parsed[1]["text"] == "hi"


def test_flask_api_endpoints(router_and_mocks):
    router, mouse, _, _ = router_and_mocks
    ve = VoiceEngine(router=router)
    ve.state = "SLEEPING"

    srv.register_callbacks(
        wake=ve.wake,
        sleep=ve.sleep,
        toggle_mute=ve.toggle_mute,
        toggle_wake_on_click=lambda: ve.set_wake_on_click(not ve.wake_on_click),
        toggle_pause=lambda: True,
        run_command=ve.execute_text_command,
    )

    client = srv.app.test_client()
    assert client.get("/").status_code == 200
    assert client.get("/api/gesture").status_code == 200
    assert client.post("/api/voice/wake").status_code == 200
    assert ve.state == "AWAKE"

    r = client.post("/api/command", json={"text": "left click"})
    assert r.status_code == 200
    assert r.get_json()["ok"] is True
    mouse.left_click.assert_called_once()

    assert client.post("/api/voice/sleep").status_code == 200
    assert ve.state == "SLEEPING"
