"""Draw Iris' app icon (iris/assets/iris.ico): the dashboard mark on a dark tile.
Run: python scripts/make_icon.py"""

from pathlib import Path

from PIL import Image, ImageDraw

S = 1024  # draw large, downsample for crisp edges
TILE = (20, 22, 27, 255)       # ~ --bg-1
EDGE = (255, 255, 255, 22)     # ~ --line
RING = (236, 238, 243, 255)    # ~ --fg-1
DOT = (143, 195, 230, 255)     # ~ --accent

img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
pad, r = 40, 220
d.rounded_rectangle((pad, pad, S - pad, S - pad), radius=r, fill=TILE, outline=EDGE, width=8)
c = S / 2
ring_r, ring_w, dot_r = 300, 64, 118
d.ellipse((c - ring_r, c - ring_r, c + ring_r, c + ring_r), outline=RING, width=ring_w)
d.ellipse((c - dot_r, c - dot_r, c + dot_r, c + dot_r), fill=DOT)

out = Path(__file__).resolve().parent.parent / "iris" / "assets"
out.mkdir(exist_ok=True)
sizes = [(16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48), (64, 64), (128, 128), (256, 256)]
img.resize((256, 256), Image.LANCZOS).save(out / "iris.ico", sizes=sizes)
img.resize((512, 512), Image.LANCZOS).save(out / "iris.png")
print("wrote", out / "iris.ico")
