#!/usr/bin/python3
"""Generate Remarkable's flat SVG master and raster launcher icon."""

from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
SVG = ROOT / "data" / "media" / "remarkable.svg"
PNG_TARGETS = [ROOT / "data" / "media" / "remarkable.png",
               ROOT / "data" / "ui" / "remarkable.png"]
ICON_SIZES = (16, 32, 48, 64, 128, 256)
GREEN = "#39FF14"
BLACK = "#000000"

SVG_TEXT = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 128 128">
  <title>Remarkable</title>
  <circle cx="64" cy="64" r="60" fill="#39FF14"/>
  <path fill="#000000" fill-rule="evenodd" d="M34 100V28H65C84 28 94 38 94 53C94 65 87 73 76 77L99 100H77L58 79H52V100ZM52 43V64H63C72 64 77 60 77 53S72 43 63 43Z"/>
</svg>
"""


def raster(size=256, scale=4):
    factor = size * scale / 128
    point = lambda value: round(value * factor)
    image = Image.new("RGBA", (size * scale, size * scale), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((point(4), point(4), point(124), point(124)), fill=GREEN)
    # A geometric R matching the SVG silhouette, rendered oversize then reduced.
    draw.rectangle((point(34), point(28), point(52), point(100)), fill=BLACK)
    draw.rounded_rectangle((point(43), point(28), point(94), point(78)),
                           radius=point(25), fill=BLACK)
    draw.rounded_rectangle((point(52), point(43), point(77), point(64)),
                           radius=point(10), fill=GREEN)
    draw.polygon([(point(58), point(68)), (point(76), point(68)),
                  (point(99), point(100)), (point(77), point(100))], fill=BLACK)
    return image.resize((size, size), Image.Resampling.LANCZOS)


def main():
    SVG.write_text(SVG_TEXT, encoding="utf-8")
    icon = raster()
    for target in PNG_TARGETS:
        icon.save(target, optimize=True)
    for size in ICON_SIZES:
        target = ROOT / "data" / "icons" / "hicolor" / (str(size) + "x" + str(size)) / "apps" / "remarkable.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        raster(size).save(target, optimize=True)


if __name__ == "__main__":
    main()
