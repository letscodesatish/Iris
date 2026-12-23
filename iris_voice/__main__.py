"""python -m iris_voice listen | say "text" | transcribe [--whisper] file.wav | simulate file.wav | audition"""
import sys
import time
import wave
from pathlib import Path

import numpy as np


def read_wav_16k(path: str) -> np.ndarray:
    with wave.open(path, "rb") as w:
        sr, ch, n = w.getframerate(), w.getnchannels(), w.getnframes()
        a = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32) / 32768
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    if sr != 16000:  # linear resample is adequate for speech recognition input
        a = np.interp(np.linspace(0, len(a), int(len(a) * 16000 / sr), endpoint=False), np.arange(len(a)), a)
    return a.astype(np.float32)


def write_wav(path: Path, audio: np.ndarray, sr: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes(audio.astype(np.int16).tobytes())


def main() -> int:
    a = sys.argv[1:]
    if not a:
        print(__doc__); return 0
    if a[0] == "listen":
        from .daemon import VoiceLoop
        try:
            VoiceLoop().run()
        except KeyboardInterrupt:
            pass
        return 0
    if a[0] == "simulate":
        # Same pipeline as a live mic turn, but audio comes from WAV files (for repeatable tests).
        from .daemon import VoiceLoop, METRICS
        loop = VoiceLoop()
        start = METRICS.stat().st_size if METRICS.exists() else 0
        for p in a[1:]:
            samples = np.concatenate([read_wav_16k(p), np.zeros(16000, np.float32)])  # 1 s trailing silence
            segs = []
            for i in range(0, len(samples), 512):
                segs += loop.vad.feed(samples[i:i + 512])
            segs += loop.vad.flush()
            for seg in segs:
                loop._handle(seg, time.perf_counter())
            loop.follow_until = 0  # each file is an independent turn
        if METRICS.exists():
            with METRICS.open(encoding="utf-8") as f:
                f.seek(start)
                print(f.read())
        return 0
    if a[0] == "say":
        from .engine import Tts
        print(Tts().speak(" ".join(a[1:])))
        return 0
    if a[0] == "transcribe":
        import json
        from .engine import ROOT, make_stt, split_wake
        cfg = json.loads((ROOT / "data" / "config.json").read_text(encoding="utf-8"))
        stt, name = make_stt("whisper" if "--whisper" in a else cfg.get("STT_ENGINE", "parakeet"))
        print("recogniser:", name)
        for p in [x for x in a[1:] if not x.startswith("--")]:
            tr = stt.transcribe(read_wav_16k(p))
            print(f"{p}: [{tr.lang}] {tr.ms} ms for {tr.audio_s}s audio | {tr.text} | wake={split_wake(tr.text)}")
        return 0
    if a[0] == "audition":
        from .engine import Tts, MODELS
        from piper import PiperVoice
        out = Path(__file__).resolve().parent.parent / "docs" / "evidence" / "voice"
        lines = {
            "en": "Good afternoon. Your sponsor draft is ready for review, and the thumbnail is still pending. "
                  "Shall I open the editing project?",
            "hi": "नमस्ते। आज तीन बजे से काम शुरू है। पहले स्क्रिप्ट पूरी कीजिए, फिर रिकॉर्डिंग।",
            "hinglish": "Bhai, sponsor ka deadline Friday hai. Aaj editing ka pehla draft khatam kar lo.",
            "tech": "The RTX 3050 runs Qwen three, four B instruct, at about forty two tokens per second on Ollama.",
        }
        for f in sorted((MODELS / "tts").glob("*.onnx")):
            v = PiperVoice.load(str(f)); name = f.stem
            for key, text in lines.items():
                if name.startswith("hi_IN") != (key == "hi"):
                    if not (name.startswith("hi_IN") and key == "hinglish"):
                        continue
                t0 = time.perf_counter()
                audio = np.concatenate([c.audio_int16_array for c in v.synthesize(text)])
                ms = round((time.perf_counter() - t0) * 1000)
                sr = int(v.config.sample_rate)
                p = out / f"{name}__{key}.wav"
                write_wav(p, audio, sr)
                print(f"{p.name}: synth {ms} ms for {len(audio) / sr:.1f}s audio (RTF {ms / 1000 / (len(audio) / sr):.2f})")
        return 0
    print(__doc__); return 2


if __name__ == "__main__":
    sys.exit(main())
