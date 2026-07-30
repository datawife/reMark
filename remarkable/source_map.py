"""Source-line metadata for Markdown preview synchronization.

Python-Markdown does not expose source positions on its output tree.  This
module performs a conservative block scan and matches those blocks to rendered
HTML nodes. Complex constructs intentionally resolve to their containing block.
"""

import re
from dataclasses import dataclass

from bs4 import BeautifulSoup

_FENCE = re.compile(r"^\s*(```+|~~~+)")
_HEADING = re.compile(r"^\s{0,3}#{1,6}(?:\s+|$)")
_SETEXT = re.compile(r"^\s{0,3}(?:=+|-+)\s*$")
_LIST = re.compile(r"^\s*(?:[-+*]|\d+[.)])\s+")
_QUOTE = re.compile(r"^\s{0,3}>\s?")
_HTML = re.compile(r"^\s*<([A-Za-z][\w:-]*)\b")
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$")
PREVIEW_SCRIPT = r"""
(function () {
  'use strict';
  function mappedElements() {
    return Array.prototype.slice.call(document.querySelectorAll('[data-source-line]'))
      .filter(function (element) { return element.offsetParent !== null; });
  }
  function lineOf(element) {
    var value = element && Number(element.getAttribute('data-source-line'));
    return Number.isFinite(value) && value > 0 ? value : null;
  }
  window.remarkableScrollToLine = function (requestedLine) {
    var line = Number(requestedLine), elements = mappedElements();
    if (!Number.isFinite(line) || !elements.length) return false;
    var before = elements[0], after = elements[elements.length - 1];
    for (var i = 0; i < elements.length; i++) {
      var mapped = lineOf(elements[i]);
      if (mapped === null) continue;
      if (mapped <= line) before = elements[i];
      if (mapped >= line) { after = elements[i]; break; }
    }
    var beforeLine = lineOf(before) || line;
    var afterLine = lineOf(after) || beforeLine;
    var beforeY = before.getBoundingClientRect().top + window.scrollY;
    var afterY = after.getBoundingClientRect().top + window.scrollY;
    var ratio = afterLine > beforeLine ?
      Math.max(0, Math.min(1, (line - beforeLine) / (afterLine - beforeLine))) : 0;
    window.scrollTo(0, Math.max(0, beforeY + (afterY - beforeY) * ratio - 12));
    return true;
  };
  function nearestMappedAt(x, y) {
    var node = document.elementFromPoint(x, y);
    var mapped = node && node.closest ? node.closest('[data-source-line]') : null;
    if (mapped) return mapped;
    var elements = mappedElements(), best = null, bestDistance = Infinity;
    elements.forEach(function (element) {
      var rect = element.getBoundingClientRect();
      var distance = y < rect.top ? rect.top - y : (y > rect.bottom ? y - rect.bottom : 0);
      if (distance < bestDistance) { best = element; bestDistance = distance; }
    });
    return best;
  }
  document.addEventListener('click', function (event) {
    var mapped = nearestMappedAt(event.clientX, event.clientY);
    var line = lineOf(mapped);
    var link = event.target.closest ? event.target.closest('a[href]') : null;
    event.preventDefault();
    event.stopPropagation();
    var message = {line: line};
    if (event.ctrlKey && link) message.href = link.href;
    if (window.webkit && window.webkit.messageHandlers &&
        window.webkit.messageHandlers.sourceLine) {
      window.webkit.messageHandlers.sourceLine.postMessage(JSON.stringify(message));
    }
  }, true);
}());
"""

_BLOCK_TAGS = {
    "address", "article", "aside", "blockquote", "details", "dialog", "div",
    "dl", "fieldset", "figure", "footer", "form", "header", "hr", "main",
    "nav", "ol", "pre", "section", "table", "ul",
}


@dataclass(frozen=True)
class SourceBlock:
    line: int
    kind: str


def _is_table(lines, index):
    return index + 1 < len(lines) and "|" in lines[index] and bool(_TABLE_RULE.match(lines[index + 1]))


def scan_source_blocks(text):
    """Return one-indexed starts for rendered Markdown blocks."""
    lines = text.splitlines()
    blocks = []
    index = 0
    paragraph = False
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if not stripped:
            paragraph = False
            index += 1
            continue

        fence = _FENCE.match(line)
        if fence:
            blocks.append(SourceBlock(index + 1, "pre"))
            marker = fence.group(1)[0]
            index += 1
            while index < len(lines) and not re.match(r"^\s*%s{3,}\s*$" % re.escape(marker), lines[index]):
                index += 1
            index += 1
            paragraph = False
            continue
        if (index + 1 < len(lines) and stripped
                and _SETEXT.match(lines[index + 1]) and not _LIST.match(line)):
            blocks.append(SourceBlock(index + 1, "heading"))
            index += 2
            paragraph = False
            continue
        if _is_table(lines, index):
            blocks.append(SourceBlock(index + 1, "table"))
            index += 2
            while index < len(lines) and lines[index].strip() and "|" in lines[index]:
                index += 1
            paragraph = False
            continue
        if _HEADING.match(line):
            blocks.append(SourceBlock(index + 1, "heading"))
            paragraph = False
        elif _LIST.match(line):
            blocks.append(SourceBlock(index + 1, "list_item"))
            paragraph = False
        elif _QUOTE.match(line):
            # Consecutive quote lines generally render as one blockquote.
            if not blocks or blocks[-1].kind != "blockquote" or index == 0 or not _QUOTE.match(lines[index - 1]):
                blocks.append(SourceBlock(index + 1, "blockquote"))
            paragraph = False
        elif line.startswith("    "):
            blocks.append(SourceBlock(index + 1, "pre"))
            index += 1
            while index < len(lines):
                if lines[index].startswith("    "):
                    index += 1
                elif (not lines[index].strip() and index + 1 < len(lines)
                      and lines[index + 1].startswith("    ")):
                    index += 1
                else:
                    break
            paragraph = False
            continue
        else:
            html = _HTML.match(line)
            if html and html.group(1).lower() in _BLOCK_TAGS:
                blocks.append(SourceBlock(index + 1, "html"))
                index += 1
                while index < len(lines) and lines[index].strip():
                    index += 1
                paragraph = False
                continue
            elif not paragraph:
                blocks.append(SourceBlock(index + 1, "paragraph"))
                paragraph = True
        index += 1
    return blocks


def _candidate_kind(node):
    name = node.name.lower()
    if name in {"h1", "h2", "h3", "h4", "h5", "h6"}:
        return "heading"
    if name == "li":
        return "list_item"
    if name == "blockquote":
        return "blockquote"
    if name == "pre":
        return "pre"
    if name == "table":
        return "table"
    if name == "p":
        return "paragraph"
    return "html"


def annotate_html(html, source_text):
    """Add ``data-source-line`` to rendered block nodes.

    Matching is monotonic, so metadata remains stable and malformed or unusual
    Markdown degrades to the nearest later block rather than raising.
    """
    soup = BeautifulSoup(html, "html.parser")
    names = ["h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "blockquote",
             "pre", "table", "div", "section", "article", "figure", "hr"]
    candidates = list(soup.find_all(names))
    cursor = 0
    for block in scan_source_blocks(source_text):
        match = None
        for position in range(cursor, len(candidates)):
            if candidates[position].has_attr("data-source-line"):
                continue
            if _candidate_kind(candidates[position]) == block.kind:
                match = position
                break
        if match is None:
            for position in range(cursor, len(candidates)):
                if not candidates[position].has_attr("data-source-line"):
                    match = position
                    break
        if match is None:
            break
        node = candidates[match]
        node["data-source-line"] = str(block.line)
        cursor = match + 1

    # Nested content uses the containing block line when no more precise marker
    # exists (images, table cells, code and embedded HTML descendants).
    for node in candidates:
        if not node.has_attr("data-source-line"):
            parent = node.find_parent(attrs={"data-source-line": True})
            if parent is not None:
                node["data-source-line"] = parent["data-source-line"]
    return str(soup)
