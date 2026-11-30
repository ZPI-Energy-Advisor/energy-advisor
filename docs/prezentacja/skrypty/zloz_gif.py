"""Składa klatki z gif_doby.mjs w zapętlony GIF (python zloz_gif.py [ms_na_klatke] [szerokosc] [od] [do])."""
import os
import sys
from pathlib import Path

from PIL import Image

OUT = Path(os.environ.get("ZRZUTY_DIR") or Path.home() / "Pictures" / "ZPI_prezentacja_zrzuty" / "zrzuty")
FRAMES = OUT / "klatki"

duration = int(sys.argv[1]) if len(sys.argv) > 1 else 150
width = int(sys.argv[2]) if len(sys.argv) > 2 else 1200
first = int(sys.argv[3]) if len(sys.argv) > 3 else 0
last = int(sys.argv[4]) if len(sys.argv) > 4 else 10_000

paths = sorted(FRAMES.glob("klatka_*.png"))[first:last + 1]
if not paths:
    raise SystemExit("Brak klatek w " + str(FRAMES))
base = Image.open(paths[0])
height = round(base.height * width / base.width)
images = []
for path in paths:
    image = Image.open(path).convert("RGB").resize((width, height), Image.LANCZOS)
    images.append(image.quantize(colors=255, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE))
name = f"slajd8_doba_{duration}ms" + ("" if first == 0 and last >= 10_000 else f"_klatki_{first}-{first + len(paths) - 1}")
target = OUT / f"{name}.gif"
images[0].save(target, save_all=True, append_images=images[1:], duration=duration, loop=0, optimize=True, disposal=2)
print(f"{target} ({len(images)} klatek, {len(images) * duration / 1000:.1f} s, {target.stat().st_size / 1e6:.1f} MB)")
