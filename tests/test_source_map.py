import re
import unittest
from pathlib import Path

import markdown
from bs4 import BeautifulSoup

from remarkable.source_map import (
    PREVIEW_SCRIPT, annotate_html_document, annotate_markdown_html,
    is_full_html_document, markdown_render_source, scan_source_blocks,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"


class HtmlSourceMapTests(unittest.TestCase):
    def setUp(self):
        self.source = (FIXTURES / "full-document.html").read_text(encoding="utf-8")
        self.annotated = annotate_html_document(self.source, generation=7)

    def test_full_html_detection_is_separate_from_markdown(self):
        self.assertTrue(is_full_html_document(self.source))
        self.assertFalse(is_full_html_document("# HTML as a heading\n\n<div>fragment</div>"))

    def test_head_and_raw_text_are_preserved_and_never_annotated(self):
        original_head = re.search(r"(?is)<head>.*?</head>", self.source).group(0)
        mapped_head = re.search(r"(?is)<head>.*?</head>", self.annotated).group(0)
        self.assertEqual(mapped_head, original_head)
        self.assertIn('const fakeMarkup = "<section>This must never become an anchor</section>";',
                      self.annotated)
        self.assertNotIn('<meta data-source-line=', self.annotated)
        self.assertNotIn('<script data-source-line=', self.annotated)

    def test_body_opening_tags_receive_original_lines(self):
        self.assertIn('<main id="cards" data-source-line="65">', self.annotated)
        self.assertIn('<section class="card" id="first" data-source-line="66">', self.annotated)
        self.assertIn('<h1 data-source-line="67">', self.annotated)
        self.assertIn('<section class="card" id="third" data-source-line="79">', self.annotated)
        self.assertIn('<img src="missing-image.png" alt="mapped image" data-source-line="81">',
                      self.annotated)

    def test_existing_metadata_is_not_duplicated(self):
        second = re.search(r'<section class="card" id="second"[^>]*>', self.annotated).group(0)
        self.assertEqual(second.count("data-source-line"), 1)
        self.assertIn('data-source-line="71"', second)

    def test_templates_comments_and_body_scripts_are_not_anchors(self):
        self.assertNotIn('<template data-source-line=', self.annotated)
        self.assertNotIn('<section id="template-card" data-source-line=', self.annotated)
        self.assertIn('<script>console.log("body script remains intact");</script>', self.annotated)

    def test_pre_has_a_source_range_without_altering_text(self):
        self.assertIn('<pre data-source-line="74" data-source-end-line="77" '
                      'data-source-content-line="74" data-source-content-end-line="77">alpha\n'
                      'beta\ngamma\ndelta</pre>', self.annotated)

    def test_malformed_html_fails_gracefully(self):
        malformed = "<!doctype html><html><body><section><p>unfinished"
        result = annotate_html_document(malformed, generation=2)
        self.assertIn('section data-source-line="1"', result)
        self.assertIn("unfinished", result)


class MarkdownSourceMapTests(unittest.TestCase):
    def setUp(self):
        self.source = (FIXTURES / "complex-markdown.md").read_text(encoding="utf-8")

    def test_front_matter_and_references_are_nonvisual(self):
        render_source = markdown_render_source(self.source)
        self.assertEqual(render_source.splitlines()[:5], ["", "", "", "", ""])
        found_lines = [block.line for block in scan_source_blocks(self.source)]
        self.assertNotIn(1, found_lines)
        self.assertNotIn(12, found_lines)  # reference definition
        self.assertEqual(found_lines[0], 7)

    def test_real_markdown_output_maps_visible_constructs(self):
        rendered = markdown.markdown(markdown_render_source(self.source), extensions=["extra"])
        soup = BeautifulSoup(annotate_markdown_html(rendered, self.source, 4), "html.parser")
        self.assertEqual(soup.h1["data-source-line"], "7")
        self.assertEqual(soup.p["data-source-line"], "9")
        self.assertEqual([item["data-source-line"] for item in soup.find_all("li")], ["14", "15"])
        self.assertEqual(soup.blockquote["data-source-line"], "18")
        self.assertEqual(soup.table["data-source-line"], "21")
        self.assertEqual(soup.pre["data-source-line"], "26")
        self.assertEqual(soup.pre["data-source-end-line"], "29")
        self.assertEqual(soup.pre["data-source-content-line"], "27")
        self.assertEqual(soup.pre["data-source-content-end-line"], "28")

    def test_long_fence_maps_the_complete_source_range(self):
        source = (FIXTURES / "long-code.md").read_text(encoding="utf-8")
        block = next(item for item in scan_source_blocks(source) if item.kind == "pre")
        self.assertEqual((block.line, block.end_line), (3, 34))

    def test_multiline_blocks_have_real_start_and_end_lines(self):
        blocks = scan_source_blocks(self.source)
        paragraph = next(item for item in blocks if item.kind == "paragraph")
        quote = next(item for item in blocks if item.kind == "blockquote")
        self.assertEqual((paragraph.line, paragraph.end_line), (9, 10))
        self.assertEqual((quote.line, quote.end_line), (18, 20))

    def test_preview_script_uses_runtime_geometry_generation_and_pointer_coordinates(self):
        self.assertIn("getBoundingClientRect", PREVIEW_SCRIPT)
        self.assertIn("document.elementFromPoint(clientX, clientY)", PREVIEW_SCRIPT)
        self.assertIn("data-remarkable-generation", PREVIEW_SCRIPT)
        self.assertIn("messageHandlers.sourceLine.postMessage", PREVIEW_SCRIPT)
        self.assertIn("previewScrollY: window.scrollY", PREVIEW_SCRIPT)
        self.assertNotIn("sourceLineCount", PREVIEW_SCRIPT)


if __name__ == "__main__":
    unittest.main()
