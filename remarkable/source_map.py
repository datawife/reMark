"""Position-aware source maps for Markdown and complete HTML documents."""

import bisect
import re
from dataclasses import dataclass

from bs4 import BeautifulSoup

_FULL_HTML = re.compile(r"(?is)(?:<!doctype\s+html\b|<html\b)")
_FENCE = re.compile(r"^\s*(```+|~~~+)")
_HEADING = re.compile(r"^\s{0,3}#{1,6}(?:\s+|$)")
_SETEXT = re.compile(r"^\s{0,3}(?:=+|-+)\s*$")
_LIST = re.compile(r"^\s*(?:[-+*]|\d+[.)])\s+")
_QUOTE = re.compile(r"^\s{0,3}>\s?")
_HTML = re.compile(r"^\s*<([A-Za-z][\w:-]*)\b")
_REFERENCE = re.compile(r"^\s{0,3}\[[^]]+\]:\s*\S+")
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$")
_BLOCK_TAGS = {
    "address", "article", "aside", "blockquote", "details", "dialog", "div",
    "dl", "fieldset", "figure", "footer", "form", "header", "hr", "main",
    "nav", "ol", "pre", "section", "table", "ul",
}
_HTML_NONVISUAL = {
    "base", "head", "link", "meta", "noscript", "script", "style", "template", "title",
}

# Installed in WebKit's normal page world for every preview. Geometry is based
# only on rendered boxes. No source/document-height ratio is used.
PREVIEW_SCRIPT = r"""
(function () {
  'use strict';
  var anchors = [];
  var generation = 0;
  var rebuildPending = false;
  window.remarkableSyncDebug = false;

  function numberAttribute(element, name) {
    var value = element && Number(element.getAttribute(name));
    return Number.isInteger(value) && value > 0 ? value : null;
  }
  function visibleGeometry(element) {
    if (!element || !element.isConnected) return null;
    var style = window.getComputedStyle(element);
    if (!style || style.display === 'none' || style.visibility === 'hidden' ||
        style.visibility === 'collapse' || Number(style.opacity) === 0) return null;
    var rects = element.getClientRects();
    if (!rects.length) return null;
    var rect = element.getBoundingClientRect();
    if (!Number.isFinite(rect.top) || rect.width <= 0 || rect.height <= 0) return null;
    return {y: rect.top + window.scrollY, height: rect.height};
  }
  function rebuildAnchorsNow() {
    rebuildPending = false;
    generation = Number(document.documentElement.getAttribute('data-remarkable-generation') ||
      (document.body && document.body.getAttribute('data-remarkable-generation'))) || 0;
    var found = [];
    document.querySelectorAll('[data-source-line]').forEach(function (element) {
      var line = numberAttribute(element, 'data-source-line');
      var geometry = visibleGeometry(element);
      if (!line || !geometry) return;
      var endLine = numberAttribute(element, 'data-source-end-line') || line;
      found.push({line: line, endLine: Math.max(line, endLine),
                  contentLine: numberAttribute(element, 'data-source-content-line'),
                  contentEndLine: numberAttribute(element, 'data-source-content-end-line'),
                  element: element, y: geometry.y, height: geometry.height});
    });
    found.sort(function (a, b) { return a.line - b.line || a.y - b.y || a.height - b.height; });
    anchors = [];
    found.forEach(function (anchor) {
      var previous = anchors.length ? anchors[anchors.length - 1] : null;
      if (previous && previous.line === anchor.line && Math.abs(previous.y - anchor.y) < 1) {
        if (anchor.height < previous.height) anchors[anchors.length - 1] = anchor;
      } else {
        anchors.push(anchor);
      }
    });
    if (window.remarkableSyncDebug)
      console.debug('Remarkable sync generation', generation, 'visible anchors', anchors.length);
    return anchors;
  }
  function requestAnchorRebuild() {
    if (rebuildPending) return;
    rebuildPending = true;
    window.requestAnimationFrame(rebuildAnchorsNow);
  }
  function clampScroll(y) {
    var root = document.scrollingElement || document.documentElement;
    return Math.max(0, Math.min(y, Math.max(0, root.scrollHeight - window.innerHeight)));
  }
  function sourceTarget(requestedLine) {
    var line = Number(requestedLine);
    if (!Number.isFinite(line)) return null;
    if (!anchors.length) rebuildAnchorsNow();
    if (!anchors.length) return null;
    var previous = null, next = null, containing = null;
    for (var i = 0; i < anchors.length; i++) {
      var anchor = anchors[i];
      if (anchor.line <= line) previous = anchor;
      if (anchor.line <= line && line <= anchor.endLine) containing = anchor;
      if (anchor.line > line) { next = anchor; break; }
    }
    var y;
    if (containing) {
      var span = containing.endLine - containing.line;
      var progress = span > 0 ? (line - containing.line) / span : 0;
      y = containing.y + Math.max(0, containing.height - 24) * progress;
      previous = containing;
    } else if (!previous) {
      // A nonvisual HTML head or front matter stays at the first visible body block.
      next = next || anchors[0];
      y = next.y;
    } else if (!next) {
      y = previous.y;
    } else {
      // Blank lines, references, closing tags and other nonvisual source do
      // not consume preview height. Hold the preceding visible block until the
      // next real opening anchor is reached.
      y = previous.y;
    }
    return {line: line, previous: previous, next: next, y: clampScroll(y - 12)};
  }
  window.remarkableRebuildAnchors = rebuildAnchorsNow;
  window.remarkableAnchorSnapshot = function () {
    return anchors.map(function (a) {
      return {line: a.line, endLine: a.endLine, y: a.y, height: a.height,
              tag: a.element.tagName.toLowerCase()};
    });
  };
  window.remarkableScrollToLine = function (requestedLine) {
    var target = sourceTarget(requestedLine);
    if (!target) return false;
    window.scrollTo(0, target.y);
    if (window.remarkableSyncDebug) console.debug('Remarkable sync', {
      generation: generation, sourceLine: target.line,
      previous: target.previous && target.previous.line,
      next: target.next && target.next.line, previewY: target.y
    });
    return true;
  };
  function anchorForElement(element) {
    while (element && element !== document) {
      var line = numberAttribute(element, 'data-source-line');
      var geometry = visibleGeometry(element);
      if (line && geometry) {
        for (var i = 0; i < anchors.length; i++)
          if (anchors[i].element === element) return anchors[i];
        return {line: line, endLine: numberAttribute(element, 'data-source-end-line') || line,
                contentLine: numberAttribute(element, 'data-source-content-line'),
                contentEndLine: numberAttribute(element, 'data-source-content-end-line'),
                element: element, y: geometry.y, height: geometry.height};
      }
      element = element.parentElement;
    }
    return null;
  }
  function nearestAnchor(documentY) {
    var best = null, distance = Infinity;
    anchors.forEach(function (anchor) {
      var bottom = anchor.y + anchor.height;
      var current = documentY < anchor.y ? anchor.y - documentY :
                    (documentY > bottom ? documentY - bottom : 0);
      if (current < distance) { best = anchor; distance = current; }
    });
    return best;
  }
  function clickedSourceLine(anchor, documentY) {
    if (!anchor) return null;
    var tag = anchor.element.tagName.toLowerCase();
    var first = anchor.contentLine || anchor.line;
    var last = anchor.contentEndLine || anchor.endLine;
    if (tag === 'pre' && last > first && anchor.height > 0) {
      var ratio = Math.max(0, Math.min(0.999,
        (documentY - anchor.y) / anchor.height));
      return Math.min(last, first + Math.floor(ratio * (last - first + 1)));
    }
    return anchor.line;
  }
  window.remarkableSourceAtPoint = function (clientX, clientY) {
    if (!anchors.length) rebuildAnchorsNow();
    var node = document.elementFromPoint(clientX, clientY);
    var documentY = clientY + window.scrollY;
    var anchor = anchorForElement(node) || nearestAnchor(documentY);
    return {line: clickedSourceLine(anchor, documentY), generation: generation,
            documentY: documentY, previewScrollY: window.scrollY,
            tag: anchor && anchor.element.tagName.toLowerCase()};
  };
  document.addEventListener('click', function (event) {
    var message = window.remarkableSourceAtPoint(event.clientX, event.clientY);
    var link = event.target.closest ? event.target.closest('a[href]') : null;
    event.preventDefault();
    event.stopPropagation();
    if (event.ctrlKey && link) message.href = link.href;
    if (window.remarkableSyncDebug) console.debug('Remarkable click', message);
    if (window.webkit && window.webkit.messageHandlers &&
        window.webkit.messageHandlers.sourceLine)
      window.webkit.messageHandlers.sourceLine.postMessage(JSON.stringify(message));
  }, true);
  window.addEventListener('load', requestAnchorRebuild, true);
  window.addEventListener('resize', requestAnchorRebuild);
  document.addEventListener('load', requestAnchorRebuild, true);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(requestAnchorRebuild);
  if (window.ResizeObserver) new ResizeObserver(requestAnchorRebuild).observe(document.documentElement);
  if (window.MutationObserver) new MutationObserver(requestAnchorRebuild).observe(
    document.documentElement, {subtree: true, childList: true, attributes: true,
      attributeFilter: ['class', 'style', 'hidden', 'src']});
  rebuildAnchorsNow();
}());
"""


@dataclass(frozen=True)
class SourceBlock:
    line: int
    kind: str
    end_line: int = 0
    content_line: int = 0
    content_end_line: int = 0

    def __post_init__(self):
        if not self.end_line:
            object.__setattr__(self, "end_line", self.line)


def is_full_html_document(text):
    """Return whether *text* is a complete HTML document rather than Markdown."""
    return bool(_FULL_HTML.search(text[:8192]))


def markdown_render_source(text):
    """Hide leading YAML front matter while retaining all original line numbers."""
    lines = text.splitlines(keepends=True)
    if lines and lines[0].strip() == "---":
        for index in range(1, len(lines)):
            if lines[index].strip() in ("---", "..."):
                return "".join("\n" if line.endswith("\n") else "" for line in lines[:index + 1]) + "".join(lines[index + 1:])
    return text


def _front_matter_end(lines):
    if not lines or lines[0].strip() != "---":
        return 0
    for index in range(1, len(lines)):
        if lines[index].strip() in ("---", "..."):
            return index + 1
    return 0


def _is_table(lines, index):
    return index + 1 < len(lines) and "|" in lines[index] and bool(_TABLE_RULE.match(lines[index + 1]))


def scan_source_blocks(text):
    """Return visible Markdown block starts and ends using original line numbers."""
    lines = text.splitlines()
    blocks = []
    index = _front_matter_end(lines)
    paragraph_start = None

    def finish_paragraph(end_index):
        nonlocal paragraph_start
        if paragraph_start is not None:
            blocks.append(SourceBlock(paragraph_start + 1, "paragraph", max(paragraph_start + 1, end_index)))
            paragraph_start = None

    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if not stripped:
            finish_paragraph(index)
            index += 1
            continue
        if _REFERENCE.match(line):
            finish_paragraph(index)
            index += 1
            while index < len(lines) and (lines[index].startswith("    ") or lines[index].startswith("\t")):
                index += 1
            continue
        fence = _FENCE.match(line)
        if fence:
            finish_paragraph(index)
            start = index
            marker = fence.group(1)[0]
            index += 1
            while index < len(lines) and not re.match(r"^\s*%s{3,}\s*$" % re.escape(marker), lines[index]):
                index += 1
            if index < len(lines):
                index += 1
            end_line = max(start + 1, index)
            blocks.append(SourceBlock(start + 1, "pre", end_line,
                                      min(end_line, start + 2), max(start + 1, end_line - 1)))
            continue
        if index + 1 < len(lines) and _SETEXT.match(lines[index + 1]) and not _LIST.match(line):
            finish_paragraph(index)
            blocks.append(SourceBlock(index + 1, "heading", index + 2))
            index += 2
            continue
        if _is_table(lines, index):
            finish_paragraph(index)
            start = index
            rows = [SourceBlock(index + 1, "table_row", index + 1)]
            index += 2
            while index < len(lines) and lines[index].strip() and "|" in lines[index]:
                rows.append(SourceBlock(index + 1, "table_row", index + 1))
                index += 1
            blocks.append(SourceBlock(start + 1, "table", max(start + 1, index)))
            blocks.extend(rows)
            continue
        if _HEADING.match(line):
            finish_paragraph(index)
            blocks.append(SourceBlock(index + 1, "heading", index + 1))
        elif _LIST.match(line):
            finish_paragraph(index)
            start = index
            index += 1
            while index < len(lines) and lines[index].strip() and not _LIST.match(lines[index]):
                index += 1
            blocks.append(SourceBlock(start + 1, "list_item", max(start + 1, index)))
            continue
        elif _QUOTE.match(line):
            finish_paragraph(index)
            start = index
            index += 1
            while index < len(lines) and (_QUOTE.match(lines[index]) or not lines[index].strip()):
                index += 1
            blocks.append(SourceBlock(start + 1, "blockquote", max(start + 1, index)))
            continue
        elif line.startswith("    "):
            finish_paragraph(index)
            start = index
            index += 1
            while index < len(lines) and (lines[index].startswith("    ") or not lines[index].strip()):
                index += 1
            end_line = max(start + 1, index)
            blocks.append(SourceBlock(start + 1, "pre", end_line,
                                      start + 1, end_line))
            continue
        else:
            html = _HTML.match(line)
            if html and html.group(1).lower() in _BLOCK_TAGS:
                finish_paragraph(index)
                start = index
                index += 1
                while index < len(lines) and lines[index].strip():
                    index += 1
                blocks.append(SourceBlock(start + 1, "html", max(start + 1, index)))
                continue
            if paragraph_start is None:
                paragraph_start = index
        index += 1
    finish_paragraph(len(lines))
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
    if name == "tr":
        return "table_row"
    if name == "p":
        return "paragraph"
    return "html"


def annotate_markdown_html(html, source_text, generation=0):
    """Annotate generated Markdown HTML with visible source block ranges."""
    soup = BeautifulSoup(html, "html.parser")
    names = ["h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "blockquote",
             "pre", "table", "tr", "div", "section", "article", "figure", "hr"]
    candidates = list(soup.find_all(names))
    cursor = 0
    for block in scan_source_blocks(source_text):
        match = next((position for position in range(cursor, len(candidates))
                      if not candidates[position].has_attr("data-source-line")
                      and _candidate_kind(candidates[position]) == block.kind), None)
        if match is None:
            continue
        node = candidates[match]
        node["data-source-line"] = str(block.line)
        node["data-source-end-line"] = str(block.end_line)
        if block.content_line:
            node["data-source-content-line"] = str(block.content_line)
            node["data-source-content-end-line"] = str(block.content_end_line)
        cursor = match + 1
    return str(soup)


def annotate_html(html, source_text):
    """Backward-compatible name for Markdown-generated fragment annotation."""
    return annotate_markdown_html(html, source_text)


def _tag_end(text, start):
    quote = None
    index = start + 1
    while index < len(text):
        char = text[index]
        if quote:
            if char == quote:
                quote = None
        elif char in ("'", '"'):
            quote = char
        elif char == ">":
            return index + 1
        index += 1
    return len(text)


def _line_number(newlines, offset):
    return bisect.bisect_right(newlines, offset) + 1


def annotate_html_document(source, generation=0):
    """Inject metadata directly into original HTML body start tags.

    The pass changes only start tags and preserves script text, CSS, comments,
    quoting, whitespace and all other source bytes. Malformed trailing tags are
    left intact.
    """
    newlines = [match.start() for match in re.finditer("\n", source)]
    insertions = []
    index = 0
    in_body = False
    template_depth = 0
    raw_tag = None
    while index < len(source):
        if raw_tag:
            closing = re.search(r"(?is)</\s*%s\b" % re.escape(raw_tag), source[index:])
            if not closing:
                break
            index += closing.start()
            raw_tag = None
        start = source.find("<", index)
        if start < 0:
            break
        if source.startswith("<!--", start):
            end = source.find("-->", start + 4)
            index = len(source) if end < 0 else end + 3
            continue
        if start + 1 >= len(source) or source[start + 1] in ("!", "?"):
            index = _tag_end(source, start)
            continue
        end = _tag_end(source, start)
        tag_text = source[start:end]
        match = re.match(r"<\s*(/?)\s*([A-Za-z][\w:-]*)", tag_text)
        if not match:
            index = max(start + 1, end)
            continue
        closing = bool(match.group(1))
        name = match.group(2).lower()
        if closing:
            if name == "body":
                in_body = False
            elif name == "template" and template_depth:
                template_depth -= 1
            index = end
            continue
        if name == "html":
            generation_match = re.search(r"\sdata-remarkable-generation\s*=\s*(['\"]).*?\1", tag_text, re.I | re.S)
            if generation_match:
                absolute_start = start + generation_match.start()
                absolute_end = start + generation_match.end()
                insertions.append((absolute_start, absolute_end,
                                   ' data-remarkable-generation="{}"'.format(generation)))
            else:
                insertions.append((end - 1, end - 1,
                                   ' data-remarkable-generation="{}"'.format(generation)))
        if name == "body":
            in_body = True
            if not re.search(r"\sdata-remarkable-generation\s*=", tag_text, re.I):
                insertions.append((end - 1, end - 1,
                                   ' data-remarkable-generation="{}"'.format(generation)))
            index = end
            continue
        if in_body and name == "template":
            template_depth += 1
        if in_body and not template_depth and name not in _HTML_NONVISUAL:
            line = _line_number(newlines, start)
            attributes = []
            if not re.search(r"\sdata-source-line\s*=", tag_text, re.I):
                attributes.append('data-source-line="{}"'.format(line))
            if name == "pre":
                closing_pre = re.search(r"(?is)</\s*pre\s*>", source[end:])
                closing_offset = end + closing_pre.start() if closing_pre else end
                end_line = _line_number(newlines, closing_offset) if closing_pre else line
                if not re.search(r"\sdata-source-end-line\s*=", tag_text, re.I):
                    attributes.append('data-source-end-line="{}"'.format(end_line))
                content = source[end:closing_offset]
                if content:
                    first_content = end + len(content) - len(content.lstrip())
                    last_content = end + len(content.rstrip()) - 1
                    content_line = _line_number(newlines, first_content)
                    content_end_line = _line_number(newlines, max(first_content, last_content))
                    if not re.search(r"\sdata-source-content-line\s*=", tag_text, re.I):
                        attributes.append('data-source-content-line="{}"'.format(content_line))
                        attributes.append('data-source-content-end-line="{}"'.format(content_end_line))
            if attributes:
                position = end - 2 if tag_text.rstrip().endswith("/>") else end - 1
                insertions.append((position, position, " " + " ".join(attributes)))
        if name in ("script", "style", "pre", "textarea") and not tag_text.rstrip().endswith("/>"):
            raw_tag = name
        index = end
    result = source
    for start, end, replacement in sorted(insertions, reverse=True):
        result = result[:start] + replacement + result[end:]
    return result
