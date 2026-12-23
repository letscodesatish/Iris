<p align="center">
  <img src="overlay/assets/iris-256.png" width="128" alt="Iris">
</p>

<h1 align="center">Iris</h1>

<p align="center">
  A voice-first personal assistant for Windows that runs entirely on your own laptop.<br>
  Say <b>“Iris, …”</b> and it answers out loud. Click the floating eye to chat.
</p>

<p align="center">
  <img alt="version" src="https://img.shields.io/badge/version-1.5.0-a78bfa">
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
- **Answers from the internet.** Questions about anything current (news, weather, prices, scores, who holds a
  job now, the latest version of something) are looked up online first, and the answer is built from what it
  finds. Iris says “Let me check.” while it searches; the chat window lists the sources. Free sources only, no
  account or API key: Brave Search, DuckDuckGo and Wikipedia for search, Google News for headlines, Open-Meteo for
  weather. Timeless questions (“what is RAM?”) are still answered instantly from the local model.
- **Remembers you.** Mention things about yourself (“I'm a 2nd year BTech student at NIT Trichy”, “I moved to
  Bengaluru”) and Iris picks the facts up in the background, then uses them in its answers: your name, your exam
  date in a study plan, your city for the weather. A changed fact replaces the old one. Ask “what do you know about
  me?” to see everything; “forget …” and “correct … to …” change it. Stored only on this laptop; passwords, PINs,
  OTPs and card, bank, Aadhaar or PAN numbers are never kept.
- **Sees your screen when you ask.** “Explain this error”, “summarise this page”, “what's on my screen?”: Iris
  reads the text of the window you're working in (Windows' built-in OCR; it skips its own windows and works even
  if the chat covers part of it) and answers about it. It says “Let me look.” first. The capture is deleted
  straight after reading, the text is used for that one answer only and never goes online, and password
  managers are never read.
- **Reads the screen out loud for you.** “Read this to me”, “read this article”, “padh ke sunao”: Iris reads the
  whole article or document word for word in its own voice, including the parts scrolled out of view, straight
  from the page and never through the AI, so nothing is reworded. In browsers and document apps the text comes
  through Windows accessibility (what screen readers use), so it's exact and leaves out menus, sidebars and
  footers; other apps fall back to reading the visible window with OCR. “Read from here” reads only what's on
  screen. Say “Iris, stop” to cut it short; typed in the chat there's a **Stop reading** button.
- **Does tasks on your laptop.** Say or type what you want done and Iris does it with the keyboard and mouse,
  like a person, then tells you what actually happened:
  - “open chrome and search for python decorators”, “google how to make tea”, “search mechanical keyboard on amazon”
  - “play kesariya on youtube”, “youtube pe lofi music chalao”, “pause the music”, “next song”, “volume up”
  - “open notepad and write a short poem about rain” (Iris writes it with the AI, then types it)
  - “type hello and press enter”, “click sign in”, “save it and close notepad”, “switch to vs code”,
    “minimize chrome”, “new tab”, “scroll down”, “open whatsapp”, “go to github”
  Common phrasings in English and Hinglish are understood instantly; anything else is planned by the local AI
  from a fixed set of safe step types. Iris opens any app installed on the laptop and clicks buttons and links
  by their names (Windows accessibility). The chat shows each step as it happens; say **“stop”** to cancel.
  **Iris asks first** (“say approve”) before anything that sends a message (Enter in WhatsApp, Gmail…), buys,
  pays, deletes, submits, or types into a terminal or system settings, and it **never types into a password
  box**. Only you can start a task, and the AI that plans never sees web pages or your screen.
- **A small floating orb.** A 150 px animated iris that you can drag anywhere. It never takes focus or blocks
  other apps. The eye shows what Iris is doing: a violet ring means the microphone is live, a travelling light means it is thinking,
  a pulsing pupil means it is speaking.
- **A chat window when you want it.** Click the orb, the tray icon or press **Ctrl+Alt+Space**. Answers render
  markdown and code. Your voice conversations appear there too, so you can see exactly what Iris heard.
- **Safe by design.** Every step of a task is checked by a permission system and checked afterwards; risky steps need your
  approval for exactly that step, by voice or chat. Spending is capped at ₹0. There is an emergency stop (**Ctrl+Alt+Backspace**),
  and every action is written to an audit log.
- **Private by default.** Speech recognition, voice, the AI model, your profile and screen reading all run
  locally. Only the search words of questions that need the internet leave the laptop (to the search sites
  above), and `WEB_ACCESS` turns that off. Web pages and documents can never make Iris read your profile or screen.

<p align="center">
  <img src="docs/evidence/iris-orb.png" width="120" alt="The Iris orb">
  &nbsp;&nbsp;
  <img src="docs/evidence/iris-chat.png" width="300" alt="The Iris chat window">
  &nbsp;&nbsp;
  <img src="docs/evidence/iris-web-answer.png" width="300" alt="A web answer with its sources">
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
| “Iris, open chrome and search …”, “play … on youtube”, “type … and press enter” | do a task on the laptop |
| Say or type **“approve”** | let Iris do the step it's waiting on (sending, buying, terminals…) |
| **Ctrl+Alt+I**, then speak | push-to-talk (no wake word) |
| Click the orb / tray icon, or **Ctrl+Alt+Space** | open the chat window |
| **Ctrl+Alt+M** | microphone on/off |
| **Ctrl+Alt+H** | hide or show the orb |
| Say or type **“stop”**, “okay, stop”, “that's enough”, “bas”, “ruko” | Iris stops talking or reading (even mid-sentence) |
| **Ctrl+Alt+Backspace**, or say/type “emergency stop” | emergency stop: pauses all work until you say or type `resume` |
| Right-click the orb or tray icon | Listen now, Start with Windows, Quit |

Built-in commands (instant, no AI needed): `open calculator`, `open notepad`, `remember that upload day is Friday`,
`what's my upload day`, `correct upload day to Saturday`, `forget upload day` (asks for approval),
`add task: script the sponsor video`, `what should I do today`, `stop`, `emergency stop`, `resume`.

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
                               research when to search; web: Brave/DDG/Wikipedia, News, Open-Meteo
                               profile  learns personal facts in the background; screen: window OCR
                               guardian permissions, exact-parameter approvals, ₹0 cap, emergency stop
                               memory   SQLite: facts, corrections, history, audit log
                               agent    plans (rules / model) → guardian checks each step → hands act → verify
                               hands    SendInput keyboard/mouse, any installed app, Chrome, UI Automation clicks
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
| `WEB_ACCESS` | `true` | look things up online for current questions; `false` = answer only from the local model |
| `HOME_CITY` | `""` | city used for “what's the weather?” when you don't name one (otherwise the city Iris learned, or it asks) |
| `READ_ALOUD_CHARS` | `20000` | most text read out in one go (about 20 minutes of speech) |
| `LEARN_ABOUT_ME` | `true` | pick up personal facts you mention; `false` = only what you ask it to “remember …” |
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
| **1.5.0** | Desktop agent: opens any installed app or website, searches Google/YouTube/Amazon…, plays YouTube videos, types, writes with the AI, presses keys, clicks buttons by name, manages windows, volume and music. Rules for common English/Hinglish phrasings, the local model for the rest; every step checked by the guardian, sensitive steps wait for “approve”, never types passwords, “stop” cancels. |
| **1.4.2** | A typed “stop” no longer turns on the emergency stop (which paused everything until “resume”); it just stops Iris talking. The emergency stop needs “emergency stop” or Ctrl+Alt+Backspace, and while it's on Iris says how to resume. |
| **1.4.1** | “Stop” works while Iris is talking: a small keyword spotter hears “stop” / “enough” over Iris's own voice and ignores her own similar-sounding words; “okay, stop”, “just stop”, “bas” after an answer go quiet instead of being sent to the AI; a stop said while Iris is still thinking drops that answer. |
| **1.4.0** | Whole-page reading through Windows accessibility: read-aloud and “summarise this article” get the entire article (exact text, below the fold too), not just the visible part; OCR stays the fallback. |
| **1.3.1** | Read-aloud understands how people actually ask (“read the article on the screen”, “don't give me a summary, just read it”); memory finds facts however they're asked, learns diet and facts inside questions, keeps “remember this” as a note. |
| **1.3.0** | Read-aloud: the main text of your window read out word for word (OCR line positions separate the body from menus and sidebars), from voice or chat, with Stop reading. |
| **1.2.0** | Personal memory: learns facts about you from conversation, uses them in every answer, “what do you know about me?”, secrets refused. Screen reading on request with Windows OCR, owner-only. |
| **1.1.0** | Answers from the internet: search (Brave → DuckDuckGo → Wikipedia), news headlines, weather; rules + the model + a doubt check decide when to search; follow-ups re-search; sources in the chat; “Let me check.” in voice. |
| **1.0.1** | Iris starts Ollama itself if it is not running and keeps the model loaded; clearer message when the model is down. |
| **1.0.0** | Documentation set (architecture, decisions, voice measurements, status, known issues, licences) and screenshots. |
| **0.4.0** | Desktop app: floating draggable orb, chat window with streaming answers, tray menu, hotkeys, start with Windows, supervision that restarts the core and voice if they stop, procedural app icon. |
| **0.3.0** | Voice: always-on listener with Silero VAD, Parakeet speech recognition with an “Iris” hotword boost, wake word and push-to-talk, Piper voices speaking answers sentence by sentence, barge-in, model download script, voice tests and test clips. |
| **0.2.0** | Command engine and local AI: intent routing, Ollama client with streaming, keep-alive and conversation history, allow-listed app launching with verification, loopback API with per-install token, command line, core tests. |
| **0.1.0** | Foundation: validated configuration, SQLite store with audit log, durable memory with corrections and history, task state machine with crash recovery, permission guardian with approvals, ₹0 spend cap and emergency stop. |

Details for every release: [CHANGELOG.md](CHANGELOG.md).

## Roadmap

- Agent: multi-step tasks that look at the result of each step (e.g. fill a form from a document), a visible cursor
- Gmail / Calendar / YouTube connectors (read-only first, owner consent)
- Better Hindi speech recognition alongside English

## Credits

[Ollama](https://ollama.com) · [Qwen3](https://huggingface.co/Qwen) (Apache-2.0) ·
[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (Apache-2.0) · [NVIDIA Parakeet TDT 0.6B v2](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2) (CC-BY-4.0) ·
[Silero VAD](https://github.com/snakers4/silero-vad) (MIT) · [Piper](https://github.com/rhasspy/piper) (GPL-3.0, used as a separate process) with voices
*Cori* (CC BY 4.0) and *Priyamvada* (CC BY-NC-SA 4.0) · [Electron](https://www.electronjs.org) (MIT).
Web answers use [Brave Search](https://search.brave.com), [DuckDuckGo](https://duckduckgo.com),
[Wikipedia](https://www.wikipedia.org) (text CC BY-SA 4.0), [Google News](https://news.google.com) and
weather data by [Open-Meteo.com](https://open-meteo.com) (CC BY 4.0).
Full list: [docs/THIRD_PARTY_LICENSES.md](docs/THIRD_PARTY_LICENSES.md). The iris artwork, icon and sounds are procedurally generated originals.
