"""Voice tests. Pure-logic tests run anywhere; audio tests need .venv-voice + models and are skipped otherwise."""
import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

try:
    from iris_voice.engine import split_wake
except Exception:  # numpy missing in the main interpreter
    split_wake = None


@unittest.skipIf(split_wake is None, "iris_voice deps not installed in this interpreter")
class WakeTests(unittest.TestCase):
    def test_wake_variants(self):
        for text, cmd in [("Iris, open notepad.", "open notepad"),
                          ("Hey Iris, what should I do today?", "what should I do today?"),
                          ("Eris, remember that upload day is Friday.", "remember that upload day is Friday"),
                          ("आइरिस, नोटपैड खोलो", "नोटपैड खोलो"),
                          ("अईरस आज मुझे क्या करना है?", "आज मुझे क्या करना है?"),
                          ("हे आई रेस आज मुजे क्या करना है", "आज मुजे क्या करना है"),
                          ("Alice, can you hear me?", "can you hear me?"),           # owner's real log
                          ("Iris. Iris. Iris, stop.", "stop"),
                          ("ok iris", "")]:
            self.assertEqual(split_wake(text), (True, cmd), text)

    def test_no_false_wake(self):
        for text in ["I think the thumbnail needs a brighter background.",
                     "The iris of the eye controls light.",        # name mid-sentence -> must not wake
                     "Irish coffee is strong.", "Iridescent colours look great.",
                     "Is what is today's date?", "Alicetown is far away.", "Airsoft is fun.",
                     "आदेश दो", "मुझे लगता है कि वीडियो थोड़ा लंबा है"]:
            self.assertFalse(split_wake(text)[0], text)

    def test_hallucination_loop_detected(self):
        from iris_voice.engine import _looping
        self.assertTrue(_looping("ॐ ॐ ॐ ॐ ॐ ॐ"))
        self.assertFalse(_looping("open open notepad"))


try:
    import sherpa_onnx  # noqa: F401  (only in .venv-voice)
    HAVE_SHERPA = True
except Exception:
    HAVE_SHERPA = False
MODELS_OK = HAVE_SHERPA and (ROOT / "models" / "asr" / "sherpa-onnx-whisper-small").exists() and \
    (ROOT / "data" / "voice_test" / "hi_wake_brief.wav").exists()


@unittest.skipUnless(split_wake and MODELS_OK, "speech models or test audio not present")
class SttTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from iris_voice.engine import Stt
        from iris_voice.__main__ import read_wav_16k
        cls.stt, cls.read = Stt(), staticmethod(read_wav_16k)

    def test_english_and_hindi_wake_and_command(self):
        from iris.cortex import parse
        cases = {"en_wake_open.wav": "app.launch", "en_wake_brief.wav": "briefing.show",
                 "en_wake_remember.wav": "memory.write", "en_stop.wav": "control.stop",
                 "hi_wake_brief.wav": "briefing.show"}
        cases.update({k.replace("en_", "en2_"): v for k, v in cases.items() if k.startswith("en_")})  # second voice
        for f, action in cases.items():
            tr = self.stt.transcribe(self.read(str(ROOT / "data" / "voice_test" / f)))
            woke, cmd = split_wake(tr.text)
            self.assertTrue(woke, f"{f}: {tr.text}")
            self.assertEqual(parse(cmd).action, action, f"{f}: {tr.text!r} -> {cmd!r}")
        for f in ("en_nowake.wav", "en2_nowake.wav", "hi_nowake.wav"):
            tr = self.stt.transcribe(self.read(str(ROOT / "data" / "voice_test" / f)))
            self.assertFalse(split_wake(tr.text)[0], f"{f}: {tr.text}")


PARAKEET_OK = HAVE_SHERPA and (ROOT / "models" / "asr" / "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8" / "encoder.int8.onnx").exists()


@unittest.skipUnless(split_wake and PARAKEET_OK, "Parakeet model not present")
class ParakeetTests(unittest.TestCase):
    """Default English recogniser: every English clip must wake (or not) and parse correctly."""
    def test_english_clips(self):
        from iris.cortex import parse
        from iris_voice.__main__ import read_wav_16k
        from iris_voice.engine import ParakeetStt
        stt = ParakeetStt()
        cases = {"wake_open": "app.launch", "wake_brief": "briefing.show", "wake_remember": "memory.write", "stop": "control.stop"}
        for prefix in ("en_", "en2_"):
            for name, action in cases.items():
                tr = stt.transcribe(read_wav_16k(str(ROOT / "data" / "voice_test" / f"{prefix}{name}.wav")))
                woke, cmd = split_wake(tr.text)
                self.assertTrue(woke, tr.text)
                self.assertEqual(parse(cmd).action, action, tr.text)
            tr = stt.transcribe(read_wav_16k(str(ROOT / "data" / "voice_test" / f"{prefix}nowake.wav")))
            self.assertFalse(split_wake(tr.text)[0], tr.text)


class SpeechTextTests(unittest.TestCase):
    def test_sentences_and_cleanup(self):
        try:
            from iris_voice.engine import clean_for_speech, sentences_from
        except Exception:
            self.skipTest("voice deps not installed")
        out = list(sentences_from(list("Canberra is the capital. It has 390,000 people! Want more?")))
        self.assertEqual(out, ["Canberra is the capital.", "It has 390,000 people!", "Want more?"])
        self.assertEqual(clean_for_speech("**Hi** 😊 see https://x.y/z"), "Hi see a link")


if __name__ == "__main__":
    unittest.main()
