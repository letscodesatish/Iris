# Changelog

All notable changes to Iris. Versions follow [semantic versioning](https://semver.org).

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
