"""Speech components: VAD, STT, wake phrase, TTS with interruptible playback."""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"
SR = 16000

# ---------------------------------------------------------------- VAD
class Vad:
    def __init__(self, min_silence_s: float = 0.6, threshold: float = 0.5):
        import sherpa_onnx
        cfg = sherpa_onnx.VadModelConfig()
        cfg.silero_vad.model = str(MODELS / "asr" / "silero_vad.onnx")
        cfg.silero_vad.threshold = threshold
        cfg.silero_vad.min_silence_duration = min_silence_s   # pause tolerance before end-of-turn
        cfg.silero_vad.min_speech_duration = 0.25
        cfg.silero_vad.max_speech_duration = 20
        cfg.sample_rate = SR
        cfg.num_threads = 1
        self.window = cfg.silero_vad.window_size
        self.v = sherpa_onnx.VoiceActivityDetector(cfg, buffer_size_in_seconds=40)
        self._buf = np.zeros(0, dtype=np.float32)

    def feed(self, samples: np.ndarray) -> list[np.ndarray]:
        """Feed float32 mono 16 kHz audio; return completed speech segments."""
        self._buf = np.concatenate([self._buf, samples])
        while len(self._buf) >= self.window:
            self.v.accept_waveform(self._buf[: self.window])
            self._buf = self._buf[self.window:]
        out = []
        while not self.v.empty():
            out.append(np.array(self.v.front.samples, dtype=np.float32))
            self.v.pop()
        return out

    def speaking(self) -> bool:
        return self.v.is_speech_detected()

    def flush(self) -> list[np.ndarray]:
        self.v.flush()
        out = []
        while not self.v.empty():
            out.append(np.array(self.v.front.samples, dtype=np.float32))
            self.v.pop()
        return out

# ---------------------------------------------------------------- STT
@dataclass
class Transcript:
    text: str
    lang: str
    ms: int
    audio_s: float


def _looping(text: str) -> bool:
    """True when one token repeats 5+ times in a row: Whisper's hallucination loop, never real speech here."""
    words = text.split()
    run = 1
    for a, b in zip(words, words[1:]):
        run = run + 1 if a == b else 1
        if run >= 5:
            return True
    return False


class Stt:
    def __init__(self, size: str = "small", threads: int = 4):
        self.size, self.threads = size, threads
        self.rec = self._make("")
        self._forced: dict[str, object] = {}      # per-language recognisers, built on first need

    def _make(self, language: str):
        import sherpa_onnx
        d = MODELS / "asr" / f"sherpa-onnx-whisper-{self.size}"
        return sherpa_onnx.OfflineRecognizer.from_whisper(
            encoder=str(d / f"{self.size}-encoder.int8.onnx"), decoder=str(d / f"{self.size}-decoder.int8.onnx"),
            tokens=str(d / f"{self.size}-tokens.txt"), language=language, task="transcribe",
            num_threads=self.threads, tail_paddings=-1)

    def _decode(self, rec, samples: np.ndarray):
        s = rec.create_stream()
        # Default cap is 6 tokens/s, which truncates Devanagari (measured: Hindi cut mid-sentence).
        s.set_option("max_tokens_per_second", "30")
        s.accept_waveform(SR, samples)
        rec.decode_stream(s)
        return s.result

    def transcribe(self, samples: np.ndarray, language: str = "") -> Transcript:
        t0 = time.perf_counter()
        lang = language
        if language:
            if language not in self._forced:
                self._forced[language] = self._make(language)
            r = self._decode(self._forced[language], samples)
        else:
            r = self._decode(self.rec, samples)
            lang = getattr(r, "lang", "") or ""
            # Short Hindi commands get detected as Tamil, Urdu etc. (measured). The owner speaks only
            # English and Hindi, so anything else is decoded again as Hindi.
            if lang.strip("<|>") not in ("en", "hi", ""):
                if "hi" not in self._forced:
                    self._forced["hi"] = self._make("hi")
                r, lang = self._decode(self._forced["hi"], samples), "hi"
        text = r.text.strip()
        if _looping(text):
            text = ""          # decoder hallucination ("ॐ ॐ ॐ …", measured on short Hindi clips): treat as silence
        return Transcript(text, lang.strip("<|>"), round((time.perf_counter() - t0) * 1000),
                          round(len(samples) / SR, 2))

class ParakeetStt:
    """NVIDIA Parakeet TDT 0.6B v2 (int8, sherpa-onnx): English-only and far more accurate than Whisper-small on
    short commands. Being English-only it never mis-detects the language (Whisper-small turned the owner's
    English into Hindi/Bengali/Urdu script on ~1 s phrases, measured in data/voice.log).
    Beam search with a hotword boost for the name "Iris" (score 1.5): wake detection on mispronounced test
    clips 9/14 -> 11/14; 2.0 started inventing extra "Iris" words, 1.5 added none on any test clip."""
    DIR = MODELS / "asr" / "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"
    HOTWORDS = "\u2581I r is :1.5\n\u2581I ri s :1.5\n"     # token pieces from tokens.txt

    def __init__(self, threads: int = 4):
        import sherpa_onnx
        d = self.DIR
        hot = ROOT / "data" / "hotwords.txt"
        hot.parent.mkdir(exist_ok=True)
        hot.write_text(self.HOTWORDS, encoding="utf-8")
        self.rec = sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=str(d / "encoder.int8.onnx"), decoder=str(d / "decoder.int8.onnx"),
            joiner=str(d / "joiner.int8.onnx"), tokens=str(d / "tokens.txt"),
            num_threads=threads, model_type="nemo_transducer",
            decoding_method="modified_beam_search", max_active_paths=4,
            hotwords_file=str(hot), hotwords_score=1.0)

    def transcribe(self, samples: np.ndarray, language: str = "") -> Transcript:
        t0 = time.perf_counter()
        # Short pad on both ends: transducers clip words that start or end exactly at the buffer edge.
        pad = np.zeros(int(0.25 * SR), dtype=np.float32)
        s = self.rec.create_stream()
        s.accept_waveform(SR, np.concatenate([pad, samples.astype(np.float32), pad]))
        self.rec.decode_stream(s)
        text = s.result.text.strip()
        return Transcript(text, "en", round((time.perf_counter() - t0) * 1000), round(len(samples) / SR, 2))


def make_stt(engine: str = "parakeet"):
    """Speech recogniser by config name; falls back to Whisper if the Parakeet files are missing."""
    if engine == "parakeet" and (ParakeetStt.DIR / "encoder.int8.onnx").exists():
        return ParakeetStt(), "parakeet-tdt-0.6b-v2"
    return Stt("small"), "whisper-small"


# ---------------------------------------------------------------- wake phrase (transcription-based)
# Whisper spells the name many ways; accept close variants, in Latin or Devanagari, optionally with hey/ok/hi.
_NAME = (
    # "Iris" plus the spellings speech recognisers produced for it in tests and in the owner's real log
    # ("Alice, can you hear me?"). Only ever matched at the very start of an utterance.
    r"(?:(?:iris|iriss|ires|eris|aris|ayris|airis|ayers|airs|ears|alice|iras|eye ?ris)(?![a-z])"
    # Devanagari: measured आईदिस, अएरेस, आईरेस, आई रेस, अईरिस्त, आई्रिस्ट, आईरस: vowel, optional glide, r/d, optional matra, s.
    r"|[अआऐए][इईएय]?्?\s?[रद][िीे]?स(?:्टं?|्त)?(?![\u0900-\u097F]))"
)
_WAKE = re.compile(
    r"^\s*(?:(?:hey|hi|ok|okay|hello|अरे|हे|रे)[\s,]+)?"
    + _NAME + r"(?:[\s,.!?:;।-]+" + _NAME + r")*"     # "Iris. Iris, stop" -> one wake
    + r"[\s,.!?:;।-]*", re.I)


def split_wake(text: str) -> tuple[bool, str]:
    m = _WAKE.match(text)
    if not m:
        return False, text.strip()
    return True, text[m.end():].strip().rstrip(".!")

# ---------------------------------------------------------------- TTS
_DEVANAGARI = re.compile(r"[\u0900-\u097F]")


class _SapiChunk:
    def __init__(self, a):
        self.audio_int16_array = a


class SapiVoice:
    """EMERGENCY tier: Windows SAPI5 (Zira/David, en-US) in-process via comtypes. Piper-compatible shape."""

    class config:  # noqa: N801  (mimic PiperVoice.config.sample_rate)
        sample_rate = 22050

    def __init__(self, prefer: str = "Zira"):
        import comtypes.client as cc
        self._cc = cc
        self.v = cc.CreateObject("SAPI.SpVoice")
        voices = self.v.GetVoices()
        for i in range(voices.Count):
            if prefer.lower() in voices.Item(i).GetDescription().lower():
                self.v.Voice = voices.Item(i)
                break
        self.name = "sapi:" + self.v.Voice.GetDescription().split(" - ")[0]

    def synthesize(self, text: str):
        ms = self._cc.CreateObject("SAPI.SpMemoryStream")
        fmt = self._cc.CreateObject("SAPI.SpAudioFormat")
        fmt.Type = 22  # SAFT22kHz16BitMono
        ms.Format = fmt
        self.v.AudioOutputStream = ms
        self.v.Speak(text)
        yield _SapiChunk(np.frombuffer(bytes(ms.GetData()), dtype=np.int16))


class Tts:
    """Piper voices, chosen by script. Playback is interruptible (barge-in)."""

    def __init__(self, en_voice: str = "en_GB-cori-medium", hi_voice: str = "hi_IN-priyamvada-medium"):
        from piper import PiperVoice
        self.voices = {}
        for key, name in (("en", en_voice), ("hi", hi_voice)):
            p = MODELS / "tts" / f"{name}.onnx"
            if p.exists():
                self.voices[key] = (name, PiperVoice.load(str(p)))
        if "en" not in self.voices:
            sapi = SapiVoice()
            self.voices["en"] = (sapi.name + " (emergency)", sapi)
        self.tier = "piper" if self.voices["en"][0] == en_voice else "piper-hi + sapi-en (emergency)"
        self._stop = threading.Event()
        self.playing = threading.Event()

    def pick(self, text: str):
        return self.voices.get("hi" if _DEVANAGARI.search(text) and "hi" in self.voices else "en")

    def synth(self, text: str) -> tuple[np.ndarray, int, str]:
        name, v = self.pick(text)
        chunks, sr = [], int(v.config.sample_rate)
        for ch in v.synthesize(text):
            chunks.append(ch.audio_int16_array)
        audio = np.concatenate(chunks) if chunks else np.zeros(0, np.int16)
        return audio, sr, name

    def speak(self, text: str, on_first_audio=None) -> dict:
        """Synthesize sentence by sentence and play; returns timing. Stops promptly on interrupt()."""
        import sounddevice as sd
        self._stop.clear()
        self.playing.set()
        t0 = time.perf_counter()
        first = None
        interrupted = False
        voice_name = ""
        try:
            for sentence in re.split(r"(?<=[.!?।])\s+", text.strip()):
                if not sentence or self._stop.is_set():
                    break
                audio, sr, voice_name = self.synth(sentence)
                if first is None:
                    first = round((time.perf_counter() - t0) * 1000)
                    on_first_audio and on_first_audio(first)
                # play in 50 ms blocks so an interrupt cuts audio within one block
                block = sr // 20
                with sd.OutputStream(samplerate=sr, channels=1, dtype="int16", blocksize=block) as out:
                    for i in range(0, len(audio), block):
                        if self._stop.is_set():
                            interrupted = True
                            break
                        out.write(audio[i:i + block].reshape(-1, 1))
                if interrupted:
                    break
        finally:
            self.playing.clear()
        return {"first_audio_ms": first, "total_ms": round((time.perf_counter() - t0) * 1000),
                "interrupted": interrupted or self._stop.is_set(), "voice": voice_name}

    def speak_stream(self, sentences, on_first_audio=None) -> dict:
        """Speak sentences as they arrive (e.g. from a streaming model answer). Stops promptly on interrupt()."""
        import sounddevice as sd
        self._stop.clear()
        self.playing.set()
        t0 = time.perf_counter()
        first, voice_name, spoken = None, "", []
        try:
            for sentence in sentences:
                if self._stop.is_set():
                    break
                sentence = clean_for_speech(sentence)
                if not sentence:
                    continue
                audio, sr, voice_name = self.synth(sentence)
                spoken.append(sentence)
                if first is None:
                    first = round((time.perf_counter() - t0) * 1000)
                    on_first_audio and on_first_audio(first)
                block = sr // 20
                with sd.OutputStream(samplerate=sr, channels=1, dtype="int16", blocksize=block) as out:
                    for i in range(0, len(audio), block):
                        if self._stop.is_set():
                            break
                        out.write(audio[i:i + block].reshape(-1, 1))
        finally:
            self.playing.clear()
        return {"first_audio_ms": first, "total_ms": round((time.perf_counter() - t0) * 1000),
                "interrupted": self._stop.is_set(), "voice": voice_name, "spoken": " ".join(spoken)}

    def interrupt(self) -> None:
        self._stop.set()


_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200d]")
_URL = re.compile(r"https?://\S+")


def clean_for_speech(text: str) -> str:
    """Remove what shouldn't be read aloud: code blocks, markdown symbols, emoji, raw URLs."""
    t = re.sub(r"```.*?```", " ", text, flags=re.S)
    t = _URL.sub("a link", t)
    t = _EMOJI.sub("", t)
    t = re.sub(r"[*_#`>|]+", "", t)
    t = re.sub(r"^\s*[-•]\s+", "", t, flags=re.M)
    return " ".join(t.split())


_BOUNDARY = re.compile(r"(.+?[.!?।])(?:\s+|$)|(.+?)\n+", re.S)


def sentences_from(deltas):
    """Group streamed text deltas into speakable sentences (first one as early as possible)."""
    buf = ""
    for d in deltas:
        buf += d
        while True:
            m = _BOUNDARY.match(buf)
            # only cut on a boundary that is followed by more text (else the sentence may continue)
            if not m or m.end() >= len(buf) and not buf.endswith(("\n", " ")):
                break
            piece = (m.group(1) or m.group(2) or "").strip()
            buf = buf[m.end():]
            if piece:
                yield piece
        if len(buf) > 220:          # very long clause: speak at the last comma to keep latency low
            cut = buf.rfind(", ")
            if cut > 40:
                yield buf[:cut + 1].strip()
                buf = buf[cut + 2:]
    if buf.strip():
        yield buf.strip()
