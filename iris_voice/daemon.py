"""Voice daemon: mic -> VAD -> Whisper -> wake/follow-up -> core /command -> Piper, with barge-in.

Echo handling: there is no acoustic echo canceller yet. While Iris speaks we (a) keep transcribing
the last couple of seconds of mic audio and stop on a stop word ("stop", "enough", "bas", "ruko"…)
that Iris didn't just say herself, (b) still stop on sustained, louder-than-playback speech, and
(c) drop transcripts that mostly repeat what Iris just said. A headset avoids the problem entirely.
"""
from __future__ import annotations

import difflib
import json
import queue
import threading
import time
import urllib.request
from pathlib import Path

import numpy as np

from .engine import (ROOT, SR, StopSpotter, Tts, Vad, echo_sounds_like, heard_stop_over_playback, make_stt,
                     sentences_from, split_wake, stop_request)

DATA = ROOT / "data"
METRICS = DATA / "voice_metrics.jsonl"
QUIET_MODES = {"Quiet", "Do Not Disturb", "Recording", "Meeting", "Privacy"}
FOLLOW_UP_S = 10.0         # after Iris speaks, the next utterance needs no wake phrase
PUSH_TO_TALK_S = 8.0       # after Ctrl+Alt+I, the next sentence is taken without the wake word
MIC_STALL_S = 10.0         # no audio for this long (e.g. after sleep) -> exit; the overlay restarts us
BARGE_IN_MS = 250          # sustained speech needed to interrupt playback
STOP_WINDOW_S = 2.0        # while Iris talks: transcribe this much recent mic audio…
STOP_EVERY_S = 1.0         # …this often, looking for "stop" / "bas" / "ruko" (works best on a headset)


class Core:
    def __init__(self):
        cfg = json.loads((DATA / "config.json").read_text(encoding="utf-8"))
        self.base = f"http://127.0.0.1:{cfg.get('SERVER_PORT', 47821)}"

    def _req(self, method, path, body=None, timeout=70):
        tok = (DATA / "token").read_text(encoding="utf-8").strip()
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(self.base + path, data=data, method=method,
                                   headers={"X-Iris-Token": tok, "Content-Type": "application/json"})
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return json.load(resp)

    def command(self, text):
        return self._req("POST", "/command", {"text": text, "source": "owner.voice"})

    def ask_stream(self, text, done: dict):
        """Yield answer text as it is generated; fills `done` with the final reply. Closing the
        generator early (barge-in) closes the connection, which cancels generation in the core."""
        tok = (DATA / "token").read_text(encoding="utf-8").strip()
        r = urllib.request.Request(self.base + "/command", method="POST",
                                   data=json.dumps({"text": text, "source": "owner.voice", "stream": True}).encode(),
                                   headers={"X-Iris-Token": tok, "Content-Type": "application/json"})
        with urllib.request.urlopen(r, timeout=90) as resp:
            for line in resp:
                if not line.strip():
                    continue
                d = json.loads(line)
                if "delta" in d:
                    yield d["delta"]
                elif d.get("status") == "searching":
                    yield "Let me check. "           # spoken only; the chat shows the real answer
                elif d.get("status") == "looking":
                    yield "Let me look. "
                elif d.get("status") == "working":
                    yield "On it. "               # a desktop task has started; the outcome follows
                elif d.get("done"):
                    done.update(d)

    def stop(self):
        return self._req("POST", "/stop", {}, timeout=3)

    def voice_state(self, state, **extra) -> bool:
        try:
            self._req("POST", "/voice", {"state": state, **extra}, timeout=2)
            return True
        except Exception:
            return False

    def presence(self):
        try:
            return self._req("GET", "/state", timeout=2).get("presence", "Normal")
        except Exception:
            return "Normal"


def log_metric(**m):
    DATA.mkdir(exist_ok=True)
    with METRICS.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": time.time(), **m}, ensure_ascii=False) + "\n")


class VoiceLoop:
    def __init__(self):
        print("loading VAD/STT/TTS…", flush=True)
        t0 = time.perf_counter()
        cfg = json.loads((DATA / "config.json").read_text(encoding="utf-8"))
        self.vad = Vad(min_silence_s=0.7)
        self.barge_vad = Vad(min_silence_s=0.3, threshold=0.6)
        self.stt, self.stt_name = make_stt(cfg.get("STT_ENGINE", "parakeet"))
        self.tts = Tts()
        self.core = Core()
        self.audio_q: queue.Queue[np.ndarray] = queue.Queue(maxsize=400)
        self.last_spoken = ""
        self.follow_until = 0.0
        self.playback_rms = 0.0
        self.cancel = threading.Event()      # "stop" said while Iris was still thinking: drop that answer
        self._stt_lock = threading.Lock()
        self._stop_buf = np.zeros(0, dtype=np.float32)
        self._stop_last = 0.0
        self._stop_busy = threading.Event()
        try:
            self.spotter = StopSpotter(DATA / "tmp")
        except Exception as e:                    # keyword spotting is a bonus: never block voice over it
            print(f"stop-word spotter unavailable: {e}", flush=True)
            self.spotter = None
        # Warm-up: the first ONNX inference is slow (measured +500 ms TTS on the first reply), so pay it now.
        self.tts.synth("Ready.")
        self.stt.transcribe(np.zeros(SR, dtype=np.float32))
        print(f"voice ready in {time.perf_counter() - t0:.1f}s ({self.stt_name})", flush=True)

    # mic callback: never block; drop audio if the consumer falls behind (bounded queue)
    def _on_audio(self, indata, frames, t, status):
        try:
            self.audio_q.put_nowait(indata[:, 0].copy())
        except queue.Full:
            pass

    def _commands(self):
        """Push-to-talk from the app (Ctrl+Alt+I / tray): a 'listen' line on stdin opens the mic for one
        sentence without the wake word, with a short chime so you know Iris is listening."""
        import sys
        for line in sys.stdin:
            cmd = line.strip()
            if cmd == "listen":
                if self.tts.playing.is_set():
                    self.tts.interrupt()
                self.follow_until = time.time() + PUSH_TO_TALK_S
                self.core.voice_state("listening", heard="")
                self._chime()
            elif cmd == "hush":                   # the chat's "Stop reading" button
                self.interrupt_speech()
            elif cmd.startswith("say "):          # read-aloud asked for in the chat: speak it here
                try:
                    text = json.loads(cmd[4:]).get("text", "")
                except ValueError:
                    continue
                if self.tts.playing.is_set():
                    self.tts.interrupt()
                    time.sleep(0.15)
                self.cancel.clear()
                threading.Thread(target=self._say, args=(text,), daemon=True).start()

    def _say(self, text: str):
        if self.core.presence() in QUIET_MODES:
            return
        self.core.voice_state("speaking")
        res = self.tts.speak_stream(sentences_from(iter([text])))
        self.last_spoken = res["spoken"]
        self.core.voice_state("listening")
        log_metric(kind="read_aloud", chars=len(text), interrupted=res["interrupted"], tts_first_ms=res["first_audio_ms"])

    def _chime(self):
        import sounddevice as sd
        sr = 22050
        t = np.arange(int(sr * 0.11)) / sr
        env = np.minimum(1, t / 0.01) * np.exp(-t * 18)
        tone = np.concatenate([np.sin(2 * np.pi * 880 * t) * env, np.sin(2 * np.pi * 1320 * t) * env]) * 0.18
        sd.play((tone * 32767).astype(np.int16), sr)

    def run(self):
        import sounddevice as sd
        import sys
        if sys.stdin and not sys.stdin.isatty():
            threading.Thread(target=self._commands, daemon=True).start()
        self.core.voice_state("listening", tier="local", stt=self.stt_name, tts=self.tts.tier)
        with sd.InputStream(samplerate=SR, channels=1, dtype="float32", blocksize=512, callback=self._on_audio):
            print("listening — say 'Iris, …'  (Ctrl+C to quit)", flush=True)
            last_beat = 0.0
            missed = 0
            speech_started = None
            last_audio = time.time()
            while True:
                try:
                    chunk = self.audio_q.get(timeout=1)
                except queue.Empty:
                    chunk = None
                now = time.time()
                if now - last_beat > 5:
                    ok = self.core.voice_state("speaking" if self.tts.playing.is_set() else "listening")
                    missed = 0 if ok else missed + 1
                    last_beat = now
                    if missed >= 3:   # core gone (overlay quit): release the microphone
                        print("core unreachable for 15 s - closing microphone", flush=True)
                        return
                if chunk is None:
                    if now - last_audio > MIC_STALL_S:
                        print("microphone delivered no audio for 10 s - exiting so the overlay restarts voice", flush=True)
                        return
                    continue
                last_audio = now
                if self.tts.playing.is_set():
                    self._barge_in_check(chunk)
                    self._spot_stop(chunk)
                    self._stop_word_check(chunk)
                    continue
                if len(self._stop_buf):
                    self._stop_buf = np.zeros(0, dtype=np.float32)
                    self.spotter and self.spotter.reset()
                if speech_started is None and self.vad.speaking():
                    speech_started = time.perf_counter()
                for seg in self.vad.feed(chunk):
                    end_of_turn = time.perf_counter()
                    speech_started = None
                    threading.Thread(target=self._handle, args=(seg, end_of_turn), daemon=True).start()

    def _barge_in_check(self, chunk):
        # Owner speech must be clearly louder than the leaked playback to count.
        rms = float(np.sqrt(np.mean(chunk ** 2)) + 1e-9)
        self.playback_rms = 0.95 * self.playback_rms + 0.05 * rms
        self.barge_vad.feed(chunk)
        if self.barge_vad.speaking() and rms > max(0.02, 2.0 * self.playback_rms):
            if not hasattr(self, "_barge_t0"):
                self._barge_t0 = time.perf_counter()
            elif (time.perf_counter() - self._barge_t0) * 1000 >= BARGE_IN_MS:
                t = time.perf_counter()
                self.tts.interrupt()
                while self.tts.playing.is_set() and time.perf_counter() - t < 1:
                    time.sleep(0.005)
                log_metric(kind="barge_in", detect_to_silence_ms=round((time.perf_counter() - t) * 1000),
                           onset_to_silence_ms=round((time.perf_counter() - self._barge_t0) * 1000))
                del self._barge_t0
                self.follow_until = time.time() + FOLLOW_UP_S
        elif hasattr(self, "_barge_t0"):
            del self._barge_t0

    def _spot_stop(self, chunk):
        """Keyword spotter: hears "stop" / "enough" even over Iris's own voice. A hit that lines up with a
        similar-sounding word Iris was saying at that moment ("stock", "step", "tough") is her own echo."""
        if not self.spotter or not self.spotter.ready:
            return
        hit = self.spotter.feed(chunk)
        if not hit:
            return
        near = self.tts.words_near(time.perf_counter() - 0.25)
        if echo_sounds_like(hit, near):
            log_metric(kind="stop_word_ignored", keyword=hit, near=" ".join(near))
            return
        self.interrupt_speech()
        self.spotter.reset()
        print(f"[stop over playback] spotted {hit}", flush=True)
        log_metric(kind="stop_word", keyword=hit, by="spotter")

    def _tell_core_stop(self):
        try:
            self.core.command("stop")
        except Exception:                         # core restarting: nothing to cancel then
            pass

    def _stop_word_check(self, chunk):
        """Listen for "stop" while Iris is talking: every STOP_EVERY_S transcribe the last STOP_WINDOW_S of
        mic audio (in the background, one at a time) and interrupt on a stop word Iris didn't just say."""
        self._stop_buf = np.concatenate([self._stop_buf, chunk])[-int(SR * STOP_WINDOW_S):]
        now = time.perf_counter()
        if (now - self._stop_last < STOP_EVERY_S or self._stop_busy.is_set()
                or len(self._stop_buf) < SR * 0.5 or float(np.sqrt(np.mean(self._stop_buf ** 2))) < 0.004):
            return
        self._stop_last = now
        self._stop_busy.set()
        audio, recent = self._stop_buf.copy(), self.tts.recent()
        threading.Thread(target=self._stop_word_scan, args=(audio, recent, now), daemon=True).start()

    def _stop_word_scan(self, audio, recent, t0):
        try:
            with self._stt_lock:
                text = self.stt.transcribe(audio).text
            if self.tts.playing.is_set() and heard_stop_over_playback(text, recent):
                self.interrupt_speech()
                self._stop_buf = np.zeros(0, dtype=np.float32)
                print(f"[stop over playback] {text}", flush=True)
                log_metric(kind="stop_word", heard=text, detect_ms=round((time.perf_counter() - t0) * 1000))
        except Exception as e:                    # never let the listener die over one bad window
            print(f"stop-word check failed: {e}", flush=True)
        finally:
            self._stop_busy.clear()

    def interrupt_speech(self):
        self.cancel.set()
        self.tts.interrupt()
        # also stop a desktop task Iris may be doing (the core treats a plain "stop" as stop-talking/stop-task)
        threading.Thread(target=self._tell_core_stop, daemon=True).start()
        self.follow_until = time.time() + FOLLOW_UP_S   # "stop… now tell me X" needs no wake word

    def _handle(self, seg: np.ndarray, end_of_turn: float):
        with self._stt_lock:
            tr = self.stt.transcribe(seg)
        if not tr.text:
            return
        # Self-trigger guard: ignore our own voice picked up by the mic.
        if self.last_spoken and difflib.SequenceMatcher(None, tr.text.lower(), self.last_spoken.lower()).ratio() > 0.6:
            log_metric(kind="echo_dropped", text=tr.text)
            return
        woke, cmd = split_wake(tr.text)
        in_follow = time.time() < self.follow_until
        print(f"[{tr.lang or '?'} {tr.ms}ms] {tr.text}  wake={woke} follow={in_follow}", flush=True)
        if not (woke or in_follow):
            return
        cmd = cmd if woke else tr.text.strip()
        is_stop, rest = stop_request(cmd)
        if is_stop:                               # "okay, stop" / "Iris, bas": go quiet, never ask the core
            self.interrupt_speech()
            log_metric(kind="stop_word", heard=tr.text, after_speech=True)
            if not rest:
                self.core.voice_state("listening", heard=cmd)
                return
            cmd = rest                            # "stop. repeat that in Hindi" -> do the rest
        self.cancel.clear()
        if not cmd:
            self._speak(iter(["Yes?"]), end_of_turn, tr, stage={})
            return
        self.core.voice_state("thinking", heard=cmd)
        t_cmd = time.perf_counter()
        done: dict = {}
        try:
            stream = self.core.ask_stream(cmd, done)
            first = next(stream, None)            # blocks until the first token or the final reply
        except Exception as e:
            stream, first = iter(()), None
            done = {"ok": False, "text": f"I couldn't reach my core. {e}"}
        stage = {"core_first_ms": round((time.perf_counter() - t_cmd) * 1000)}
        if first is None:                         # fast-path command: whole reply arrived as `done`
            stage.update(route=done.get("route"), action=done.get("action"))
            if done.get("action") == "control.stop":
                log_metric(kind="turn", heard=cmd, stt_ms=tr.ms, **stage)
                return
            self._speak(iter([done.get("text", "")]), end_of_turn, tr, stage)
            return

        def deltas():
            yield first
            for d in stream:
                if self.cancel.is_set():
                    return
                yield d
        gen = sentences_from(deltas())
        try:
            self._speak(gen, end_of_turn, tr, {**stage, "route": "deep", "action": "reason.local"})
        finally:
            gen.close()
            stream.close()                        # if interrupted, this cancels generation in the core

    def _speak(self, sentences, end_of_turn, tr, stage):
        if self.cancel.is_set():                  # told to stop while this answer was being prepared
            return
        presence = self.core.presence()
        if presence in QUIET_MODES:
            for _ in sentences:
                pass
            log_metric(kind="turn_silent", presence=presence, stt_ms=tr.ms, **stage)
            return
        first = {}
        self.core.voice_state("speaking")
        res = self.tts.speak_stream(sentences, on_first_audio=lambda ms: first.setdefault(
            "eot_to_first_audio_ms", round((time.perf_counter() - end_of_turn) * 1000)))
        self.last_spoken = res["spoken"]
        self.follow_until = time.time() + FOLLOW_UP_S
        self.core.voice_state("listening")
        log_metric(kind="turn", lang=tr.lang, audio_s=tr.audio_s, stt_ms=tr.ms, stt=self.stt_name,
                   tts_first_ms=res["first_audio_ms"], interrupted=res["interrupted"], voice=res["voice"],
                   **stage, **first)
