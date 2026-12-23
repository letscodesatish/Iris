"""Render the Iris app icon (PNG set + multi-size .ico) procedurally. Same design as the overlay canvas.
Run with any Python that has numpy:  .venv-voice\\Scripts\\python.exe tools\\make_icon.py"""
import struct
import zlib
from pathlib import Path

import numpy as np

OUT = Path(__file__).resolve().parent.parent / "overlay" / "assets"
SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256]
SS = 4  # supersampling factor


def hsl_to_rgb(h, s, l):
    h = (h % 360) / 360.0
    def f(n):
        k = (n + h * 12) % 12
        a = s * np.minimum(l, 1 - l)
        return l - a * np.clip(np.minimum(k - 3, 9 - k), -1, 1)
    return np.stack([f(0), f(8), f(4)], -1)


def render(size: int) -> np.ndarray:
    n = size * SS
    y, x = np.mgrid[0:n, 0:n].astype(np.float64)
    x = (x + 0.5) / n * 2 - 1
    y = (y + 0.5) / n * 2 - 1
    r, th = np.hypot(x, y), np.arctan2(y, x)
    small = size <= 32
    R, pr = 0.80, (0.30 if small else 0.27)          # iris and pupil radius (unit circle = icon edge)
    rgb = np.zeros((n, n, 3)); a = np.zeros((n, n))

    # housing disc
    disc = r <= 0.985
    rgb[disc] = [0.045, 0.052, 0.085]; a[disc] = 1.0
    rim = (r > 0.94) & disc
    rgb[rim] = [0.13, 0.14, 0.22]

    # iris fibres
    rng = np.random.default_rng(20261222)
    nf = 90 if small else 156
    ang = np.linspace(0, 2 * np.pi, nf, endpoint=False) + rng.uniform(-0.02, 0.02, nf)
    lens, lum = rng.uniform(0.72, 1.0, nf), rng.uniform(0.45, 1.0, nf)
    inten = np.zeros((n, n))
    iris = (r > pr) & (r < R)
    width = (2.2 if small else 1.1) / n * 2
    for af, lf, lu in zip(ang, lens, lum):
        d = np.angle(np.exp(1j * (th - af))) * r            # arc distance to the fibre line
        reach = pr + (R - pr) * lf
        m = iris & (r < reach)
        inten[m] = np.maximum(inten[m], lu * np.exp(-(d[m] / width) ** 2))
    hue = 232 + 50 * np.sin(th) + 16 * np.sin(3 * th)
    base = hsl_to_rgb(np.full_like(r, 235.0), 0.45, 0.13)
    fib = hsl_to_rgb(hue, 0.85, 0.42 + 0.22 * inten)
    k = np.clip(0.30 + 0.85 * inten, 0, 1)[..., None]
    col = base * (1 - k) + fib * k
    # limbal darkening toward the iris edge
    limb = np.clip((r - R * 0.78) / (R * 0.22), 0, 1)[..., None]
    col = col * (1 - 0.85 * limb ** 1.5)
    rgb[iris] = col[iris]

    # pupil + catchlight
    rgb[r <= pr] = [0.008, 0.008, 0.03]
    cx, cy = -pr * 0.42, -pr * 0.48
    ell = ((x - cx) / (pr * 0.32)) ** 2 + ((y - cy) / (pr * 0.22)) ** 2 <= 1
    rgb[ell] = rgb[ell] * 0.3 + 0.7

    # supersample down
    img = np.concatenate([rgb, a[..., None]], -1).reshape(size, SS, size, SS, 4)
    rgb_p = (img[..., :3] * img[..., 3:4]).mean((1, 3))
    alpha = img[..., 3].mean((1, 3))
    out = np.zeros((size, size, 4))
    nz = alpha > 0
    out[nz, :3] = rgb_p[nz] / alpha[nz, None]
    out[..., 3] = alpha
    return (np.clip(out, 0, 1) * 255 + 0.5).astype(np.uint8)


def png(img: np.ndarray) -> bytes:
    h, w = img.shape[:2]
    raw = b"".join(b"\x00" + img[i].tobytes() for i in range(h))
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    pngs = {}
    for s in SIZES:
        pngs[s] = png(render(s))
        (OUT / f"iris-{s}.png").write_bytes(pngs[s])
    (OUT / "iris.png").write_bytes(pngs[256])
    # .ico with embedded PNGs (supported since Windows Vista)
    ico_sizes = [16, 20, 24, 32, 40, 48, 64, 256]
    header = struct.pack("<HHH", 0, 1, len(ico_sizes))
    offset = 6 + 16 * len(ico_sizes)
    entries, blobs = b"", b""
    for s in ico_sizes:
        d = pngs[s]
        entries += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(d), offset)
        blobs += d
        offset += len(d)
    (OUT / "iris.ico").write_bytes(header + entries + blobs)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
