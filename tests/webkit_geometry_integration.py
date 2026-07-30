#!/usr/bin/python3
"""Real WebKitGTK/X11 geometry integration test.

Run with ``DISPLAY`` set to a real X server or Xvfb. This intentionally does
not accept the Broadway backend because Broadway has synthetic negative viewport
geometry when no browser client is attached.
"""

import json
import os
import sys
import tempfile
import time
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPOSITORY), str(REPOSITORY / "remarkable"),
                str(REPOSITORY / "remarkable_lib")]
_state = tempfile.TemporaryDirectory()
root = Path(_state.name)
for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME"):
    path = root / name.lower()
    path.mkdir()
    os.environ[name] = str(path)

import gi  # noqa: E402
gi.require_version("Gtk", "3.0")
from gi.repository import GLib  # noqa: E402
from remarkable.RemarkableWindow import RemarkableWindow  # noqa: E402

FIXTURES = REPOSITORY / "tests" / "fixtures"


def spin_until(predicate, timeout=10):
    deadline = time.monotonic() + timeout
    context = GLib.MainContext.default()
    while time.monotonic() < deadline:
        while context.pending():
            context.iteration(False)
        if predicate():
            return True
        time.sleep(0.01)
    return False


def evaluate(view, script):
    state = {"done": False, "value": None, "error": None}

    def finished(webview, result, _data):
        try:
            state["value"] = webview.evaluate_javascript_finish(result).to_string()
        except Exception as error:
            state["error"] = error
        state["done"] = True

    view.evaluate_javascript(script, -1, None, None, None, finished, None)
    assert spin_until(lambda: state["done"]), "JavaScript evaluation timed out"
    assert state["error"] is None, state["error"]
    return state["value"]


def load_source(window, path):
    document = window.active_document
    document.name = str(path)
    document.text_buffer.set_text(path.read_text(encoding="utf-8"))
    window.update_live_preview(None)
    assert spin_until(lambda: document.preview_ready)
    spin_until(lambda: False, timeout=1.5)  # allow document-end scripts and fonts to run
    self_test = evaluate(document.live_preview, "typeof window.remarkableRebuildAnchors")
    assert self_test == "function", self_test
    evaluate(document.live_preview, "window.remarkableRebuildAnchors();'ready';")
    return document


def click_id(window, document, element_id, expected_line):
    document.text_buffer.place_cursor(document.text_buffer.get_start_iter())
    script = """
      (function () {
        var element = document.getElementById(%s);
        element.scrollIntoView({block: 'center'});
        var rect = element.getBoundingClientRect();
        var x = rect.left + rect.width / 2;
        var y = rect.top + rect.height / 2;
        var hit = document.elementFromPoint(x, y);
        var mapped = window.remarkableSourceAtPoint(x, y);
        element.dispatchEvent(new MouseEvent('click', {
          bubbles: true, clientX: x, clientY: y
        }));
        return JSON.stringify({mapped: mapped, hit: hit && hit.tagName.toLowerCase(),
                               rect: {x: rect.x, y: rect.y, width: rect.width,
                                      height: rect.height}});
      }())
    """ % json.dumps(element_id)
    result = json.loads(evaluate(document.live_preview, script))
    assert result["mapped"]["line"] == expected_line, result
    assert result["rect"]["width"] > 0 and result["rect"]["height"] > 0, result
    assert spin_until(lambda: bool(document.text_buffer.get_selection_bounds()))
    assert document.text_buffer.get_selection_bounds()[0].get_line() == expected_line - 1


def main():
    if not os.environ.get("DISPLAY"):
        raise SystemExit("DISPLAY is required; use a real X server or Xvfb")
    if os.environ.get("GDK_BACKEND") == "broadway":
        raise SystemExit("Broadway is not valid for this geometry integration test")

    window = RemarkableWindow()
    window.resize(1200, 800)
    window.show_all()
    window.check_settings()
    html = load_source(window, FIXTURES / "full-document.html")

    anchors = json.loads(evaluate(
        html.live_preview, "JSON.stringify(window.remarkableAnchorSnapshot())"))
    lines = [anchor["line"] for anchor in anchors]
    assert min(lines) == 65, anchors[:5]
    assert not any(line < 65 for line in lines)
    assert 69 not in lines  # display:none body element
    assert [line for line in (66, 71, 79) if line in lines] == [66, 71, 79]
    section_y = {anchor["line"]: anchor["y"] for anchor in anchors
                 if anchor["line"] in (66, 71, 79)}
    assert section_y[66] < section_y[71] < section_y[79], section_y

    # Nonvisual head lines clamp to the first visible anchor. Body sections use
    # their measured DOM positions, including the cards' very different height.
    positions = json.loads(evaluate(html.live_preview, """
      (function () {
        function at(line) { window.remarkableScrollToLine(line); return window.scrollY; }
        return JSON.stringify({head: at(40), first: at(66), second: at(71), third: at(79)});
      }())
    """))
    assert positions["head"] <= positions["first"] + 1, positions
    assert positions["second"] > positions["first"] + 200, positions
    assert positions["third"] > positions["second"] + 200, positions

    click_id(window, html, "first", 66)
    click_id(window, html, "second", 71)
    pre_lines = json.loads(evaluate(html.live_preview, """
      (function () {
        var element = document.querySelector('pre');
        element.scrollIntoView({block: 'center'});
        var rect = element.getBoundingClientRect();
        return JSON.stringify([0.1, 0.4, 0.7, 0.95].map(function (ratio) {
          return window.remarkableSourceAtPoint(rect.left + rect.width / 2,
            rect.top + rect.height * ratio).line;
        }));
      }())
    """))
    assert pre_lines == [74, 75, 76, 77], pre_lines
    old_generation = html.render_generation
    html.text_buffer.insert(html.text_buffer.get_end_iter(), " ")
    window.update_live_preview(None)
    assert spin_until(lambda: html.preview_ready and html.render_generation > old_generation)
    html.text_buffer.place_cursor(html.text_buffer.get_start_iter())
    evaluate(html.live_preview,
             "window.webkit.messageHandlers.sourceLine.postMessage(JSON.stringify("
             "{line:79,generation:%d,previewScrollY:window.scrollY}));'stale';" % old_generation)
    spin_until(lambda: False, timeout=0.15)
    assert not html.text_buffer.get_selection_bounds(), "stale click message was accepted"
    click_id(window, html, "third", 79)

    feedback = load_source(window, FIXTURES / "preview-click-feedback.html")
    click_result = json.loads(evaluate(feedback.live_preview, """
      (function () {
        var element = document.getElementById('important');
        element.scrollIntoView({block: 'center'});
        var before = window.scrollY;
        var rect = element.getBoundingClientRect();
        var x = rect.left + rect.width / 2, y = rect.top + rect.height / 2;
        element.dispatchEvent(new MouseEvent('click', {
          bubbles: true, clientX: x, clientY: y
        }));
        return JSON.stringify({before: before,
          mapped: window.remarkableSourceAtPoint(x, y).line});
      }())
    """))
    assert click_result["mapped"] == 388, click_result
    assert spin_until(lambda: bool(feedback.text_buffer.get_selection_bounds()))
    assert feedback.text_buffer.get_selection_bounds()[0].get_line() == 387
    assert feedback.editor_scroll_origin == "preview-click"
    assert spin_until(lambda: not feedback.sync_suppressed, timeout=3)
    assert feedback.editor_scroll_origin is None
    after_click_y = float(evaluate(feedback.live_preview, "String(window.scrollY)"))
    assert abs(after_click_y - click_result["before"]) <= 2, (click_result, after_click_y)
    editor_top = window._top_visible_source_line(feedback)
    assert editor_top < 388 and editor_top > 340, editor_top

    # Once click-origin scrolling settles, an ordinary editor scroll immediately
    # drives the preview again.
    feedback.text_view.scroll_to_iter(
        feedback.text_buffer.get_iter_at_line(100), 0.0, True, 0.0, 0.0)
    spin_until(lambda: False, timeout=0.4)
    manual_scroll_y = float(evaluate(feedback.live_preview, "String(window.scrollY)"))
    assert manual_scroll_y < after_click_y - 500, (manual_scroll_y, after_click_y)

    markdown_doc = window.new_document()
    window.notebook.set_current_page(window.notebook.page_num(markdown_doc.paned))
    markdown_doc = load_source(window, FIXTURES / "complex-markdown.md")
    markdown_anchors = json.loads(evaluate(
        markdown_doc.live_preview, "JSON.stringify(window.remarkableAnchorSnapshot())"))
    markdown_lines = {anchor["line"] for anchor in markdown_anchors}
    assert 1 not in markdown_lines and 12 not in markdown_lines
    assert {7, 9, 14, 15, 18, 21, 26}.issubset(markdown_lines), markdown_lines
    markdown_clicks = json.loads(evaluate(markdown_doc.live_preview, """
      (function () {
        function sourceFor(element, ratio) {
          element.scrollIntoView({block: 'center'});
          var rect = element.getBoundingClientRect();
          return window.remarkableSourceAtPoint(rect.left + rect.width / 2,
            rect.top + rect.height * ratio).line;
        }
        return JSON.stringify({secondItem: sourceFor(document.querySelectorAll('li')[1], 0.5),
          code: sourceFor(document.querySelector('pre'), 0.75),
          table: sourceFor(document.querySelector('table'), 0.6)});
      }())
    """))
    assert markdown_clicks["secondItem"] == 15, markdown_clicks
    assert markdown_clicks["code"] == 28, markdown_clicks
    assert markdown_clicks["table"] in (21, 23, 24), markdown_clicks

    assert Path(os.environ["XDG_CONFIG_HOME"]) in window.settings_store.path.parents
    print("real WebKitGTK geometry, pointer and generation integration test OK")
    window.destroy()


if __name__ == "__main__":
    main()
