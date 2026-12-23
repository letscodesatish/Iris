# Third-party components and assets

| Component | Version | License | Use | Verified |
|---|---|---|---|---|
| Electron | 45.8.2 | MIT | overlay runtime (dev dependency, not redistributed yet) | `npm view electron license` 2026-12-22 |
| Ollama | pre-installed by owner | MIT | local inference server, HTTP only | not re-verified |
| qwen3:4b-instruct (Q4_K_M) | Ollama library, pulled 2026-12-22 | Apache-2.0 | default local model | `ollama show --license` 2026-12-22; weights not redistributed |
| gemma4:12b | pre-installed by owner | Gemma terms | no longer used by Iris | not redistributed |
| sherpa-onnx | 2.0.4 (pip) | Apache-2.0 | VAD + Whisper runtime | package metadata, not re-read |
| sherpa-onnx KWS zipformer gigaspeech 3.3M (int8) | sherpa-onnx kws-models release | Apache-2.0 (model README) | hears "stop" / "enough" while Iris talks | read |
| Silero VAD (onnx) | sherpa-onnx asr-models release | MIT | voice activity detection | not re-read |
| Whisper small (onnx export) | sherpa-onnx asr-models release | MIT (OpenAI Whisper) | optional speech recognition (Hindi) | not re-read |
| NVIDIA Parakeet TDT 0.6B v2 (int8 onnx) | sherpa-onnx asr-models release, downloaded 2026-12-22 | CC-BY-4.0 | default English speech recognition | model README in the download says `license: cc-by-4.0`; attribution required if redistributed |
| piper-tts | 1.9.2 (pip) | GPL-3.0 | TTS engine (separate process, not redistributed) | **check before any distribution** |
| Piper voices | see docs/VOICE.md table | per voice | TTS | model cards read 2026-12-22 |
| sounddevice, numpy, comtypes | pip | MIT / BSD / MIT | audio I/O, SAPI bridge | not re-read |
| Open-Meteo (weather + geocoding API) | free API, no key | data CC BY 4.0 | weather answers | attribution shown as the answer's source |
| Wikipedia (search + intro extracts) | MediaWiki API | text CC BY-SA 4.0 | web answers fallback | descriptive User-Agent as Wikimedia asks |
| Brave Search, DuckDuckGo (results pages) | web pages, no API key | site terms | web search | automated reading of results pages may not be allowed by their terms; personal low-volume use, see KNOWN_ISSUES |
| Google News (RSS feed) | public RSS | Google terms | headlines | feed meant for readers; titles + links only |
| Windows.Media.Ocr | built into Windows 11 (en-GB, en-US recognisers) | Windows component | screen reading | used through PowerShell, not redistributed |
| Segoe UI / Nirmala UI | Windows system fonts | Microsoft, system use | UI text | not bundled |

Assets: the iris core, the app/tray icon (`tools/make_icon.py` -> `overlay/assets/`) and all sounds are procedurally generated (original work).
No external images, audio samples or code were copied.

Reference repositories mentioned during planning were not inspected; nothing from them is used.
