"""Download the speech models Iris needs into models/ (skips anything already present).

    python tools/setup_voice.py            # VAD + Parakeet (English STT) + Piper voices
    python tools/setup_voice.py --whisper  # also Whisper-small (multilingual / Hindi STT)

Sources: sherpa-onnx model releases on GitHub and the rhasspy/piper-voices repository on Hugging Face.
Licences: Silero VAD MIT, stop-word spotter (zipformer gigaspeech KWS 3.3M) Apache-2.0, Parakeet TDT 0.6B v2 CC-BY-4.0, Whisper MIT, Piper voices per model card
(en_GB-cori-medium CC BY 4.0, hi_IN-priyamvada-medium CC BY-NC-SA 4.0).
"""
from __future__ import annotations

import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"
SHERPA = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
PIPER = "https://huggingface.co/rhasspy/piper-voices/resolve/main/"

FILES = {  # target path -> url
    "asr/silero_vad.onnx": SHERPA + "silero_vad.onnx",
    "tts/en_GB-cori-medium.onnx": PIPER + "en/en_GB/cori/medium/en_GB-cori-medium.onnx",
    "tts/en_GB-cori-medium.onnx.json": PIPER + "en/en_GB/cori/medium/en_GB-cori-medium.onnx.json",
    "tts/hi_IN-priyamvada-medium.onnx": PIPER + "hi/hi_IN/priyamvada/medium/hi_IN-priyamvada-medium.onnx",
    "tts/hi_IN-priyamvada-medium.onnx.json": PIPER + "hi/hi_IN/priyamvada/medium/hi_IN-priyamvada-medium.onnx.json",
}
ARCHIVES = {  # extracted folder -> archive url
    "asr/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8": SHERPA + "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8.tar.bz2",
}
KWS = "https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/"
ARCHIVES["kws/sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01"] = \
    KWS + "sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01.tar.bz2"   # hears "stop" while Iris talks
WHISPER = {"asr/sherpa-onnx-whisper-small": SHERPA + "sherpa-onnx-whisper-small.tar.bz2"}


def fetch(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    print(f"  downloading {url}")
    with urllib.request.urlopen(url, timeout=60) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while chunk := r.read(1 << 20):
            f.write(chunk)
            done += len(chunk)
            if total:
                print(f"\r  {done * 100 // total:3d}%  {done >> 20} / {total >> 20} MB", end="", flush=True)
    print()
    if tmp.stat().st_size < 1024:
        tmp.unlink()
        raise RuntimeError(f"download too small, probably an error page: {url}")
    tmp.replace(dest)


def extract(url: str, target: Path) -> None:
    with tempfile.TemporaryDirectory() as td:
        arc = Path(td) / "model.tar.bz2"
        fetch(url, arc)
        with tarfile.open(arc) as t:
            t.extractall(target.parent, filter="data")   # 'data' filter: no absolute paths, links or devices


def main() -> int:
    archives = dict(ARCHIVES, **(WHISPER if "--whisper" in sys.argv else {}))
    for rel, url in FILES.items():
        p = MODELS / rel
        print(("ok      " if p.exists() else "missing ") + rel)
        if not p.exists():
            fetch(url, p)
    for rel, url in archives.items():
        p = MODELS / rel
        print(("ok      " if p.exists() else "missing ") + rel)
        if not p.exists():
            extract(url, p)
    print("Speech models ready in", MODELS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
