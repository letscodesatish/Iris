# Iris: status (2026-12-23)

## How to run
- `powershell -File launch.ps1`: starts the overlay, which starts the core if needed.
- Hotkeys: **Ctrl+Alt+Space** command bar · **Ctrl+Alt+Backspace** emergency stop · **Ctrl+Alt+H** hide · **Ctrl+Alt+Q** quit.
- CLI without UI: `python -m iris cmd "open notepad"`, `python -m iris brief`, `python -m iris export-memory`.
- Tests: `python -m unittest discover -s tests` (13 tests).

## Environment (measured, not from the brief)
Windows 11 Home 10.0.26300 · AMD Ryzen 5 8645HS · 15.2 GB RAM · RTX 3050 6 GB Laptop + Radeon 760M ·
1920x1080 primary display · 109 GB free on C: · Python 3.14.3 · Node 24.19 · Electron 45.8.2 · Ollama with gemma4:12b.
The brief's i3-10105F / RTX 5060 Ti 16 GB desktop is **not** this machine. Everything below is from this laptop.

## Feature state
| Area | State | Evidence |
|---|---|---|
| Config (validated, section 03) | Implemented | `iris/config.py`, tests |
| Task state machine, idempotency, crash recovery | Functionally verified | tests `TaskAndRecoveryTests` |
| MEMORY: save, restart, correct/supersede, delete-with-approval, export (AT-08) | Functionally verified | `MemoryTests` |
| GUARDIAN: permissions, exact-param approvals, untrusted sources, INR 0 spend cap, emergency stop (AT-15 subset) | Functionally verified | `SecurityTests` |
| Fast-path routing (regex intents) | Implemented | `RoutingTests` |
| CONTROL: allow-listed app launch with window-based verification | Functionally verified on this PC | Notepad 1.3 s, Calculator 0.3 s (live run, audit table) |
| Deep path: local Ollama (INR 0), streaming, conversation memory, model kept loaded | Functionally verified | first token about 0.3 s warm; follow-up questions use the last turns; `keep_alive=-1` removed the 18 s reloads that made real answers take 8–30 s |
| Honest degradation when model is down (AT-06 subset) | Functionally verified | `test_deep_path_degrades_honestly` |
| Loopback API with per-install token | Functionally verified | `ServerTests` |
| Floating draggable orb (150 px, never takes focus; replaced the full-screen overlay that blocked other apps) | Verified on this PC | `docs/evidence/iris-desktop-corner.png`, `iris-orb.png` |
| Chat window: streaming answers, markdown/code, voice transcript, approvals | Verified (capture) | `docs/evidence/iris-chat.png` (answer in 1.7 s) |
| Always on: start with Windows (HKCU Run), core + voice supervised and restarted | Verified: Run entry written; killed core came back in 3 s | `overlay/main.js` |
| Voice pipeline: VAD → Parakeet (EN) → wake → streaming answer → Piper, sentence by sentence | Functionally verified on file audio | end of speech → first audio 0.86–1.15 s; `docs/VOICE.md`; `tests/test_voice.py` |
| Voice: live microphone with a human speaker | Implemented, **not verified** | needs owner |
| Barge-in / echo handling | Implemented, not measured | no echo cancellation |
| Voice state on the orb (listening/thinking/speaking) | Implemented; heartbeat bug fixed (voice always read "not running" after 15 s) | `overlay/orb.js`, `VoiceHeartbeatTests` |
| Web answers: search, news, weather, sources in chat, "Let me check." in voice | Functionally verified live | `tests/test_web.py` (17 offline tests); live: IPL winner, UK PM (2026 sources), Delhi/Mumbai/Bengaluru weather, ISRO headlines, follow-ups "how old is he" / "and in Mumbai?"; voice first words 2–4 s after the question; `docs/evidence/iris-web-answer.png` |
| Personal memory: learned facts, used in answers, list/correct/forget, secrets refused, owner-only reads | Functionally verified | `tests/test_profile_screen.py`; live model: 7 facts learned from 2 messages, "moved to Bengaluru" replaced Chennai, study plan used name + course + exam date, weather used the learned city |
| Screen reading on request (window OCR) | Functionally verified on a test window | capture 15–40 ms + OCR 40–90 ms warm (about 0.55 s first time); voice answer about an error started in 2.3 s; untrusted source refused. **Not yet tried by the owner on real work** |
| Read-aloud of the screen (voice + chat, Stop reading) | Functionally verified on test windows | menus, sidebar, title and status bar dropped from an article window; code keeps line breaks; first words sent 0.2–0.8 s after the request; Piper makes speech about 21x faster than real time. **Not yet heard by the owner on a real page** |
| Desktop agent (plans, hands, guardian per step) | Functionally verified in test windows | Throwaway Chrome profile: Google search typed in address bar (1.6 s), Amazon search, 3/3 YouTube plays (~2.5 s), model-planned "start looking for cheap flights to goa" (3.2 s); own tkinter window: type + Enter, AI-written poem typed; window titled WhatsApp: stopped before Enter and asked for approval. 15 unit tests on a fake desktop (approval, stop mid-typing, password refusal, untrusted source, emergency stop). **Not yet used by the owner on their own apps** |
| "Stop" while Iris talks (keyword spotter + echo timing filter) | Simulated + unit-tested | 22/24 caught at 10% echo, 17/24 at 25%, 0 false stops in ~2 min of Iris speech (synthetic voices, not a real room); "okay, stop"-style phrases from the owner's log all recognised. **Not yet tried by the owner** |
| Whole-page reading through accessibility (read-aloud + page questions) | Functionally verified on a test page in Chrome | full 9-paragraph article incl. below the fold, no menu/sidebar/footer, 0.7 s; "read from here" = visible OCR; summary used the whole article. **Not yet tried by the owner on a real site** |
| Gemini Live (primary tier) | Not started (needs owner API key + zero-cost check) | |
| Gmail / Calendar / Drive / Sheets / YouTube / vidIQ / GitHub | Not started (needs owner OAuth) | |
| Visible AI cursor, UI Automation, OCR | Not started | |
| Discipline protocol, cloud node, mobile PWA | Not started | |

## Next actions (in order)
1. Voice: owner live-mic test (`launch.ps1 -Voice`), barge-in measurement, median/p95 latency over 20+ turns; reply in the language asked (KNOWN_ISSUES #9); Gemini Live check.
3. CONTROL: pywinauto/UIA for in-app steps + visible cursor overlay + per-step verification.
4. Gmail/Calendar read-only connectors (needs owner OAuth consent; nothing is connected now).
5. Overlay: multi-monitor, DPI change test, focus-steal test (AT-03 remainder).
