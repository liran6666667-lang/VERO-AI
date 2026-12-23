"""Build crisp black/white app icons from the brand JPG (PNG + multi-size ICO)."""

import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "app" / "assets"
SRC = ASSETS / "logo-source.jpg"


def build():
    im = Image.open(SRC).convert("RGB")
    gray = im.convert("L").point(lambda v: 255 if v >= 128 else 0)
    bw = Image.merge("RGB", (gray, gray, gray))
    bw.save(ASSETS / "logo.png")
    bw.save(ASSETS / "vero.ico",
            sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("assets ok:", sorted(p.name for p in ASSETS.glob("logo*")))


if __name__ == "__main__":
    sys.exit(build())
