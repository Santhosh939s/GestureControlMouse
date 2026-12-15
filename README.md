# 🖐️🎙️ GestureControlMouse + Jarvis Voice

> Control both your **mouse and keyboard** contactlessly using **real-time webcam hand gestures** and **offline voice commands ("Hey Jarvis")**, powered by **MediaPipe**, **OpenCV**, **Vosk**, a **small local LLM (`qwen3:1.7b` via Ollama)**, and **PyAutoGUI**, complete with an **interactive live web dashboard**!

---

## 🌟 Highlights

- **✨ Touchless Hand Mouse**: Move the cursor, left-click, right-click, drag & drop, and scroll using natural hand gestures with Exponential Moving Average (EMA) smoothing.
- **🎙️ Precision Dual-Stage Voice Recognition ("Hey Jarvis")**:
  - **Wake-Word & VAD (`Vosk` small, ~40 MB)**: Runs continuously at <5% CPU so you can say **"Hey Jarvis"** anytime offline.
  - **High-Accuracy Command Transcription (`faster-whisper base.en` int8)**: Accurately captures accents, punctuation, technical terms, and multi-word dictation in **under 1 second** on laptop CPU.
- **🖱️ + ⌨️ Click Anywhere & Command**: Use your hand gesture to click on any search box, editor, button, or window, and speak commands like `"type hello world"`, `"copy"`, `"paste"`, `"press enter"`, `"new tab"`, or `"scroll down"` — Jarvis executes them right where you clicked!
- **🧠 Hybrid Rule Engine + Small Laptop LLM**:
  - **Stage 1 (<1 ms)**: Instant deterministic parser handles common mouse, keyboard, typing, shortcut, and app-launch commands with zero delay.
  - **Stage 2 (Local AI via Ollama)**: Automatically falls back to a small local model (`qwen3:1.7b`, ~1.4 GB) running on your laptop to understand multi-step or natural-language commands (e.g., *"open a new tab and search for Python tutorials"*).
- **🌐 Interactive Web Dashboard (`localhost:5000`)**: Monitor live hand gestures, Jarvis wake state, live speech transcripts, recent command history, and toggle **Wake Jarvis**, **Mute Mic**, **Wake on Hand Click**, and **Pause Mouse**.

---

## 🏗️ Architecture

```
  ┌──────────────────────────┐        ┌────────────────────────────────┐
  │   Webcam Video Stream    │        │   Microphone (16kHz Mono)      │
  └────────────┬─────────────┘        └───────────────┬────────────────┘
               ▼                                      ▼
  ┌──────────────────────────┐        ┌────────────────────────────────┐
  │  MediaPipe 21 Landmarks  │        │ Vosk Offline STT ("Hey Jarvis")│
  └────────────┬─────────────┘        └───────────────┬────────────────┘
               ▼                                      ▼
  ┌──────────────────────────┐        ┌────────────────────────────────┐
  │    Gesture Classifier    │        │  CommandRouter (Rules + LLM)   │
  │ (Move, Click, Drag, Scrl)│        │  1. Instant Rules (<1 ms)      │
  └────────────┬─────────────┘        │  2. Local Ollama (qwen3:1.7b)  │
               │                      └───────┬───────────────┬────────┘
               │                              │               │
               ▼                              ▼               ▼
  ┌────────────────────────────────────────────────┐  ┌────────────────┐
  │       MouseController  +  KeyboardController   │  │  Flask Server  │
  │    (OS Cursor, Clicks, Typing, Hotkeys, Apps)  │  │ localhost:5000 │
  └────────────────────────────────────────────────┘  └───────┬────────┘
                                                              ▼
                                                      ┌────────────────┐
                                                      │ Web Dashboard  │
                                                      └────────────────┘
```

---

## ✋ Hand Mouse Gestures

| Gesture | Hand Pose | Mouse Action | Description |
| :--- | :--- | :--- | :--- |
| **Move Cursor** | **Index finger ONLY** extended | Move Cursor | Direct 1:1 mapped coordinate tracking with EMA jitter smoothing. |
| **Left Click** | **Index + Thumb pinch tap** | Single Left Click | Pinching index and thumb briefly triggers a left-click (and extends Jarvis wake timer). |
| **Right Click** | **Index + Middle tips touching** | Single Right Click | Raising index and middle fingers together and tapping tips triggers a right-click. |
| **Scroll Up / Down** | **Index + Middle spread apart** | Scroll Wheel Up / Down | Spread index and middle fingers; move hand up/down to scroll. |
| **Click & Drag** | **Index + Thumb pinch & hold** | Hold Left Click & Drag | Pinching for 12+ frames initiates drag. Release to drop. |
| **Idle / Pause** | **Closed Fist** | Pause Cursor | Closing fingers into a fist pauses cursor movement. |

---

## 🎙️ Voice Commands ("Hey Jarvis")

Say **"Hey Jarvis"** (you will hear a wake chime), or say **"Hey Jarvis \<command\>"** in one breath!
When Jarvis is awake (18s window, automatically extended when you click or speak), you can click on any input field or window and give commands:

| Category | Example Voice Commands |
| :--- | :--- |
| **Typing & Dictation** | `"type hello world"`, `"type python tutorial and press enter"`, `"write see you at 5 pm"` |
| **Keyboard Keys** | `"enter"`, `"press escape"`, `"tab"`, `"backspace"`, `"delete"`, `"space"`, `"page down"` |
| **Shortcuts** | `"copy"`, `"paste"`, `"cut"`, `"undo"`, `"redo"`, `"select all"`, `"save"`, `"find"`, `"clear line"` |
| **Mouse via Voice** | `"click"`, `"double click"`, `"right click"`, `"scroll up"`, `"scroll down"`, `"scroll to top"`, `"move left"`, `"drag"`, `"drop"`, `"pause mouse"`, `"resume mouse"` |
| **Browser & Windows** | `"new tab"`, `"close tab"`, `"reopen tab"`, `"next tab"`, `"refresh"`, `"switch window"`, `"close window"`, `"minimize"`, `"maximize"`, `"show desktop"`, `"screenshot"` |
| **Apps, Windows & Web** | `"open notepad"`, `"open vs code"`, `"switch to chrome"`, `"open youtube and search lo-fi music"`, `"search for weather today"` |
| **Repeat & Chained** | `"scroll down 3 times"`, `"press backspace 5 times"`, `"select all and copy"`, `"write a short thank you email"` |
| **Media & Sleep** | `"volume up"`, `"volume down"`, `"mute"`, `"play music"`, `"go to sleep"` |

> **Tip — "Wake on Hand Click" mode**: Toggle **"Wake on Click"** in the web dashboard so every time you pinch-click on something with your hand, Jarvis automatically wakes up ready for your voice command!

---

## ⌨️ In-App Hotkeys (OpenCV Window)

| Key | Function |
| :---: | :--- |
| <kbd>V</kbd> | **Wake / Sleep** Jarvis voice listener |
| <kbd>M</kbd> | **Mute / Unmute** microphone |
| <kbd>P</kbd> | **Pause / Resume** hand-gesture mouse control |
| <kbd>S</kbd> | **Toggle skeleton** overlay on OpenCV HUD |
| <kbd>Q</kbd> or <kbd>ESC</kbd> | **Quit** application cleanly |

---

## 🚀 Getting Started & Installation

### 1. Clone the Repository
```bash
git clone https://github.com/Santhosh939s/GestureControlMouse.git
cd GestureControlMouse
```

### 2. Install Python Dependencies
Python 3.9 or 3.10+ recommended.
```bash
pip install -r requirements.txt
```

### 3. Speech Model (Automatic)
On first launch, `voice_engine.py` automatically downloads the lightweight offline **Vosk small English model** (`vosk-model-small-en-us-0.15`, ~40 MB) into `models/`. No manual download required!

### 4. Optional Local Small LLM (For Natural-Language Commands)
For multi-step or free-form voice commands (e.g. *"open a new tab and search for weather"*), install [Ollama](https://ollama.com/) and pull a small laptop-friendly model:
```bash
ollama pull qwen3:1.7b
```
The app automatically starts `ollama serve` in the background if Ollama is installed, and works completely offline even without Ollama via its fast rule engine.

---

## 💻 How to Run

### Method 1: One-Click Launcher (Windows)
Double-click `run.bat` or run in terminal:
```cmd
.\run.bat
```

### Method 2: Command Line
```bash
python main.py
```

Once started:
1. The **OpenCV Camera HUD** opens showing your hand skeleton, gesture state, and Jarvis status.
2. The **Live Web Dashboard** automatically opens at **`http://localhost:5000`**.

---

## 📁 Project Structure

```
GestureControlMouse/
├── config.py               # Camera, gesture thresholds, voice wake-word & LLM settings
├── hand_detector.py        # MediaPipe Hands wrapper (21 3D landmarks)
├── gesture_classifier.py   # Rule-based hand gesture state engine
├── mouse_controller.py     # Thread-safe OS mouse driver with EMA smoothing
├── keyboard_controller.py  # Thread-safe OS keyboard typing, hotkeys & safe app launcher
├── command_router.py       # Hybrid rule parser + local Ollama (qwen3:1.7b) action router
├── voice_engine.py         # Always-on offline Vosk wake-word ("Hey Jarvis") & audio engine
├── server.py               # Flask REST API bridge (/api/gesture, /api/voice/*, /api/command)
├── main.py                 # Main orchestration loop & OpenCV HUD
├── run.bat                 # Windows quick launcher
├── requirements.txt        # Python dependencies
├── website/
│   └── index.html          # Interactive live dashboard (Gestures + Jarvis controls)
└── README.md               # Documentation
```

---

## ⚙️ Configuration (`config.py`)

Key settings you can customize:
- `WAKE_WORDS`: Add custom wake phrases (default includes `"hey jarvis"`, `"jarvis"`).
- `VOICE_ACTIVE_TIMEOUT_SEC`: How long Jarvis stays awake after waking or acting (`18.0` seconds).
- `WAKE_ON_CLICK`: Set `True` to auto-wake Jarvis whenever your hand pinch-clicks.
- `LLM_MODEL`: Local Ollama model name (default `"qwen3:1.7b"`). Set `LLM_ENABLED = False` to run purely with the instant rule engine.
- `SMOOTHING_FACTOR`: Cursor EMA smoothing (`0.25`).

---

## 📜 License

This project is licensed under the MIT License.
