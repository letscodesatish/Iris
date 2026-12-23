<p align="center">
  <img src="overlay/assets/iris-256.png" width="128" alt="Iris">
</p>

<h1 align="center">Iris</h1>

<p align="center">
  A voice-first personal assistant for Windows that runs entirely on your own laptop.<br>
  Say <b>“Iris, …”</b> and it answers out loud. Click the floating eye to chat.
</p>

<p align="center">
  <img alt="version" src="https://img.shields.io/badge/version-1.0.1-a78bfa">
  <img alt="platform" src="https://img.shields.io/badge/platform-Windows%2011-7aa2ff">
  <img alt="cost" src="https://img.shields.io/badge/running%20cost-%E2%82%B90-5eead4">
  <img alt="python" src="https://img.shields.io/badge/python-3.10%20%7C%203.11%2B-informational">
</p>

---

## What it does

- **Always listening, voice first.** Starts with Windows. Say “Iris, what's the capital of Japan?” and it speaks
  the answer, usually starting within about a second. After it answers you have 10 seconds to ask a follow-up
  without saying “Iris” again. Press **Ctrl+Alt+I** to talk without the wake word.
- **Answers questions with a local AI model.** Uses [Ollama](https://ollama.com) with `qwen3:4b-instruct` on your GPU.
  Answers stream sentence by sentence, it remembers the conversation, and it knows today's date and time.
- **A small floating orb.** A 150 px animated iris that you can drag anywhere. It never takes focus or blocks
  other apps. The eye shows what Iris is doing: a violet ring means the microphone is live, a travelling light means it is thinking,
  a pulsing pupil means it is speaking.
- **A chat window when you want it.** Click the orb, the tray icon or press **Ctrl+Alt+Space**. Answers render
  markdown and code. Your voice conversations appear there too, so you can see exactly what Iris heard.
- **Safe by design.** Iris launches only apps on an allow-list and checks that they really opened. Risky actions need your
  on-screen approval for those exact parameters. Spending is capped at ₹0. There is an emergency stop (**Ctrl+Alt+Backspace**),
  and every action is written to an audit log.
- **Private.** Speech recognition, voice and AI all run locally. Nothing is sent to the cloud.

<p align="center">
  <img src="docs/evidence/iris-orb.png" width="120" alt="The Iris orb">
  &nbsp;&nbsp;
  <img src="docs/evidence/iris-chat.png" width="300" alt="The Iris chat window">
</p>

## Requirements

| | |
|---|---|
| OS | Windows 10/11 (tested on Windows 11, 125% display scaling) |
| GPU | Any GPU Ollama supports; tested on an RTX 3050 6 GB laptop GPU (model uses about 2.9 GB) |
| Python | 3.11+ for the core (stdlib only), **3.10** for the voice listener |
| Node.js | 18+ (installs Electron for the desktop app) |
| Ollama | with `qwen3:4b-instruct` pulled |
| Disk | about 4 GB (AI model 2.5 GB, speech models about 0.7 GB, Electron) |

## Install

```powershell
git clone https://github.com/letscodesatish/Iris.git
cd Iris

# 1. Local AI model
ollama pull qwen3:4b-instruct

# 2. Voice listener (separate Python 3.10 environment)
py -3.10 -m venv .venv-voice
.venv-voice\Scripts\python -m pip install -r requirements-voice.txt
python tools\setup_voice.py          # downloads VAD, Parakeet speech recognition and Piper voices into models\

# 3. Start Iris (installs Electron on first run)
powershell -File launch.ps1
```

On first start Iris registers itself to start with Windows. You can turn that off from the tray icon menu.

## Using it

| Do this | To |
|---|---|
| Say **“Iris, …”** / **“Hey Iris, …”** | ask anything by voice |
| **Ctrl+Alt+I**, then speak | push-to-talk (no wake word) |
| Click the orb / tray icon, or **Ctrl+Alt+Space** | open the chat window |
| **Ctrl+Alt+M** | microphone on/off |
| **Ctrl+Alt+H** | hide or show the orb |
| **Ctrl+Alt+Backspace** or say “Iris, stop” | emergency stop |
| Right-click the orb or tray icon | Listen now, Start with Windows, Quit |

Built-in commands (instant, no AI needed): `open calculator`, `open notepad`, `remember that upload day is Friday`,
`what's my upload day`, `correct upload day to Saturday`, `forget upload day` (asks for approval),
`add task: script the sponsor video`, `what should I do today`, `stop`, `resume`.

Command line: `python -m iris cmd "open notepad"`, `python -m iris brief`, `python -m iris export-memory`.

## How it works

```
 microphone ─► Silero VAD ─► Parakeet TDT 0.6B (speech → text) ─► wake word "Iris"
                                                                     │
   ┌──────────────── iris_voice (Python 3.10) ◄──── streamed answer ─┤
   │  Piper TTS speaks each sentence as soon as it arrives            │
   ▼                                                                   ▼
 speakers                    iris core (Python, stdlib, 127.0.0.1 + token)
                               cortex   fast intents  /  Ollama local model (streaming)
                               guardian permissions, exact-parameter approvals, ₹0 cap, emergency stop
                               memory   SQLite: facts, corrections, history, audit log
                               control  allow-listed app launch + window verification
                                                                       ▲
 overlay (Electron) ─ orb + chat windows, tray, hotkeys, supervises core + voice (auto-restart)
```

More detail: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · design decisions: [docs/DECISIONS.md](docs/DECISIONS.md) ·
voice measurements: [docs/VOICE.md](docs/VOICE.md) · status: [docs/STATUS.md](docs/STATUS.md) ·
known issues: [docs/KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md).

## Configuration

`data/config.json` is created on first run and validated on every start. Useful keys:

| Key | Default | Meaning |
|---|---|---|
| `LOCAL_MODEL` | `qwen3:4b-instruct` | Ollama model used for answers |
| `STT_ENGINE` | `parakeet` | `parakeet` = accurate English; `whisper` = multilingual incl. Hindi (run `tools\setup_voice.py --whisper`) |
| `VOICE_REPLY_WORDS` | `60` | target length of spoken answers (the chat has no limit) |
| `PRESENCE_MODE` | `Normal` | `Quiet` / `Do Not Disturb` / `Meeting` / `Recording` silence spoken replies |
| `APP_ALLOWLIST` | notepad, calculator, … | the only apps Iris may launch |
| `ADDITIONAL_SPENDING_LIMIT_INR` | `0` | hard spend cap; actions above it are refused even with approval |

## Tests

```powershell
python -m unittest discover -s tests                         # core (stdlib only)
.venv-voice\Scripts\python -m unittest discover -s tests     # + voice: wake word, Parakeet on test clips, speech text
```

## Version history

| Version | What it adds |
|---|---|
| **1.0.1** | Iris starts Ollama itself if it is not running and keeps the model loaded; clearer message when the model is down. |
| **1.0.0** | Documentation set (architecture, decisions, voice measurements, status, known issues, licences) and screenshots. |
| **0.4.0** | Desktop app: floating draggable orb, chat window with streaming answers, tray menu, hotkeys, start with Windows, supervision that restarts the core and voice if they stop, procedural app icon. |
| **0.3.0** | Voice: always-on listener with Silero VAD, Parakeet speech recognition with an “Iris” hotword boost, wake word and push-to-talk, Piper voices speaking answers sentence by sentence, barge-in, model download script, voice tests and test clips. |
| **0.2.0** | Command engine and local AI: intent routing, Ollama client with streaming, keep-alive and conversation history, allow-listed app launching with verification, loopback API with per-install token, command line, core tests. |
| **0.1.0** | Foundation: validated configuration, SQLite store with audit log, durable memory with corrections and history, task state machine with crash recovery, permission guardian with approvals, ₹0 spend cap and emergency stop. |

Details for every release: [CHANGELOG.md](CHANGELOG.md).

## Roadmap

- Web search so Iris can answer about news, prices and weather
- Computer control: acting inside apps with a visible AI cursor (UI Automation), with the same approval rules
- Gmail / Calendar / YouTube connectors (read-only first, owner consent)
- Better Hindi speech recognition alongside English

## Credits

[Ollama](https://ollama.com) · [Qwen3](https://huggingface.co/Qwen) (Apache-2.0) ·
[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (Apache-2.0) · [NVIDIA Parakeet TDT 0.6B v2](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2) (CC-BY-4.0) ·
[Silero VAD](https://github.com/snakers4/silero-vad) (MIT) · [Piper](https://github.com/rhasspy/piper) (GPL-3.0, used as a separate process) with voices
*Cori* (CC BY 4.0) and *Priyamvada* (CC BY-NC-SA 4.0) · [Electron](https://www.electronjs.org) (MIT).
Full list: [docs/THIRD_PARTY_LICENSES.md](docs/THIRD_PARTY_LICENSES.md). The iris artwork, icon and sounds are procedurally generated originals.
