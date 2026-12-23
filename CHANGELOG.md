# Changelog

All notable changes to Iris. Versions follow [semantic versioning](https://semver.org).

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
