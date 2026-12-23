"""Iris VOICE module (local tier): Silero VAD + Whisper-small (sherpa-onnx) + Piper TTS.

Runs in .venv-voice (Python 3.10) because the main interpreter is 3.14 and Smart App Control
blocks ctranslate2 (faster-whisper). Talks to the core only through the authenticated loopback API.
"""
