# Changelog

All notable changes to Iris. Versions follow [semantic versioning](https://semver.org).

## [1.5.0] - 2026-12-23
### Added
- Desktop agent (`iris/agent.py`, `iris/hands.py`, `iris/plans.py`): "open chrome and search …", "play … on
  youtube", "open notepad and write a poem about …", "type … and press enter", "click sign in", "volume up",
  "minimize chrome", "switch to vs code", and similar, in English and Hinglish.
- Hands: keyboard and mouse through SendInput (Unicode typing, Hindi included), any installed app (Start-menu
  shortcuts and Store apps), Chrome search typed into the address bar, YouTube's first real video, clicking
  buttons and links by their accessible name (UI Automation), polite window close, volume and media keys.
- Planning: rules for common phrasings; anything else planned by the local model as JSON and validated
  against a fixed set of step types. The planner sees only the owner's words.
- Safety: guardian actions `agent.run`, `desk.step`, `desk.sensitive`. Steps that would send a message, buy,
  pay, delete, submit, or type into terminals / system settings pause for "approve" (voice or chat, valid 3
  minutes, exactly that step). Typing into password boxes is refused. Opening terminals needs approval. "stop"
  and the emergency stop cancel a running task, even mid-typing. Every step is audited.
- "approve" is now understood when spoken or typed (it was only a button before).
- The chat shows each step while a task runs; voice says "On it." and then what was done.
### Changed
- Apps outside the old allow-list now open through the agent instead of being refused.
- Tests set `IRIS_NO_HANDS=1`: no test can press keys, click or open apps on the real desktop.

## [1.4.2] - 2026-12-23
### Fixed
- Typing "stop" in the chat (e.g. to stop a reading) turned on the emergency stop, so every later question was
  refused with "emergency stop is active" until "resume". A plain "stop", "okay, stop", "bas"… now only stops
  Iris talking (voice and the Windows fallback voice).
### Changed
- The emergency stop needs "emergency stop", "stop everything", "abort" or Ctrl+Alt+Backspace.
- While it is on, Iris answers "The emergency stop is on… say 'Iris, resume' or type resume".

## [1.4.1] - 2026-12-23
### Fixed
- Saying "stop" didn't stop Iris. While talking, Iris only reacted to speech much louder than its own voice;
  afterwards "okay, stop", "just stop", "that's enough" were sent to the AI as questions.
### Added
- A small keyword spotter (sherpa-onnx KWS, 3.3M parameters, Apache-2.0) hears "stop" / "enough" over
  Iris's own voice; a hit that lines up with a similar word Iris was saying ("stock", "step") is ignored.
- Stop phrases handled locally in the voice process: "okay, stop", "bas", "ruko", "chup", "be quiet"…;
  "stop, repeat that in Hindi" stops and runs the rest. A stop said while Iris is thinking drops that answer.
- `tools/setup_voice.py` downloads the spotter.

## [1.4.0] - 2026-12-23
### Added
- Whole-page text through Windows UI Automation: the article (else the main section, else the document) of the
  owner's window, including what's scrolled out of view, exact (no OCR errors), without menus, sidebars or
  footers. Read-aloud and "summarise this article" use it; OCR of the visible window is the fallback.
- "Read from here" / "this paragraph" reads only what's visible.
- `READ_ALOUD_CHARS` default 20000 (was 6000).
### Fixed
- Read-aloud on a Chrome article read only one paragraph: only that much was on screen. It now reads the whole
  article.

## [1.3.1] - 2026-12-23
### Fixed (found in real use)
- Read-aloud gave a summary for "read the article on the screen", "read on behalf of me" and "don't give me
  summary, only read it" (speech recognition heard "summary" as "somebody"). Any read request now reads word for
  word unless it asks to summarise or explain; "don't summarise", "line by line" and "word by word" always read.
- "What is my sister name?" found nothing because the fact was saved as "sister's name". Facts are now matched
  by their words, and a question with no matching fact goes to the model, which sees the whole profile.
- Food habits weren't learned, and a question starting "Iris, as a vegetarian…" saved "Iris" as the owner's
  name. The extractor now covers diet, health and fitness, reads facts inside questions, never takes "Iris" as
  the name, and "remember this" keeps the sentence as a note when no fact can be pulled out.
- Closing the engine waits for background learning before closing the database (tests could crash when a
  learning thread was still writing).

## [1.3.0] - 2026-12-23
### Added
- Read-aloud: "read this to me", "read this email", "padh ke sunao", "पढ़ो" read the main text of the owner's
  window word for word, straight from OCR to the voice (never through the model). Starts 0.2–0.8 s after asking.
- OCR now returns each line's position; `screen.main_text` keeps the body column, drops title bars, menus, tabs,
  sidebars and status bars, joins wrapped lines and keeps early line breaks (code, lists).
- From the chat: Iris's voice reads it (Windows' voice if the mic is off), with a **Stop reading** button.
- Voice process accepts `say` and `hush` commands from the app.
- Setting `READ_ALOUD_CHARS`; 4 more tests.
### Security
- Read-aloud uses the same owner-only screen permission; only a marker ("I read out …"), not the text, goes into
  the conversation.

## [1.2.0] - 2026-12-23
### Added
- Personal memory (`iris/profile.py`): facts the owner mentions about themselves are extracted in the background
  after each answer (local model, JSON mode) and saved locally; a changed fact supersedes the old one. Every
  answer gets the owner's profile. "What do you know about me?" lists it; weather falls back to the learned city.
- Screen reading (`iris/screen.py`): "explain this error", "summarise this page", "what's on my screen?" read the
  text of the owner's window (PrintWindow at 2x + Windows OCR in a resident PowerShell). Voice says "Let me
  look."; the chat shows "Reading your screen" and which app was read.
- Chat note when Iris learns something ("🧠 Remembered: …").
- Setting `LEARN_ABOUT_ME`.
- 13 offline tests for memory and screen reading.
### Security
- Memory reads and screen reading are owner-only: web pages, mail or documents can't trigger them.
- Passwords, PINs, OTPs and card, bank, Aadhaar or PAN numbers are refused before reaching the model and never
  stored or kept in the conversation.
- Screen captures are deleted right after OCR; screen text isn't stored, isn't kept in the conversation and never
  goes online; password-manager windows are never read.
### Changed
- "This week/month/year" no longer forces a web search ("suggest a study plan for this week").

## [1.1.0] - 2026-12-23
### Added
- Answers from the internet (`iris/web.py`, `iris/research.py`), free sources with no account or key:
  web search (Brave Search → DuckDuckGo → Wikipedia, a refusing site rests 10 min to 2 h), Google News
  headlines, Open-Meteo weather (old Indian city names mapped, the owner's country preferred).
- Deciding when to search: rules for time-sensitive questions, the model's own `web_search` / `get_weather` /
  `get_news` tool calls, and a doubt check that replaces "as of my last update…" answers with a search.
- Follow-ups to a web answer ("how old is he?", "and in Mumbai?") are rewritten with the conversation and looked
  up again.
- Voice says "Let me check." while it searches; the chat shows "Searching the web", a "searched the web" tag and
  numbered, clickable sources.
- Settings `WEB_ACCESS` (on/off) and `HOME_CITY`.
- 17 offline tests for rules, parsers, address safety and the lookup flow.
### Security
- Web text is untrusted: it goes to the model inside a marked block with instructions to use it only as facts.
  The model's tools are read-only lookups; fetching is limited to public addresses (localhost, LAN and non-http
  addresses are refused, on every redirect too).

## [1.0.1] - 2026-12-23
### Fixed
- "Ollama unreachable" after boot: Ollama's own Startup shortcut can start late or not at all, and Iris's
  warm-up gave up after 10 minutes. Iris now starts Ollama itself when it is not answering (checked every
  15 s), keeps the model loaded for as long as it runs, and a question waits up to 12 s for the model
  instead of failing at once.
- Clearer reply when the model is down, saying that fast commands still work.
- No more tracebacks in `data/core.log` when a client stops waiting for a reply.

## [1.0.0] - 2026-12-23
### Added
- Documentation: architecture overview, design decision log, voice setup and measurements, status table,
  known issues, third-party licences.
- Screenshots of the orb, the chat window and the orb over a real desktop.
- Full README with install, usage, configuration and version history.

## [0.4.0] - 2026-12-23
### Added
- Floating orb: 150 px transparent, always-on-top, draggable window with a procedural “living iris”; never takes
  focus, so it never blocks other apps. Its look follows real state (mic live, thinking, speaking, stopped).
- Chat window: streaming answers, safe markdown and code rendering, voice-turn transcript, approval buttons,
  history kept locally.
- Tray menu and hotkeys: chat (Ctrl+Alt+Space), push-to-talk (Ctrl+Alt+I), mic (Ctrl+Alt+M), hide orb
  (Ctrl+Alt+H), emergency stop (Ctrl+Alt+Backspace).
- Start with Windows (toggle in the tray); one instance at a time.
- Supervision: the app starts the core and the voice listener and restarts them with back-off if they stop.
- Procedural app icon generator (`tools/make_icon.py`) and multi-size `.ico`.
- `launch.ps1` one-command start.
### Fixed
- The orb no longer grows while dragged at fractional display scaling (fixed-size `setBounds`).

## [0.3.0] - 2026-12-23
### Added
- Always-on voice listener (`iris_voice`): Silero VAD, NVIDIA Parakeet TDT 0.6B v2 speech recognition
  (English) with beam search and a hotword boost for “Iris”, optional Whisper-small for Hindi.
- Wake word “Iris” / “Hey Iris” with measured mis-hearings accepted only at the start of a sentence; 10 s follow-up window.
- Push-to-talk command channel (chime, then one sentence without the wake word).
- Streaming speech: answers are spoken sentence by sentence while the model is still writing;
  markdown, emoji and URLs are stripped before speaking.
- Barge-in (interrupt Iris by talking), echo guard, microphone-stall watchdog, latency metrics.
- `tools/setup_voice.py` model downloader and `requirements-voice.txt`.
- Voice tests and synthetic test clips; Piper voice auditions.

## [0.2.0] - 2026-12-23
### Added
- Intent routing: instant regex commands (English, Hindi, Hinglish) and a local-model path.
- Ollama client: streaming, `keep_alive` so the model stays loaded, warm-up at start, spoken vs chat answer styles,
  rolling conversation history, current date/time in context.
- Engine: plan, authorise, act, verify for each command, with task tracking and audit.
- Allow-listed app launching with verification that a new window actually appeared.
- Loopback HTTP API (127.0.0.1 + per-install token) with NDJSON streaming and conversation reset.
- Command line: `python -m iris serve | cmd | brief | export-memory`.
- Core test suite.

## [0.1.0] - 2026-12-23
### Added
- Validated configuration with safe defaults (₹0 spending limit, presence modes, app allow-list).
- SQLite store (WAL) with an append-only audit log.
- Durable memory: remember, correct (supersedes older records), history, forget (soft delete), export.
- Task state machine with idempotency keys and crash recovery.
- Guardian: action risk levels, untrusted sources limited to reads, approvals bound to exact parameters with expiry,
  spend cap that approval cannot override, emergency stop and resume.
