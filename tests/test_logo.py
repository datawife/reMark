import unittest
from pathlib import Path
from xml.etree import ElementTree

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


class LogoTests(unittest.TestCase):
    def test_svg_is_flat_neon_green_and_black(self):
        svg_path = ROOT / "data" / "media" / "remarkable.svg"
        text = svg_path.read_text(encoding="utf-8")
        ElementTree.fromstring(text)
        self.assertIn("#39FF14", text)
        self.assertIn("#000000", text)
        self.assertNotIn("gradient", text.lower())
        self.assertNotIn("filter", text.lower())

    def test_pngs_are_generated_at_hicolor_sizes(self):
        for size in (16, 32, 48, 64, 128, 256):
            path = (ROOT / "data" / "icons" / "hicolor" /
                    ("{}x{}".format(size, size)) / "apps" / "remarkable.png")
            with Image.open(path) as image:
                self.assertEqual(image.size, (size, size))
                self.assertEqual(image.mode, "RGBA")


if __name__ == "__main__":
    unittest.main()
