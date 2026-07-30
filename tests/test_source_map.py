import unittest

import markdown
from bs4 import BeautifulSoup

from remarkable.source_map import PREVIEW_SCRIPT, annotate_html, scan_source_blocks


class SourceMapTests(unittest.TestCase):
    def test_scans_common_markdown_blocks(self):
        source = """# Heading

Paragraph text
continues here.

- first
- second

> quoted
> text

```python
print('x')
```

| A | B |
|---|---|
| 1 | 2 |

![image](image.png)

<div>embedded</div>
"""
        found = [(item.line, item.kind) for item in scan_source_blocks(source)]
        self.assertEqual(found, [
            (1, "heading"), (3, "paragraph"), (6, "list_item"),
            (7, "list_item"), (9, "blockquote"), (12, "pre"),
            (16, "table"), (20, "paragraph"), (22, "html")])

    def test_annotations_are_monotonic_and_cover_complex_blocks(self):
        source = """# Heading

Paragraph.

- one
- two

> quote

```
code
```

| A | B |
|---|---|
| 1 | 2 |
"""
        html = ("<h1>Heading</h1><p>Paragraph.</p><ul><li>one</li><li>two</li></ul>"
                "<blockquote><p>quote</p></blockquote><pre><code>code</code></pre>"
                "<table><thead><tr><th>A</th></tr></thead></table>")
        annotated = annotate_html(html, source)
        for line in (1, 3, 5, 6, 8, 10, 14):
            self.assertIn('data-source-line="{}"'.format(line), annotated)

    def test_real_markdown_output_maps_blocks(self):
        source = "# H\n\nText\n\n- item\n\n```\ncode\n```\n\n| A | B |\n|---|---|\n| 1 | 2 |"
        rendered = markdown.markdown(source, extensions=["extra"])
        soup = BeautifulSoup(annotate_html(rendered, source), "html.parser")
        self.assertEqual(soup.h1["data-source-line"], "1")
        self.assertEqual(soup.p["data-source-line"], "3")
        self.assertEqual(soup.li["data-source-line"], "5")
        self.assertEqual(soup.pre["data-source-line"], "7")
        self.assertEqual(soup.table["data-source-line"], "11")

    def test_multiline_indented_code_and_html_do_not_shift_later_blocks(self):
        source = "    first\n\n    second\n\n<div>\nraw\n</div>\n\nAfter"
        found = [(item.line, item.kind) for item in scan_source_blocks(source)]
        self.assertEqual(found, [(1, "pre"), (5, "html"), (9, "paragraph")])

    def test_preview_script_uses_metadata_for_scroll_and_click(self):
        self.assertIn("remarkableScrollToLine", PREVIEW_SCRIPT)
        self.assertIn("closest('[data-source-line]')", PREVIEW_SCRIPT)
        self.assertIn("messageHandlers.sourceLine.postMessage", PREVIEW_SCRIPT)

    def test_unusual_output_degrades_without_failure(self):
        result = annotate_html("<custom-element>text</custom-element>", "Paragraph")
        self.assertIn("custom-element", result)


if __name__ == "__main__":
    unittest.main()
