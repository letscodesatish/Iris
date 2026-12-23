# VOICE (local tier): setup, measurements, limits

## Run
Iris starts with Windows and the microphone is on by default (Ctrl+Alt+M or the tray toggles it).
Say **"Iris, …"** (or "Hey Iris, …"). For 10 s after Iris answers, the next sentence needs no wake word.
Push to talk: Ctrl+Alt+I (or tray > Listen now) plays a chime; the next sentence within 8 s needs no wake word.
Say "Iris, stop" for the emergency stop. Logs: `data/voice.log`, metrics: `data/voice_metrics.jsonl`.
Without the mic: `.venv-voice\Scripts\python -m iris_voice simulate <wav…>` runs the identical pipeline on files.

## Stack (all local, INR 0)
| Stage | Component | Why |
|---|---|---|
| Voice activity / end of turn | Silero VAD via sherpa-onnx 2.0.4, 0.6 s silence = end of turn | small, CPU |
| Speech to text | **Parakeet TDT 0.6B v2 int8** via sherpa-onnx (English; default). Whisper-small (auto language) via `STT_ENGINE=whisper` | Whisper-small auto-detect wrecked short English phrases in real use (see D17). faster-whisper's ctranslate2 DLL is blocked by Smart App Control |
| Wake phrase | transcript-prefix match: "Iris" plus measured spellings ("Eris", आइरिस, आईरेस, अईरस …) | no custom keyword model for the name; anchored to utterance start |
| Text to speech | Piper 1.9.2: `en_GB-cori-medium` (English), `hi_IN-priyamvada-medium` (Devanagari) | about 20x faster than real time on CPU |
| Fallback TTS | Windows SAPI (Zira) via comtypes, labelled emergency | used automatically if no English Piper voice |

Separate interpreter `.venv-voice` (Python 3.10): the main Python is 3.14.

## Measured after the voice-first rework (2026-12-22, Parakeet + streaming, synthetic test audio)
| Turn | Speech recognition | First answer token | First TTS audio | End of speech → first audio |
|---|---|---|---|---|
| "Hey Iris, what is the capital of Japan?" (first turn, warmed) | 265 ms | 430 ms | 259 ms | **1150 ms** |
| "Iris, how are you?" | 177 ms | 189 ms | 453 ms | **855 ms** |

Add about 0.7 s: Iris waits for that much silence to know you finished. Single runs, SAPI voices, no room noise.

## Earlier measurements (Whisper-small, before streaming)
Test audio: Windows SAPI en-US (David) for English, Piper Priyamvada for Hindi. **Not a human voice, no room noise, no mic.**

| Turn | Whisper (Iris clips) | Core | First TTS audio | End-of-turn → first audio |
|---|---|---|---|---|
| EN "Hey Iris, what should I do today?" | 1324 ms | 54 ms | 90 ms | 1627 ms* |
| EN "Iris, remember that upload day is Friday" | 1396 ms | 17 ms | 112 ms | 1656 ms* |
| HI "आइरिस, आज मुझे क्या करना है?" | 2841 ms | 38 ms | 75 ms | 3217 ms* |
| EN "Iris, stop" | 877 ms | 4 ms | n/a | stop issued |

\* End-to-end, core and TTS columns were measured with the same commands under the previous wake word and not
re-run after the rename (re-running executes the commands on the live core). Whisper times are re-measured on the Iris clips.

Wake decisions: English 10/10 (SAPI Zira + David, 8 wake, 2 non-wake), Hindi 2/2 on the test clips but unreliable on wider synthetic trials (KNOWN_ISSUES 13). Single runs; no median/p95 yet.
Target from the brief: 0.5–1.5 s to first audio. English is just above it, Hindi well above it. Whisper on CPU is the bottleneck.

## Not verified
- **Live microphone use by a human**, accents, distance, room noise: needs the owner (see STATUS).
- **Barge-in** (interrupting Iris mid-sentence): implemented (VAD + loudness gate, 250 ms sustained speech, 50 ms playback blocks), **not measured**. No acoustic echo cancellation: on laptop speakers Iris may hear itself; transcripts that repeat its last reply are dropped. A headset is the reliable setup.
- Gemini Live (primary tier in the brief): not started; needs an API key from the owner and verification that the free tier has no charges.

## Voice auditions (pending owner choice)
`docs/evidence/voice/*.wav`: Cori (EN) and Priyamvada (HI), each reading the same English / Hindi / Hinglish / technical lines.
Hinglish in Latin script is read by the English voice; Hindi words come out anglicised. Neither local voice handles code-switching well.

| Voice | License | OK for monetised videos? |
|---|---|---|
| en_GB-cori-medium | CC BY 4.0 (NVIDIA Hi-Fi TTS dataset) | yes, with attribution |
| hi_IN-priyamvada-medium | CC BY-NC-SA 4.0 | **no** (non-commercial) |
| hi_IN-rohan-medium | IIT Madras IndicTTS licence, **not read** (download failed) | unknown; treat as no. Its samples are not published in this repository |
| SAPI Zira/David | Windows component | personal use on this PC |
