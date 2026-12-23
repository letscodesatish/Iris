# Iris

A voice-first personal assistant for Windows that runs entirely on your own laptop (local AI, local speech, ₹0 running cost).

> **Version 0.2.0** adds a working command core: ask questions (local AI via Ollama) or give commands from the command line, `python -m iris cmd "..."`.

## Version history

| Version | What it adds |
|---|---|
| **0.2.0** | Command engine and local AI: intent routing, Ollama client with streaming, keep-alive and conversation history, allow-listed app launching with verification, loopback API with per-install token, command line, core tests. |
| **0.1.0** | Foundation: validated configuration, SQLite store with audit log, durable memory with corrections and history, task state machine with crash recovery, permission guardian with approvals, ₹0 spend cap and emergency stop. |

See [CHANGELOG.md](CHANGELOG.md) for details. The full README with install and usage instructions arrives with 1.0.0.
