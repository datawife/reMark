import hashlib
import unittest
from pathlib import Path
from xml.etree import ElementTree

from PIL import Image, ImageOps, ImageStat

from tools.generate_logo import (  # type: ignore
    ARTIFACT_DIR, BLACK, GUI_ACCENT, ICON_SIZES, SOURCE_PNG, SOURCE_SVG,
    TARGET_SVG, recolor_raster, recolor_svg, resize,
)

ROOT = Path(__file__).resolve().parents[1]


def composite_gray(image):
    background = Image.new("RGBA", image.size, "white")
    return ImageOps.grayscale(Image.alpha_composite(background, image.convert("RGBA")))


def jaccard(first, second):
    first_values = [value != 0 for value in first.getdata()]
    second_values = [value != 0 for value in second.getdata()]
    intersection = sum(a and b for a, b in zip(first_values, second_values))
    union = sum(a or b for a, b in zip(first_values, second_values))
    return intersection / union if union else 1.0


class LogoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = Image.open(SOURCE_PNG).convert("RGBA")
        cls.recolored = Image.open(ROOT / "data" / "media" / "remarkable.png").convert("RGBA")

    def test_canonical_sources_are_the_unmodified_upstream_artwork(self):
        self.assertEqual(hashlib.sha256(SOURCE_SVG.read_bytes()).hexdigest(),
                         "61f521acc4dffed692948ac117ebe4390fa86d9c9e6118ddba8b0ef758155045")
        self.assertEqual(hashlib.sha256(SOURCE_PNG.read_bytes()).hexdigest(),
                         "7fc06b1f0bc1f54d177da169c97982d4951a703c0ee27168e10b7ef93a5b5dac")

    def test_svg_geometry_is_the_original_with_only_palette_substitution(self):
        original = SOURCE_SVG.read_text(encoding="utf-8")
        target = TARGET_SVG.read_text(encoding="utf-8")
        ElementTree.fromstring(target)
        self.assertEqual(target, recolor_svg(original))
        self.assertIn("#C7ED72", target)
        self.assertNotIn("#39FF14", target)
        self.assertEqual(target.replace("#C7ED72", "#4cc1ff").replace("#000000", "#ffffff"),
                         original)

    def test_canonical_256_alpha_mask_canvas_and_antialiasing_are_unchanged(self):
        self.assertEqual(self.original.size, self.recolored.size)
        self.assertEqual(self.original.size, (256, 256))
        self.assertEqual(self.original.getchannel("A").tobytes(),
                         self.recolored.getchannel("A").tobytes())
        self.assertEqual(self.recolored.tobytes(), recolor_raster(self.original).tobytes())
        # The original contains hundreds of antialiased RGBA values; they must
        # remain antialiased rather than collapsing to hard vector approximations.
        self.assertGreater(len(set(self.recolored.getdata())), 300)

    def test_exact_palette_endpoints_changed_only_as_requested(self):
        source_pixels = list(self.original.getdata())
        target_pixels = list(self.recolored.getdata())
        accent_indices = [index for index, pixel in enumerate(source_pixels)
                          if pixel[:3] == (76, 193, 255) and pixel[3] == 255]
        white_indices = [index for index, pixel in enumerate(source_pixels)
                         if pixel[:3] == (255, 255, 255) and pixel[3] == 255]
        self.assertTrue(accent_indices and white_indices)
        self.assertTrue(all(target_pixels[index][:3] == GUI_ACCENT for index in accent_indices))
        self.assertTrue(all(target_pixels[index][:3] == BLACK for index in white_indices))

    def test_all_required_sizes_are_deterministic_and_recognizable(self):
        for size in ICON_SIZES:
            with self.subTest(size=size):
                path = (ROOT / "data" / "icons" / "hicolor" /
                        ("{}x{}".format(size, size)) / "apps" / "remarkable.png")
                image = Image.open(path).convert("RGBA")
                expected = resize(self.recolored, size)
                self.assertEqual(image.size, (size, size))
                self.assertEqual(image.tobytes(), expected.tobytes())
                expected_alpha = resize(self.original, size).getchannel("A")
                self.assertEqual(image.getchannel("A").tobytes(), expected_alpha.tobytes())
                gray = composite_gray(image)
                opaque = list(image.getchannel("A").getdata())
                values = list(gray.getdata())
                dark = sum(value < 80 and alpha > 128
                           for value, alpha in zip(values, opaque))
                lime = sum(value > 150 and alpha > 128
                           for value, alpha in zip(values, opaque))
                self.assertGreater(dark, size * size * 0.06)
                self.assertGreater(lime, size * size * 0.25)

    def test_grayscale_luminance_and_contrast_remain_strong(self):
        accent_luminance = (0.2126 * GUI_ACCENT[0] + 0.7152 * GUI_ACCENT[1]
                            + 0.0722 * GUI_ACCENT[2])
        black_luminance = 0.0
        self.assertGreater(accent_luminance - black_luminance, 180)
        gray = composite_gray(self.recolored)
        self.assertLess(min(gray.getdata()), 5)
        self.assertGreater(ImageStat.Stat(gray).extrema[0][1], 250)

    def test_one_bit_thresholds_preserve_the_original_letter_mask(self):
        # Source-white pixels define the canonical R independently of its new
        # black color. Compare each threshold's black output to that geometry.
        source_letter = Image.new("L", self.original.size)
        source_letter.putdata([
            255 if min(pixel[:3]) > 235 and pixel[3] > 128 else 0
            for pixel in self.original.getdata()
        ])
        gray = composite_gray(self.recolored)
        for threshold in (64, 112, 160):
            with self.subTest(threshold=threshold):
                black_output = gray.point(
                    lambda value, limit=threshold: 255 if value < limit else 0)
                self.assertGreater(jaccard(black_output, source_letter), 0.72)

    def test_four_and_sixteen_level_and_dithered_simulations_are_distinguishable(self):
        four = Image.open(ARTIFACT_DIR / "grayscale-4-level.png").convert("L")
        sixteen = Image.open(ARTIFACT_DIR / "grayscale-16-level.png").convert("L")
        dithered = Image.open(ARTIFACT_DIR / "dither-floyd-steinberg.png").convert("1")
        self.assertGreaterEqual(len(set(four.getdata())), 3)
        self.assertGreaterEqual(len(set(sixteen.getdata())), 8)
        self.assertEqual(set(dithered.getdata()), {0, 255})
        source_pixels = list(self.original.getdata())
        letter = [index for index, pixel in enumerate(source_pixels)
                  if min(pixel[:3]) > 235 and pixel[3] > 128]
        accent = [index for index, pixel in enumerate(source_pixels)
                  if max(abs(pixel[channel] - (76, 193, 255)[channel])
                         for channel in range(3)) < 3 and pixel[3] > 200]
        dither_values = list(dithered.getdata())
        letter_black = sum(dither_values[index] == 0 for index in letter) / len(letter)
        accent_black = sum(dither_values[index] == 0 for index in accent) / len(accent)
        self.assertGreater(letter_black - accent_black, 0.60)
        for simulation in (four, sixteen):
            values = list(simulation.getdata())
            letter_mean = sum(values[index] for index in letter) / len(letter)
            accent_mean = sum(values[index] for index in accent) / len(accent)
            self.assertGreater(accent_mean - letter_mean, 150)
        for threshold in (64, 112, 160):
            artifact = ARTIFACT_DIR / "threshold-{:03d}.png".format(threshold)
            self.assertTrue(artifact.is_file())
            self.assertEqual(set(Image.open(artifact).convert("1").getdata()), {0, 255})

    def test_every_application_surface_references_the_corrected_artwork(self):
        window_ui = (ROOT / "data" / "ui" / "RemarkableWindow.ui").read_text()
        about_ui = (ROOT / "data" / "ui" / "AboutRemarkableDialog.ui").read_text()
        desktop = (ROOT / "remarkable.desktop").read_text()
        package_builder = (ROOT / "debian" / "build-deb.sh").read_text()
        self.assertIn('<property name="icon">remarkable.png</property>', window_ui)
        self.assertIn('<property name="icon">remarkable.png</property>', about_ui)
        self.assertIn('<property name="logo">../media/remarkable.svg</property>', about_ui)
        self.assertIn("Icon=remarkable", desktop)
        self.assertIn("data/icons/hicolor", package_builder)
        media = (ROOT / "data" / "media" / "remarkable.png").read_bytes()
        self.assertEqual(media, (ROOT / "data" / "ui" / "remarkable.png").read_bytes())
        self.assertEqual(media, (ROOT / "data" / "icons" / "hicolor" /
                                 "256x256" / "apps" / "remarkable.png").read_bytes())


if __name__ == "__main__":
    unittest.main()
