import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSS = ROOT / "data" / "ui" / "remarkable.css"


class TabStyleTests(unittest.TestCase):
    def test_only_tabs_receive_subtle_accent_borders_and_glow(self):
        css = CSS.read_text(encoding="utf-8")
        self.assertIn(".remarkable-notebook", css)
        self.assertIn("#C7ED72", css)
        self.assertIn("border-color", css)
        self.assertIn("box-shadow", css)
        self.assertNotIn("toolbar", css)
        self.assertNotIn("background", css)
        self.assertNotIn("padding", css)
        self.assertNotIn("margin", css)
        self.assertNotIn("min-width", css)
        self.assertNotIn("min-height", css)

    def test_native_package_includes_tab_stylesheet(self):
        build = (ROOT / "debian" / "build-deb.sh").read_text(encoding="utf-8")
        self.assertIn('"$ROOT/data/ui"', build)


if __name__ == "__main__":
    unittest.main()
