#!/usr/bin/python3
"""Deterministically recolor the canonical Remarkable logo.

No geometry is generated here. The SVG is changed by literal palette
substitution, and raster output is recolored from the original canonical PNG so
its 256px alpha mask and antialiasing remain byte-for-byte geometrically equal.
The replacement accent is the Pi GUI logo color, #C7ED72.
"""

from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[1]
SOURCE_SVG = ROOT / "data" / "logo-source" / "remarkable-original.svg"
SOURCE_PNG = ROOT / "data" / "logo-source" / "remarkable-original.png"
TARGET_SVG = ROOT / "data" / "media" / "remarkable.svg"
PNG_TARGETS = [ROOT / "data" / "media" / "remarkable.png",
               ROOT / "data" / "ui" / "remarkable.png"]
ICON_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)
ARTIFACT_DIR = ROOT / "tests" / "artifacts" / "eink"

# The upstream SVG calls this accent #4cc1ff. It is the original logo's single
# colored field referred to as green in the palette requirements.
ORIGINAL_ACCENT = (76, 193, 255)
ORIGINAL_WHITE = (255, 255, 255)
GUI_ACCENT = (199, 237, 114)  # Pi GUI logo accent: #C7ED72
BLACK = (0, 0, 0)


def recolor_svg(source):
    """Perform only the two requested case-insensitive palette substitutions."""
    return (source.replace("#4cc1ff", "#C7ED72")
                  .replace("#4CC1FF", "#C7ED72")
                  .replace("#ffffff", "#000000")
                  .replace("#FFFFFF", "#000000"))


def _recolor_pixel(pixel):
    red, green, blue, alpha = pixel
    delta = tuple(white - accent for white, accent in zip(ORIGINAL_WHITE, ORIGINAL_ACCENT))
    denominator = sum(value * value for value in delta)
    numerator = sum((value - accent) * difference
                    for value, accent, difference in zip((red, green, blue),
                                                         ORIGINAL_ACCENT, delta))
    numerator = max(0, min(denominator, numerator))
    # Preserve antialias mixtures between the original accent and white while
    # substituting the GUI accent and black as their exact endpoints.
    mapped = tuple((channel * (denominator - numerator) + denominator // 2) // denominator
                   for channel in GUI_ACCENT)
    return mapped + (alpha,)


def recolor_raster(source):
    image = source.convert("RGBA")
    image.putdata([_recolor_pixel(pixel) for pixel in image.getdata()])
    return image


def resize(image, size):
    if image.size == (size, size):
        return image.copy()
    return image.resize((size, size), Image.Resampling.LANCZOS)


def flatten_grayscale(image):
    white = Image.new("RGBA", image.size, "white")
    return ImageOps.grayscale(Image.alpha_composite(white, image.convert("RGBA")))


def quantize_grayscale(image, levels):
    gray = flatten_grayscale(image)
    maximum = levels - 1
    return gray.point(lambda value: round(value * maximum / 255) * 255 // maximum)


def threshold(image, value):
    return flatten_grayscale(image).point(lambda pixel: 255 if pixel >= value else 0, "1")


def generate_artifacts(icon):
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    gray = flatten_grayscale(icon)
    gray.save(ARTIFACT_DIR / "grayscale-256.png", optimize=True)
    quantize_grayscale(icon, 4).save(ARTIFACT_DIR / "grayscale-4-level.png", optimize=True)
    quantize_grayscale(icon, 16).save(ARTIFACT_DIR / "grayscale-16-level.png", optimize=True)
    for value in (64, 112, 160):
        threshold(icon, value).save(
            ARTIFACT_DIR / ("threshold-{:03d}.png".format(value)), optimize=True)
    gray.convert("1", dither=Image.Dither.FLOYDSTEINBERG).save(
        ARTIFACT_DIR / "dither-floyd-steinberg.png", optimize=True)


def main():
    TARGET_SVG.write_text(recolor_svg(SOURCE_SVG.read_text(encoding="utf-8")),
                          encoding="utf-8")
    icon = recolor_raster(Image.open(SOURCE_PNG))
    for target in PNG_TARGETS:
        icon.save(target, optimize=True)
    for size in ICON_SIZES:
        target = (ROOT / "data" / "icons" / "hicolor" /
                  ("{}x{}".format(size, size)) / "apps" / "remarkable.png")
        target.parent.mkdir(parents=True, exist_ok=True)
        resize(icon, size).save(target, optimize=True)
    generate_artifacts(icon)


if __name__ == "__main__":
    main()
