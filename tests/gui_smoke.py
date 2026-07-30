#!/usr/bin/python3
"""Broadway/Xvfb smoke test; all desktop state is isolated in a temp directory."""

import json
import os
import tempfile
import time
import sys
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY))
sys.path.insert(0, str(REPOSITORY / "remarkable"))
sys.path.insert(0, str(REPOSITORY / "remarkable_lib"))
_state = tempfile.TemporaryDirectory()
root = Path(_state.name)
for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME"):
    path = root / name.lower()
    path.mkdir()
    os.environ[name] = str(path)

import gi  # noqa: E402
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402
from remarkable.RemarkableWindow import RemarkableWindow  # noqa: E402
from remarkable.storage import SettingsStore  # noqa: E402


def spin_until(predicate, timeout=8):
    deadline = time.monotonic() + timeout
    context = GLib.MainContext.default()
    while time.monotonic() < deadline:
        while context.pending():
            context.iteration(False)
        if predicate():
            return True
        time.sleep(0.02)
    return False


def evaluate(view, script):
    state = {"done": False, "value": None, "error": None}

    def finished(webview, result, _data):
        try:
            state["value"] = webview.evaluate_javascript_finish(result).to_string()
        except Exception as error:  # surfaced by the assertion below
            state["error"] = error
        state["done"] = True

    view.evaluate_javascript(script, -1, None, None, None, finished, None)
    assert spin_until(lambda: state["done"]), "JavaScript evaluation timed out"
    assert state["error"] is None, state["error"]
    return state["value"]


def main():
    window = RemarkableWindow()
    window.show_all()
    icon_theme = Gtk.IconTheme.get_default()
    for icon_name in ("document-new-symbolic", "document-open-symbolic",
                      "document-save-symbolic", "edit-undo-symbolic",
                      "edit-redo-symbolic", "format-text-bold-symbolic",
                      "format-text-italic-symbolic", "format-text-strikethrough-symbolic",
                      "insert-image-symbolic", "insert-link-symbolic",
                      "appointment-new-symbolic", "format-text-smaller-symbolic",
                      "format-text-larger-symbolic", "zoom-in-symbolic", "zoom-out-symbolic"):
        assert icon_theme.has_icon(icon_name), "missing theme icon: " + icon_name
    assert window.notebook.get_style_context().has_class("remarkable-notebook")
    window.check_settings()
    first = window.active_document
    source = "\n\n".join("# Heading {}\n\nParagraph {}".format(i, i) for i in range(80))
    first.text_buffer.set_text(source)
    window.update_live_preview(None)
    assert spin_until(lambda: first.preview_ready), "preview did not finish loading"
    preview_state = json.loads(evaluate(
        first.live_preview,
        "JSON.stringify({markers: document.querySelectorAll('[data-source-line]').length, "
        "sync: typeof window.remarkableScrollToLine})"))
    assert preview_state["markers"] >= 100
    assert preview_state["sync"] == "function"

    second = window.new_document()
    second.text_buffer.set_text("# Second tab")
    initial_preview_zoom = second.live_preview.get_zoom_level()
    window.set_editor_zoom(1.5)
    first_size = first.editor_font_description.get_size()
    assert first_size == second.editor_font_description.get_size()
    assert second.live_preview.get_zoom_level() == initial_preview_zoom
    window.zoom_in()
    assert second.live_preview.get_zoom_level() != initial_preview_zoom
    assert first.editor_font_description.get_size() == first_size
    third = window.new_document()
    assert third.editor_font_description.get_size() == first_size
    assert window.set_editor_zoom(0.1) == 0.5
    assert window.set_editor_zoom(9.0) == 3.0
    window.font = "Serif Bold Italic 12"
    window.set_editor_zoom(1.5)
    description = first.editor_font_description
    assert description.get_family() == "Serif"
    assert description.get_weight() >= Pango.Weight.BOLD
    assert description.get_style() == Pango.Style.ITALIC
    assert description.get_size() == 18 * Pango.SCALE
    reloaded = SettingsStore(config_home=os.environ["XDG_CONFIG_HOME"],
                             legacy_path=root / "missing")
    assert reloaded.load()["editor-zoom"] == 1.5
    assert window.toolbutton_editor_zoom_out.get_tooltip_text() == "Decrease editor text size"
    assert window.toolbutton_editor_zoom_in.get_tooltip_text() == "Increase editor text size"
    assert window.toolbutton_editor_zoom_out.get_accessible().get_name() == "Decrease editor text size"
    assert window.toolbutton_editor_zoom_in.get_accessible().get_name() == "Increase editor text size"
    assert window.builder.get_object("toolbutton_zoom_out").get_tooltip_text() == "Decrease preview zoom"
    assert window.builder.get_object("toolbutton_zoom_in").get_tooltip_text() == "Increase preview zoom"
    window.notebook.set_current_page(window.notebook.page_num(first.paned))
    assert spin_until(lambda: window.active_document is first), (window.notebook.get_current_page(), window.notebook.page_num(first.paned), window.notebook.get_n_pages())
    first.pending_source_line = 75
    window._flush_source_sync(first)
    scroll_state = json.loads(evaluate(
        first.live_preview,
        "(function(){var called=window.remarkableScrollToLine(75);return JSON.stringify("
        "{called:called,anchors:window.remarkableAnchorSnapshot().length,y:window.scrollY,"
        "height:document.documentElement.scrollHeight,viewport:window.innerHeight});}())"))
    # Broadway reports synthetic negative viewport geometry without a browser
    # client. Real geometry is covered by webkit_geometry_integration.py.
    if scroll_state["anchors"]:
        assert scroll_state["called"], scroll_state
    assert second.source_sync_timeout is None

    # Exercise WebKit's script-message bridge directly; Broadway cannot provide
    # trustworthy pointer coordinates for a synthetic MouseEvent.
    message_received = {"value": False, "payload": None, "selected": None,
                        "active": None}
    original_message_handler = window._preview_message
    def capture_message(document, result):
        message_received["value"] = True
        message_received["payload"] = result.get_js_value().to_string()
        message_received["active"] = window.active_document is document
        original_message_handler(document, result)
        message_received["selected"] = document.text_buffer.get_selection_bounds()
    window._preview_message = capture_message
    evaluate(first.live_preview,
             "window.webkit.messageHandlers.sourceLine.postMessage("
             "JSON.stringify({line:5,generation:" + str(first.render_generation) + ",previewScrollY:window.scrollY}));'posted';")
    assert spin_until(lambda: message_received["value"]), "script message was not received"
    assert spin_until(lambda: bool(first.text_buffer.get_selection_bounds())), message_received
    selection = first.text_buffer.get_selection_bounds()
    assert selection and selection[0].get_line() == 4
    assert Path(os.environ["XDG_CONFIG_HOME"]) in window.settings_store.path.parents
    print("isolated GUI preview/tab smoke test OK")
    window.destroy()


if __name__ == "__main__":
    main()
