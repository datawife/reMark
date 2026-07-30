#!usr/bin/python3

### BEGIN LICENSE
# Copyright (C) 2024 <Jamie McGowan> <jamiemcgowan.dev@gmail.com>
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in
# all copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
# THE SOFTWARE.
### END LICENSE

import gi
gi.require_version('Gtk', '3.0')
gi.require_version('GtkSource', '3.0')
gi.require_version('WebKit2', '4.1')

from bs4 import BeautifulSoup
from gi.repository import Gdk, GLib, Gtk, GtkSource, Pango, WebKit2
from locale import gettext as _
from urllib.parse import urlparse
from urllib.request import urlopen
import json
import math
import markdown
import os
import pdfkit
import re, subprocess, datetime, webbrowser, _thread, sys, locale
import tempfile
import traceback
from remarkable import styles
import unicodedata
from remarkable.findBar import FindBar

# Check if gtkspellcheck is installed
try:
    from gtkspellcheck import SpellChecker
    spellcheck_enabled = True
except:
    print("*Spellchecking not enabled.\n*To enable spellchecking install pygtkspellcheck\n*https://pypi.python.org/pypi/pygtkspellcheck/")
    spellcheck_enabled = False

import logging
logger = logging.getLogger('remarkable')

# Ignore the harmless GTK startup warning retained by older dependencies.

from remarkable_lib import Window, remarkableconfig

from remarkable.markdown.extensions.Highlighting import Highlighting
from remarkable.markdown.extensions.Strikethrough import Strikethrough
from remarkable.markdown.extensions.Checklist import Checklist
from remarkable.markdown.extensions.Superscript import Superscript
from remarkable.markdown.extensions.Subscript import Subscript
from remarkable.markdown.extensions.AutoLink import AutoLink
from remarkable.markdown.extensions.MathJax import MathJax

from remarkable.AboutRemarkableDialog import AboutRemarkableDialog
from remarkable.storage import SettingsStore, normalize_path
from remarkable.source_map import (
    PREVIEW_SCRIPT, annotate_html_document, annotate_markdown_html,
    is_full_html_document, markdown_render_source,
)

app_version = 1.97 # Remarkable Mint/Noble fork version
SYNC_DEBUG = os.environ.get("REMARKABLE_SYNC_DEBUG", "").lower() in ("1", "true", "yes")
EDITOR_ZOOM_MIN = 0.5
EDITOR_ZOOM_MAX = 3.0
EDITOR_ZOOM_STEP = 0.1


class DocumentTab:
    """All widgets and mutable state belonging to one document."""

    def __init__(self, owner, path=None, text=""):
        self.owner = owner
        self.name = path or "Untitled"
        self.editor_position = 0
        self.preview_timeout = None
        self.source_sync_timeout = None
        self.highlight_timeout = None
        self.pending_source_line = 1
        self.preview_ready = False
        self.preview_dirty = True
        self.render_generation = 0
        self.sync_suppression_token = 0
        self.sync_suppressed = False
        self.sync_settle_timeout = None
        self.sync_settle_cycles = 0
        self.sync_stable_cycles = 0
        self.sync_last_adjustment = None
        self.preserved_preview_y = None
        self.editor_scroll_origin = None
        self.text_buffer = GtkSource.Buffer()
        self.language_manager = GtkSource.LanguageManager()
        language = self.language_manager.get_language("markdown")
        self.text_buffer.set_language(language)
        self.text_buffer.set_highlight_matching_brackets(True)
        self.text_view = GtkSource.View.new_with_buffer(self.text_buffer)
        self.text_view.set_show_line_numbers(True)
        self.text_view.set_auto_indent(True)
        self.text_view.set_wrap_mode(Gtk.WrapMode.WORD)
        self.text_view.connect("key-press-event", owner.cursor_ctrl_arrow_rtl_fix)
        self.text_view.connect(
            "scroll-event", lambda view, event: owner._manual_editor_scroll(self, event))
        self.content_manager = WebKit2.UserContentManager()
        self.content_manager.register_script_message_handler("sourceLine")
        self.content_manager.connect(
            "script-message-received::sourceLine",
            lambda manager, result: owner._preview_message(self, result))
        script = WebKit2.UserScript.new(
            PREVIEW_SCRIPT, WebKit2.UserContentInjectedFrames.TOP_FRAME,
            WebKit2.UserScriptInjectionTime.END, None, None)
        self.content_manager.add_script(script)
        self.live_preview = WebKit2.WebView.new_with_user_content_manager(
            self.content_manager)
        self.live_preview.connect(
            "load-changed", lambda view, event: owner._preview_load_changed(self, event))
        self.scrolledwindow_text_view = Gtk.ScrolledWindow()
        self.scrolledwindow_text_view.add(self.text_view)
        self.scrolledwindow_live_preview = Gtk.ScrolledWindow()
        self.scrolledwindow_live_preview.add(self.live_preview)
        self.paned = Gtk.Paned.new(Gtk.Orientation.HORIZONTAL)
        self.paned.set_position(512)
        self.paned.pack1(self.scrolledwindow_text_view, True, False)
        self.paned.pack2(self.scrolledwindow_live_preview, True, False)
        self.undo_manager = self.text_buffer.get_undo_manager()
        self.label = Gtk.Label()
        self.tab_widget = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        self.tab_widget.pack_start(self.label, True, True, 0)
        close = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.MENU)
        close.set_relief(Gtk.ReliefStyle.NONE)
        close.set_focus_on_click(False)
        close.set_tooltip_text("Close tab")
        close.connect("clicked", lambda _button: owner.close_document(self))
        self.tab_widget.pack_start(close, False, False, 0)
        self.tab_widget.show_all()
        self.text_buffer.begin_not_undoable_action()
        self.text_buffer.set_text(text)
        self.text_buffer.end_not_undoable_action()
        self.text_buffer.set_modified(False)
        self.update_label()

    @property
    def display_name(self):
        return os.path.basename(self.name) if self.name != "Untitled" else "Untitled"

    def update_label(self):
        marker = "● " if self.text_buffer.get_modified() else ""
        self.label.set_text(marker + self.display_name)
        self.label.set_tooltip_text(self.name)

    def is_reusable(self):
        return (self.name == "Untitled" and not self.text_buffer.get_modified()
                and self.text_buffer.get_char_count() == 0)


class RemarkableWindow(Window):
    __gtype_name__ = "RemarkableWindow"
    
    def finish_initializing(self, builder): # pylint: disable=E1002
        """Set up the main window"""
        super(RemarkableWindow, self).finish_initializing(builder)

        self.AboutDialog = AboutRemarkableDialog

        self.settings = Gtk.Settings.get_default()

        self.is_fullscreen = False
        self.zoom_steps = 0.1
        self.editor_zoom = 1.0
        self.font = "Sans 10"
        self.editor_position = 0
        self.settings_store = SettingsStore()
        self.path = str(self.settings_store.path.parent)
        self.settings_path = str(self.settings_store.path)
        self.media_path = remarkableconfig.get_data_path() + os.path.sep + "media" + os.path.sep
        self.name = "Untitled"

        self.default_html_start = '<!doctype HTML><html><head><meta charset="utf-8"><title>Made with Remarkable!</title><link rel="stylesheet" href="' + self.media_path + 'highlightjs.default.min.css">'
        self.default_html_start += "<style type='text/css'>" + styles.get() + "</style>"
        self.default_html_start += "</head><body id='MathPreviewF'>"
        self.default_html_end = '<script src="' + self.media_path + 'highlight.min.js"></script><script>hljs.initHighlightingOnLoad();</script><script type="text/javascript" src="https://cdnjs.cloudflare.com/ajax/libs/mathjax/2.7.2/MathJax.js?config=TeX-AMS-MML_HTMLorMML"></script><script type="text/javascript">MathJax.Hub.Config({"showProcessingMessages" : false,"messageStyle" : "none","tex2jax": { inlineMath: [ [ "$", "$" ] ] }});</script></body></html>'
        self.remarkable_settings = {}

        self.default_extensions = ['markdown.extensions.extra']
        self.default_extensions += ['remarkable.markdown.extensions.Highlighting:Highlighting']
        self.default_extensions += ['remarkable.markdown.extensions.AutoLink:AutoLink']
        self.default_extensions += ['markdown.extensions.toc']
        self.default_extensions += ['markdown.extensions.smarty']
        self.default_extensions += ['remarkable.markdown.extensions.Strikethrough:Strikethrough']
        self.default_extensions += ['remarkable.markdown.extensions.Checklist:Checklist']
        self.default_extensions += ['remarkable.markdown.extensions.Superscript:Superscript']
        self.default_extensions += ['remarkable.markdown.extensions.Subscript:Subscript']
        self.default_extensions += ['remarkable.markdown.extensions.MathJax:MathJax']


        self.safe_extensions = ['markdown.extensions.extra']
        self.pdf_error_warning = False

        self.window = self.builder.get_object("remarkable_window")
        self._load_application_css()
        self.window.connect("delete-event", self.window_delete_event)
        self.window.connect("key-press-event", self.on_window_key_press)
        self.documents = []
        old_paned = self.builder.get_object("paned")
        container = old_paned.get_parent()
        container.remove(old_paned)
        self.notebook = Gtk.Notebook()
        self.notebook.get_style_context().add_class("remarkable-notebook")
        self.notebook.set_scrollable(True)
        self.notebook.set_show_border(False)
        self.notebook.connect("switch-page", self.on_switch_page)
        container.pack_start(self.notebook, True, True, 0)
        container.reorder_child(self.notebook, 2)

        self.toolbar = self.builder.get_object("toolbar")
        self.toolbutton_undo = self.builder.get_object("toolbutton_undo")
        self.toolbutton_undo.set_sensitive(False)
        self.toolbutton_redo = self.builder.get_object("toolbutton_redo")
        self.toolbutton_redo.set_sensitive(False)
        icon_theme = Gtk.IconTheme.get_default()
        icon_theme.append_search_path(
            os.path.join(remarkableconfig.get_data_path(), "icons"))
        self.builder.get_object("image_editor_zoom_out").set_from_icon_name(
            "format-text-smaller-symbolic", Gtk.IconSize.LARGE_TOOLBAR)
        self.builder.get_object("image_editor_zoom_in").set_from_icon_name(
            "format-text-larger-symbolic", Gtk.IconSize.LARGE_TOOLBAR)
        self.toolbutton_editor_zoom_out = self.builder.get_object("toolbutton_editor_zoom_out")
        self.toolbutton_editor_zoom_in = self.builder.get_object("toolbutton_editor_zoom_in")
        self.toolbutton_editor_zoom_out.get_accessible().set_name(
            "Decrease editor text size")
        self.toolbutton_editor_zoom_in.get_accessible().set_name(
            "Increase editor text size")

        self.statusbar = self.builder.get_object("statusbar")
        self.context_id = self.statusbar.get_context_id("main status bar")

        self.clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        self.wrap_box = self.builder.get_object("wrap_box")
        self.find_entry = self.builder.get_object("find_entry")
        self.replace_entry = self.builder.get_object("replace_entry")
        match_case = self.builder.get_object("match_case")
        whole_word = self.builder.get_object("whole_word")
        regex = self.builder.get_object("regex")
        findbar = self.builder.get_object('findbar')
        self.findbar = FindBar(findbar, self.wrap_box, self.find_entry, self.replace_entry,
                               match_case, whole_word, regex)
        self.temp_file_list = []
        self._quitting = False
        self._build_recent_menu()
        self.new_document()

    def _load_application_css(self):
        css_path = os.path.join(remarkableconfig.get_data_path(), "ui", "remarkable.css")
        self.application_css = Gtk.CssProvider()
        try:
            self.application_css.load_from_path(css_path)
        except GLib.Error as error:
            logger.error("Unable to load application CSS %s: %s", css_path, error)
            return
        screen = Gdk.Screen.get_default()
        if screen is not None:
            Gtk.StyleContext.add_provider_for_screen(
                screen, self.application_css,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def _bind_document(self, document):
        """Expose the active document through legacy action attributes."""
        self.active_document = document
        for name in ("name", "editor_position", "text_buffer", "text_view",
                     "live_preview", "scrolledwindow_text_view",
                     "scrolledwindow_live_preview", "paned", "undo_manager"):
            setattr(self, name, getattr(document, name))
        self.findbar.set_text_view(document.text_view)
        self.window.set_title("Remarkable: " + document.display_name)
        self.can_undo_changed(None)
        self.can_redo_changed(None)

    def new_document(self):
        document = DocumentTab(self)
        if self.remarkable_settings:
            document.text_view.set_show_line_numbers(
                self.remarkable_settings.get("line-numbers", True))
            document.text_view.set_wrap_mode(
                Gtk.WrapMode.WORD if self.remarkable_settings.get("word-wrap", True)
                else Gtk.WrapMode.NONE)
            document.live_preview.set_zoom_level(
                self.remarkable_settings.get("zoom-level", 1))
            if self.remarkable_settings.get("vertical", False):
                document.paned.set_orientation(Gtk.Orientation.VERTICAL)
            if not self.remarkable_settings.get("live-preview", True):
                document.paned.remove(document.scrolledwindow_live_preview)
                document.live_preview.set_visible(False)
        self._apply_editor_font(document)
        if spellcheck_enabled:
            try:
                document.spellchecker = SpellChecker(
                    document.text_view, locale.getlocale()[0])
            except Exception as error:
                logger.warning("Spell checking could not be enabled: %s", error)
        document.text_buffer.connect("changed", lambda _buffer: self._document_changed(document))
        document.undo_manager.connect("can-undo-changed", lambda _manager: self._history_changed(document))
        document.undo_manager.connect("can-redo-changed", lambda _manager: self._history_changed(document))
        document.tv_scrolled = document.scrolledwindow_text_view.get_vadjustment().connect(
            "value-changed", lambda adjustment: self._document_scrolled(document, adjustment))
        self.documents.append(document)
        page = self.notebook.append_page(document.paned, document.tab_widget)
        self.notebook.set_tab_reorderable(document.paned, True)
        document.paned.show_all()
        self.notebook.set_current_page(page)
        self._bind_document(document)
        document.text_view.grab_focus()
        self._schedule_preview(document)
        return document

    def _history_changed(self, document):
        if getattr(self, "active_document", None) is document:
            self.can_undo_changed(None)
            self.can_redo_changed(None)

    def _document_changed(self, document):
        document.update_label()
        document.preview_dirty = True
        if getattr(self, "active_document", None) is not document:
            return
        self.window.set_title(("*" if document.text_buffer.get_modified() else "")
                              + "Remarkable: " + document.display_name)
        if self.statusbar.get_visible():
            self.update_status_bar(self)
        self._schedule_preview(document)

    def _schedule_preview(self, document):
        if document.preview_timeout is not None:
            GLib.source_remove(document.preview_timeout)
        document.preview_timeout = GLib.timeout_add(250, self._render_document, document)

    def _render_document(self, document):
        document.preview_timeout = None
        if (getattr(self, "active_document", None) is document
                and document.live_preview.get_visible()):
            self.update_live_preview(self)
        return GLib.SOURCE_REMOVE

    def _document_scrolled(self, document, adjustment):
        if getattr(self, "active_document", None) is not document:
            return
        if document.sync_suppressed:
            self._restore_preserved_preview(document)
            return
        document.pending_source_line = self._top_visible_source_line(document)
        if document.source_sync_timeout is None:
            document.source_sync_timeout = GLib.timeout_add(
                45, self._flush_source_sync, document)

    def _manual_editor_scroll(self, document, event):
        """A real wheel/touchpad event immediately ends click-origin suppression."""
        if document.sync_suppressed:
            self._end_preview_click_scroll(
                document, document.sync_suppression_token, restore=False)
        return False

    def _begin_preview_click_scroll(self, document, preview_y):
        document.sync_suppression_token += 1
        token = document.sync_suppression_token
        document.sync_suppressed = True
        document.editor_scroll_origin = "preview-click"
        document.preserved_preview_y = preview_y
        document.sync_settle_cycles = 0
        document.sync_stable_cycles = 0
        adjustment = document.scrolledwindow_text_view.get_vadjustment()
        document.sync_last_adjustment = adjustment.get_value()
        if document.source_sync_timeout is not None:
            GLib.source_remove(document.source_sync_timeout)
            document.source_sync_timeout = None
        if document.sync_settle_timeout is not None:
            GLib.source_remove(document.sync_settle_timeout)
        document.sync_settle_timeout = GLib.timeout_add(
            16, self._settle_preview_click_scroll, document, token)
        self._restore_preserved_preview(document)
        return token

    def _restore_preserved_preview(self, document):
        if (document.preserved_preview_y is None or not document.preview_ready
                or getattr(self, "active_document", None) is not document):
            return
        document.live_preview.run_javascript(
            "window.scrollTo(0, {});".format(document.preserved_preview_y),
            None, None, None)

    def _settle_preview_click_scroll(self, document, token):
        if not document.sync_suppressed or token != document.sync_suppression_token:
            document.sync_settle_timeout = None
            return GLib.SOURCE_REMOVE
        adjustment = document.scrolledwindow_text_view.get_vadjustment()
        value = adjustment.get_value()
        document.sync_settle_cycles += 1
        if (document.sync_last_adjustment is not None
                and abs(value - document.sync_last_adjustment) < 0.25):
            document.sync_stable_cycles += 1
        else:
            document.sync_stable_cycles = 0
            document.sync_last_adjustment = value
        self._restore_preserved_preview(document)
        # Stability, rather than elapsed time alone, ends suppression. The bound
        # prevents a broken adjustment from leaving a tab suppressed forever.
        if document.sync_stable_cycles >= 4 or document.sync_settle_cycles >= 40:
            self._end_preview_click_scroll(
                document, token, restore=True, from_settle=True)
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def _end_preview_click_scroll(self, document, token, restore=True,
                                  from_settle=False):
        if token != document.sync_suppression_token:
            return
        if restore:
            self._restore_preserved_preview(document)
        timeout = document.sync_settle_timeout
        if timeout is not None and not from_settle:
            GLib.source_remove(timeout)
        document.sync_settle_timeout = None
        document.sync_suppressed = False
        document.editor_scroll_origin = None
        document.preserved_preview_y = None

    @staticmethod
    def _top_visible_source_line(document):
        try:
            visible = document.text_view.get_visible_rect()
            line_iter, _line_top = document.text_view.get_line_at_y(visible.y)
            return line_iter.get_line() + 1
        except (TypeError, AttributeError):
            cursor = document.text_buffer.get_iter_at_mark(document.text_buffer.get_insert())
            return cursor.get_line() + 1

    def _flush_source_sync(self, document):
        document.source_sync_timeout = None
        if (getattr(self, "active_document", None) is not document
                or not document.preview_ready or not document.live_preview.get_visible()):
            return GLib.SOURCE_REMOVE
        line = max(1, min(document.pending_source_line,
                          document.text_buffer.get_line_count()))
        if SYNC_DEBUG:
            logger.debug("Preview sync generation=%s editor_top_line=%s",
                         document.render_generation, line)
        document.live_preview.run_javascript(
            "window.remarkableScrollToLine({});".format(line), None, None, None)
        return GLib.SOURCE_REMOVE

    def _preview_load_changed(self, document, event):
        if event != WebKit2.LoadEvent.FINISHED:
            return
        document.preview_ready = True
        document.pending_source_line = self._top_visible_source_line(document)
        if SYNC_DEBUG:
            document.live_preview.run_javascript(
                "window.remarkableSyncDebug=true;window.remarkableRebuildAnchors();",
                None, None, None)
        if getattr(self, "active_document", None) is document:
            if document.source_sync_timeout is not None:
                GLib.source_remove(document.source_sync_timeout)
            document.source_sync_timeout = GLib.timeout_add(
                30, self._flush_source_sync, document)

    def _preview_message(self, document, result):
        if getattr(self, "active_document", None) is not document:
            return
        try:
            payload = json.loads(result.get_js_value().to_string())
            line = int(payload.get("line"))
            generation = int(payload.get("generation"))
            preview_y = float(payload.get("previewScrollY"))
        except (AttributeError, TypeError, ValueError, json.JSONDecodeError):
            logger.warning("Ignored invalid preview source-line message")
            return
        if generation != document.render_generation:
            if SYNC_DEBUG:
                logger.debug("Ignored stale preview click generation=%s current=%s",
                             generation, document.render_generation)
            return
        if line < 1 or line > document.text_buffer.get_line_count():
            logger.warning("Ignored out-of-range preview source line: %s", line)
            return
        if SYNC_DEBUG:
            logger.debug("Preview click generation=%s tag=%s document_y=%s source_line=%s",
                         generation, payload.get("tag"), payload.get("documentY"), line)
        href = payload.get("href")
        if isinstance(href, str) and urlparse(href).scheme in ("http", "https", "mailto"):
            webbrowser.open_new_tab(href)
        if not math.isfinite(preview_y) or preview_y < 0:
            logger.warning("Ignored invalid preview scroll position: %s", preview_y)
            return
        self._locate_source_line(document, line, preview_y)

    def _locate_source_line(self, document, line, preview_y):
        self._begin_preview_click_scroll(document, preview_y)
        start = document.text_buffer.get_iter_at_line(line - 1)
        end = start.copy()
        if not end.forward_line():
            end = document.text_buffer.get_end_iter()
        document.text_buffer.select_range(start, end)
        document.text_view.scroll_to_iter(start, 0.15, True, 0.5, 0.5)
        document.text_view.grab_focus()
        if document.highlight_timeout is not None:
            GLib.source_remove(document.highlight_timeout)
        document.highlight_timeout = GLib.timeout_add(
            700, self._clear_source_highlight, document, line)

    def _clear_source_highlight(self, document, line):
        document.highlight_timeout = None
        selection = document.text_buffer.get_selection_bounds()
        if selection and selection[0].get_line() == line - 1:
            document.text_buffer.place_cursor(selection[0])
        return GLib.SOURCE_REMOVE

    def on_switch_page(self, notebook, page, page_num):
        document = next((item for item in self.documents if item.paned is page), None)
        if document is None:
            return
        if hasattr(self, "active_document"):
            self.active_document.editor_position = self.editor_position
        self._bind_document(document)
        self.update_status_bar(self)
        if document.preview_dirty or not document.preview_ready:
            self._schedule_preview(document)
        else:
            document.pending_source_line = self._top_visible_source_line(document)
            if document.source_sync_timeout is None:
                document.source_sync_timeout = GLib.timeout_add(
                    30, self._flush_source_sync, document)
        document.text_view.grab_focus()

    def on_window_key_press(self, widget, event):
        control = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(event.state & Gdk.ModifierType.SHIFT_MASK)
        if control and event.keyval in (Gdk.KEY_w, Gdk.KEY_W):
            self.close_document(self.active_document)
            return True
        if control and event.keyval in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab):
            count = self.notebook.get_n_pages()
            if count:
                step = -1 if shift or event.keyval == Gdk.KEY_ISO_Left_Tab else 1
                self.notebook.set_current_page((self.notebook.get_current_page() + step) % count)
            return True
        return False

    def close_document(self, document):
        if document.text_buffer.get_modified() and not self._confirm_close(document):
            return False
        for timeout_name in ("preview_timeout", "source_sync_timeout", "highlight_timeout",
                             "sync_settle_timeout"):
            timeout = getattr(document, timeout_name)
            if timeout is not None:
                GLib.source_remove(timeout)
                setattr(document, timeout_name, None)
        page = self.notebook.page_num(document.paned)
        if page >= 0:
            self.notebook.remove_page(page)
        self.documents.remove(document)
        if not self.documents and not self._quitting:
            self.new_document()
        return True

    def _confirm_close(self, document):
        self.notebook.set_current_page(self.notebook.page_num(document.paned))
        dialog = Gtk.MessageDialog(
            transient_for=self.window, modal=True, message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.NONE,
            text="Save changes to {}?".format(document.display_name))
        dialog.format_secondary_text("Your changes will be lost if you discard them.")
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Discard", Gtk.ResponseType.NO)
        dialog.add_button("Save", Gtk.ResponseType.YES)
        dialog.set_default_response(Gtk.ResponseType.YES)
        response = dialog.run()
        dialog.destroy()
        if response == Gtk.ResponseType.CANCEL or response == Gtk.ResponseType.DELETE_EVENT:
            return False
        if response == Gtk.ResponseType.YES:
            return self.save(self)
        return response == Gtk.ResponseType.NO

    def _show_error(self, primary, secondary):
        logger.error("%s: %s", primary, secondary)
        dialog = Gtk.MessageDialog(transient_for=self.window, modal=True,
                                   message_type=Gtk.MessageType.ERROR,
                                   buttons=Gtk.ButtonsType.CLOSE, text=primary)
        dialog.format_secondary_text(str(secondary))
        dialog.run()
        dialog.destroy()

    def open_paths(self, paths):
        for path in paths:
            self.open_path(path)

    def open_path(self, path, from_recent=False):
        path = normalize_path(path)
        for document in self.documents:
            if document.name != "Untitled" and normalize_path(document.name) == path:
                self.notebook.set_current_page(self.notebook.page_num(document.paned))
                self.window.present()
                return document
        try:
            with open(path, "r", encoding="utf-8") as stream:
                text = stream.read()
        except (OSError, UnicodeError) as error:
            self._show_error("Unable to open file", "{}\n{}".format(path, error))
            if from_recent:
                self.settings_store.remove_recent(path)
                self.remarkable_settings = self.settings_store.data
                self.refresh_recent_menu()
            return None

        document = self.active_document if self.active_document.is_reusable() else self.new_document()
        self.notebook.set_current_page(self.notebook.page_num(document.paned))
        self._bind_document(document)
        document.text_buffer.begin_not_undoable_action()
        document.text_buffer.set_text(text)
        document.text_buffer.end_not_undoable_action()
        document.name = path
        document.text_buffer.set_modified(False)
        document.update_label()
        self.window.set_title("Remarkable: " + document.display_name)
        self.settings_store.add_recent(path)
        self.remarkable_settings = self.settings_store.data
        self.refresh_recent_menu()
        self._schedule_preview(document)
        return document

    def _build_recent_menu(self):
        self.recent_item = Gtk.MenuItem(label="Recent Files")
        self.recent_menu = Gtk.Menu()
        self.recent_item.set_submenu(self.recent_menu)
        file_menu = self.builder.get_object("menu1")
        children = file_menu.get_children()
        position = children.index(self.builder.get_object("menuitem_open")) + 1
        file_menu.insert(self.recent_item, position)
        self.recent_item.show_all()

    def refresh_recent_menu(self):
        for child in self.recent_menu.get_children():
            self.recent_menu.remove(child)
        for path in self.settings_store.recent_files:
            item = Gtk.MenuItem(label=os.path.basename(path))
            item.set_tooltip_text(path)
            item.connect("activate", lambda _item, selected=path: self.open_path(selected, True))
            self.recent_menu.append(item)
        if self.settings_store.recent_files:
            self.recent_menu.append(Gtk.SeparatorMenuItem())
        clear = Gtk.MenuItem(label="Clear Recent Files")
        clear.set_sensitive(bool(self.settings_store.recent_files))
        clear.connect("activate", self.on_clear_recent_files)
        self.recent_menu.append(clear)
        self.recent_menu.show_all()

    def on_clear_recent_files(self, widget):
        self.settings_store.clear_recent()
        self.remarkable_settings = self.settings_store.data
        self.refresh_recent_menu()

    def on_find_next_button_clicked(self, widget):
        self.findbar.on_find_next_button_clicked(widget)

    def on_find_previous_button_clicked(self, widget):
        self.findbar.on_find_previous_button_clicked(widget)

    def on_find_entry_changed(self, entry):
        self.findbar.on_find_entry_changed(entry)

    def on_replace_button_clicked(self, widget):
        self.findbar.on_replace_button_clicked(widget)

    def on_replace_all_button_clicked(self, widget):
        self.findbar.on_replace_all_button_clicked(widget)

    def on_hide_panel_button_clicked(self, widget):
        self.findbar.on_hide_panel_button_clicked(widget)

    def can_redo_changed(self, widget):
        if self.text_buffer.can_redo():
            self.builder.get_object("menuitem_redo").set_sensitive(True)
            self.builder.get_object("toolbutton_redo").set_sensitive(True)
        else:
            self.builder.get_object("menuitem_redo").set_sensitive(False)
            self.builder.get_object("toolbutton_redo").set_sensitive(False)

    def can_undo_changed(self, widget):
        if self.text_buffer.can_undo():
            self.builder.get_object("menuitem_undo").set_sensitive(True)
            self.builder.get_object("toolbutton_undo").set_sensitive(True)

        else:
            self.builder.get_object("menuitem_undo").set_sensitive(False)
            self.builder.get_object("toolbutton_undo").set_sensitive(False)

    def check_settings(self):
        self.remarkable_settings = self.settings_store.load()
        self.load_settings()
        self.refresh_recent_menu()
        self.wrap_box.set_visible(False)

    def write_settings(self):
        self.settings_store.data = self.remarkable_settings
        try:
            self.settings_store.save()
        except OSError as error:
            logger.error("Unable to save settings to %s: %s", self.settings_path, error)

    def load_settings(self):
        self.custom_css = self.remarkable_settings['css'] # Load the custom css (don't auto enable)

        if self.remarkable_settings['nightmode']:
            # Enable night/dark mode on startup
            self.builder.get_object("menuitem_night_mode").set_active(True)
            self.on_menuitem_night_mode_activate(self)

        if self.remarkable_settings['word-wrap'] == False:
            # Disable word wrap on startup
            self.builder.get_object("menuitem_word_wrap").set_active(False)
            self.on_menuitem_word_wrap_activate(self)

        if self.remarkable_settings['live-preview'] == False:
            # Disable Live Preview on startup
            self.builder.get_object("menuitem_live_preview").set_active(False)

        if self.remarkable_settings['toolbar'] == False:
            # Hide the toolbar on startup
            self.on_menuitem_toolbar_activate(self)

        if self.remarkable_settings['statusbar'] == False:
            # Hide the statusbar on startup
            self.on_menuitem_statusbar_activate(self)
        
        # New settings, create them with default if they don't exist
        if "line-numbers" not in self.remarkable_settings:
            self.remarkable_settings['line-numbers'] = True
                
        if self.remarkable_settings['line-numbers'] == False:
            # Hide line numbers on startup
            self.builder.get_object("menuitem_line_numbers").set_active(False)

        if "vertical" not in self.remarkable_settings:
            self.remarkable_settings['vertical'] = False
            
        if self.remarkable_settings['vertical'] == True:
            # Switch to vertical layout
            self.builder.get_object("menuitem_vertical_layout").set_active(True)

        if 'zoom-level' in self.remarkable_settings:
            self.live_preview.set_zoom_level(self.remarkable_settings['zoom-level'])
        self.editor_zoom = self._clamp_editor_zoom(
            self.remarkable_settings.get('editor-zoom', 1.0))

        if 'rtl' in self.remarkable_settings and self.remarkable_settings['rtl']:
            self.builder.get_object("menuitem_rtl").set_active(True)

        # Try to load the previously chosen font, may fail as font may not exist, ect.
        try:
            self.font = self.remarkable_settings['font']
        except (KeyError, TypeError):
            self.font = "Sans 10"
        self._apply_editor_font_to_all()
            
        # Try to load the previously chosen style. May fail if so, ignore
        try:
            self.style = self.remarkable_settings['style']
            if self.style == "dark":
                styles.set(styles.dark)
            elif self.style == "foghorn":
                styles.set(styles.foghorn)
            elif self.style == "github":
                styles.set(styles.github)
            elif self.style == "handwriting_css":
                styles.set(styles.handwriting_css)
            elif self.style == "markdown":
                styles.set(styles.markdown)
            elif self.style == "metro_vibes":
                styles.set(styles.metro_vibes)
            elif self.style == "metro_vibes_dark":
                styles.set(styles.metro_vibes_dark)
            elif self.style == "modern_css":
                styles.set(styles.modern_css)
            elif self.style == "screen":
                styles.set(styles.screen)
            elif self.style == "solarized_dark":
                styles.set(styles.solarized_dark)
            elif self.style == "solarized_light":
                styles.set(styles.solarized_light)
            elif self.style == "custom":
                styles.set(styles.custom_css)
            else:
                print("Style key error")

            self.update_style(self)
            self.update_live_preview(self)
        except:
            print("Couldn't choose previously selected style")

    def on_menuitem_numbered_list_activate(self, widget):
        if self.text_buffer.get_has_selection():
            start, end = self.text_buffer.get_selection_bounds()
            start_line = start.get_line()
            end_line = end.get_line()
            i = 1
            while (start_line <= end_line):
                temp_iter = self.text_buffer.get_iter_at_line(start_line)
                self.text_buffer.insert(temp_iter, str(i) + ". ")
                start_line += 1
                i += 1
        else:
            temp_iter = self.text_buffer.get_iter_at_mark(self.text_buffer.get_insert())
            line_number = temp_iter.get_line()
            start_iter = self.text_buffer.get_iter_at_line(line_number)
            self.text_buffer.insert(start_iter, "1. ")

    def on_menuitem_new_activate(self, widget):
        self.new(self)

    def on_toolbutton_new_clicked(self, widget):
        self.new(self)

    def new(self, widget):
        self.new_document()

    def on_menuitem_open_activate(self, widget):
        self.open(self)

    def on_toolbutton_open_clicked(self, widget):
        self.open(self)

    """
        Opens a file for editing / viewing
    """
    def open(self, widget):
        chooser = Gtk.FileChooserDialog(
            title="Open File", transient_for=self.window,
            action=Gtk.FileChooserAction.OPEN,
            buttons=(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
                     Gtk.STOCK_OPEN, Gtk.ResponseType.OK))
        chooser.set_select_multiple(True)
        self.set_file_chooser_path(chooser)
        response = chooser.run()
        selected = chooser.get_filenames() if response == Gtk.ResponseType.OK else []
        chooser.destroy()
        self.open_paths(selected)

    def check_for_save(self, widget):
        reply = False
        if self.text_buffer.get_modified():
            message = "Do you want to save the changes you have made?"
            dialog = Gtk.MessageDialog(self.window,
                                       Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
                                       Gtk.MessageType.QUESTION, Gtk.ButtonsType.YES_NO,
                                       message)
            dialog.set_title("Save?")
            dialog.set_default_response(Gtk.ResponseType.YES)

            if dialog.run() == Gtk.ResponseType.NO:
                reply = False
            else:
                reply = True
            dialog.destroy()
        return reply

    def on_menuitem_save_activate(self, widget):
        self.save(self)

    def on_toolbutton_save_clicked(self, widget):
        self.save(self)

    def save(self, widget):
        if self.name == "Untitled":
            return self.save_as(self)
        text = self.text_buffer.get_text(
            self.text_buffer.get_start_iter(), self.text_buffer.get_end_iter(), False)
        try:
            with open(self.name, "w", encoding="utf-8") as stream:
                stream.write(text)
        except (OSError, UnicodeError) as error:
            self._show_error("Unable to save file", error)
            return False
        self.text_buffer.set_modified(False)
        self.active_document.update_label()
        self.window.set_title("Remarkable: " + self.active_document.display_name)
        return True

    def on_menuitem_save_as_activate(self, widget, crap = ""):
        self.save_as(self)

    def save_as(self, widget):
        self.window.set_sensitive(False)
        chooser = Gtk.FileChooserDialog(title=None, action=Gtk.FileChooserAction.SAVE, buttons=(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_SAVE, Gtk.ResponseType.OK))
        self.set_file_chooser_path(chooser)
        chooser.set_do_overwrite_confirmation(True)
        title = self.name.split("/")[-1]
        chooser.set_title("Save As: " + title)
        response = chooser.run()
        
        saved = True

        if response == Gtk.ResponseType.OK:
            target = normalize_path(chooser.get_filename())
            text = self.text_buffer.get_text(
                self.text_buffer.get_start_iter(), self.text_buffer.get_end_iter(), False)
            try:
                with open(target, "w", encoding="utf-8") as stream:
                    stream.write(text)
            except (OSError, UnicodeError) as error:
                self._show_error("Unable to save file", error)
                saved = False
            else:
                self.name = target
                self.active_document.name = target
                self.text_buffer.set_modified(False)
                self.active_document.update_label()
                self.window.set_title("Remarkable: " + self.active_document.display_name)
                self.settings_store.add_recent(target)
                self.remarkable_settings = self.settings_store.data
                self.refresh_recent_menu()
        else:
            saved = False
        chooser.destroy()
        self.window.set_sensitive(True)
        return saved

    def on_menuitem_rtl_toggled(self, widget):
        self.rtl(widget.get_active())
        self.remarkable_settings['rtl'] = widget.get_active()
        self.write_settings()

    def rtl(self, enabled):
        # whatever the swap choice was, it needs to be flipped now
        self.on_menuitem_swap_activate(None)

        styles.rtl(enabled)
        self.update_style(self)
        self.update_live_preview(self)

    def on_menuitem_export_html_activate(self, widget):
        self.window.set_sensitive(False)
        start, end = self.text_buffer.get_bounds()
        text = self.text_buffer.get_text(start, end, False)
        text = self.text_buffer.get_text(self.text_buffer.get_start_iter(), self.text_buffer.get_end_iter(), False)
        try:
            html_middle = markdown.markdown(text, self.default_extensions)
        except:
            try:
                html_middle = markdown.markdown(text, extensions =self.safe_extensions)
            except:
                html_middle = markdown.markdown(text)
        html = self.default_html_start + html_middle + self.default_html_end
        self.save_html(html)

    def on_menuitem_export_html_plain_activate(self, widget):
        # This can be re-factored. A lot of duplicated code. Migrate some functions to external .py files
        self.window.set_sensitive(False)
        start, end = self.text_buffer.get_bounds()
        text = self.text_buffer.get_text(start, end, False)
        text = self.text_buffer.get_text(self.text_buffer.get_start_iter(), self.text_buffer.get_end_iter(), False)
        try:
            html_middle = markdown.markdown(text, self.default_extensions)
        except:
            try:
                html_middle = markdown.markdown(text, extensions =self.safe_extensions)
            except:
                html_middle = markdown.markdown(text)
        html = html_middle
        self.save_html(html)

    def save_html(self, data):
        html = data
        chooser = Gtk.FileChooserDialog("Export HTML", None, Gtk.FileChooserAction.SAVE,
                                        (Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
                                         Gtk.STOCK_OK, Gtk.ResponseType.OK))
        self.set_file_chooser_path(chooser)
        html_filter = Gtk.FileFilter()
        html_filter.set_name("HTML Files")
        html_filter.add_pattern("*.html")
        html_filter.add_pattern("*.htm")
        chooser.set_do_overwrite_confirmation(True)
        chooser.add_filter(html_filter)
        response = chooser.run()
        if response == Gtk.ResponseType.OK:
            file_name = chooser.get_filename()
            if not file_name.endswith(".html"):
                file_name += ".html"
            file = open(file_name, 'w')
            soup = BeautifulSoup(html, "lxml")
            
            file.write(soup.prettify())
            file.close()
        elif response == Gtk.ResponseType.CANCEL:
            pass
        chooser.destroy()
        self.window.set_sensitive(True)

    def on_menuitem_export_pdf_activate(self, widget):
        self.window.set_sensitive(False)
        start, end = self.text_buffer.get_bounds()
        text = self.text_buffer.get_text(start, end, False)
        text = self.text_buffer.get_text(self.text_buffer.get_start_iter(), self.text_buffer.get_end_iter(), False)
        dirname = os.path.dirname(self.name)
        text = re.sub(r'(\!\[.*?\]\()([^/][^:]*?\))', lambda m, dirname=dirname: m.group(1) + os.path.join(dirname, m.group(2)), text)
        try:
            html_middle = markdown.markdown(text, self.default_extensions)
        except:
            try:
                html_middle = markdown.markdown(text, self.safe_extensions)
            except:
                html_middle = markdown.markdown(text)
        html = self.default_html_start + html_middle + self.default_html_end
        self.save_pdf(html)

    def on_menuitem_export_pdf_plain_activate(self, widget):
        self.window.set_sensitive(False)
        start, end = self.text_buffer.get_bounds()
        text = self.text_buffer.get_text(start, end, False)
        text = self.text_buffer.get_text(self.text_buffer.get_start_iter(), self.text_buffer.get_end_iter(), False)
        try:
            html_middle = markdown.markdown(text, self.default_extensions)
        except:
            try:
                html_middle = markdown.markdown(text, self.safe_extensions)
            except:
                html_middle = markdown.markdown(text)
        html = html_middle
        self.save_pdf(html)
        
    def save_pdf(self, html):
        chooser = Gtk.FileChooserDialog("Export PDF", None, Gtk.FileChooserAction.SAVE,
                                        (Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
                                         Gtk.STOCK_OK, Gtk.ResponseType.OK))
        self.set_file_chooser_path(chooser)
        pdf_filter = Gtk.FileFilter()
        pdf_filter.add_pattern("*.pdf")
        pdf_filter.set_name("PDF Files")
        chooser.add_filter(pdf_filter)
        chooser.set_do_overwrite_confirmation(True)
        response = chooser.run()
        if response == Gtk.ResponseType.OK:
            file_name = chooser.get_filename()
            if not file_name.endswith(".pdf"):
                file_name += ".pdf"
            try:
                pdfkit.from_string(html, file_name, options= {'quiet': '', 'page-size': 'Letter',
                    'margin-top': '0.75in',
                    'margin-right': '0.75in',
                    'margin-bottom': '0.75in',
                    'margin-left': '0.75in',
                    'encoding': "UTF-8",
                    'javascript-delay' : '1000',
                    'enable-local-file-access': None,
                    'no-outline': None})
            except:
                try:
                    # Failed so try with no options
                    pdfkit.from_string(html, file_name)
                except Exception as e:
                    # Pdf Export failed, show warning message
                    if not self.pdf_error_warning:
                        self.pdf_error_warning = True
                        print("\nRemarkable Error:\tPDF Export Failed!!")

                    print("Exception:", e)

                    pdf_fail_dialog = Gtk.MessageDialog(self, 0, Gtk.MessageType.ERROR,
                            Gtk.ButtonsType.CANCEL, "PDF EXPORT FAILED")
                    pdf_fail_dialog.format_secondary_text(
                            "File export to PDF was unsuccessful.")
                    pdf_fail_dialog.run()
                    pdf_fail_dialog.destroy()
        elif response == Gtk.ResponseType.CANCEL:
            pass

        chooser.destroy()
        self.window.set_sensitive(True)


    def on_menuitem_quit_activate(self, widget):
        self.window.close()

    def window_delete_event(self, widget, callback=None):
        self._quitting = True
        for document in list(self.documents):
            if document.text_buffer.get_modified() and not self._confirm_close(document):
                self._quitting = False
                return True
        self.clean_up()
        return False

    def quit_requested(self, widget=None, callback_data=None):
        self.clean_up()
        application = self.window.get_application()
        if application is not None:
            application.quit()

    def on_menuitem_undo_activate(self, widget):
        self.undo(self)

    def on_toolbutton_undo_clicked(self, widget):
        self.undo(self)

    def undo(self, widget):
        if self.text_buffer.can_undo():
            self.text_buffer.undo()

    def on_menuitem_redo_activate(self, widget):
        self.redo(self)

    def on_toolbutton_redo_clicked(self, widget):
        self.redo(self)

    @staticmethod
    def _clamp_editor_zoom(value):
        try:
            value = float(value)
        except (TypeError, ValueError):
            value = 1.0
        return max(EDITOR_ZOOM_MIN, min(EDITOR_ZOOM_MAX, value))

    def _editor_font_description(self):
        description = Pango.FontDescription(self.font or "Sans 10")
        size = description.get_size()
        if size <= 0:
            size = 10 * Pango.SCALE
        scaled = max(1, round(size * self.editor_zoom))
        if description.get_size_is_absolute():
            description.set_absolute_size(scaled)
        else:
            description.set_size(scaled)
        return description

    def _apply_editor_font(self, document):
        description = self._editor_font_description()
        document.editor_font_description = description.copy()
        document.text_view.override_font(description)

    def _apply_editor_font_to_all(self):
        for document in self.documents:
            self._apply_editor_font(document)
        if hasattr(self, "toolbutton_editor_zoom_out"):
            self.toolbutton_editor_zoom_out.set_sensitive(
                self.editor_zoom > EDITOR_ZOOM_MIN + 0.001)
            self.toolbutton_editor_zoom_in.set_sensitive(
                self.editor_zoom < EDITOR_ZOOM_MAX - 0.001)

    def set_editor_zoom(self, value, persist=True):
        self.editor_zoom = self._clamp_editor_zoom(value)
        self._apply_editor_font_to_all()
        if persist:
            self.remarkable_settings['editor-zoom'] = self.editor_zoom
            self.write_settings()
        return self.editor_zoom

    def on_toolbutton_editor_zoom_out_clicked(self, widget):
        self.set_editor_zoom(self.editor_zoom - EDITOR_ZOOM_STEP)

    def on_toolbutton_editor_zoom_in_clicked(self, widget):
        self.set_editor_zoom(self.editor_zoom + EDITOR_ZOOM_STEP)

    def zoom_in(self):
        self.live_preview.set_zoom_level((1+self.zoom_steps)*self.live_preview.get_zoom_level())
        self.remarkable_settings['zoom-level'] = self.live_preview.get_zoom_level()
        self.write_settings()
        self._document_scrolled(self.active_document, None)

    def zoom_out(self):
        self.live_preview.set_zoom_level((1-self.zoom_steps)*self.live_preview.get_zoom_level())
        self.remarkable_settings['zoom-level'] = self.live_preview.get_zoom_level()
        self.write_settings()
        self._document_scrolled(self.active_document, None)

    def on_toolbutton_zoom_in_clicked(self, widget):
        self.zoom_in()

    def on_toolbutton_zoom_out_clicked(self, widget):
        self.zoom_out()

    def redo(self, widget):
        if self.text_buffer.can_redo():
            self.text_buffer.redo()

    def on_menuitem_find_activate(self, widget):
        self.findbar.show()

    def on_menuitem_cut_activate(self, widget):
        if self.text_buffer.get_has_selection():
            start, end = self.text_buffer.get_selection_bounds()
            text = self.text_buffer.get_text(start, end, True)
            self.clipboard.set_text(text, -1)
            self.text_buffer.delete(start, end)

    def on_menuitem_copy_activate(self, widget):
        if self.text_buffer.get_has_selection():
            start, end = self.text_buffer.get_selection_bounds()
            text = self.text_buffer.get_text(start, end, True)
            self.clipboard.set_text(text, -1)
        else:
            self.live_preview.can_execute_editing_command(WebKit2.EDITING_COMMAND_COPY, None, self.execute_copy_command, None)

    def execute_copy_command(self, source, result, user_data):
        if self.live_preview.can_execute_editing_command_finish(result):
            self.live_preview.execute_editing_command(WebKit2.EDITING_COMMAND_COPY)

    def on_menuitem_paste_activate(self, widget):
        text = self.clipboard.wait_for_text()
        image = self.clipboard.wait_for_image()
        if text != None:
            if self.text_buffer.get_has_selection():
                start, end = self.text_buffer.get_selection_bounds()
                self.text_buffer.delete(start, end)
            self.text_buffer.insert_at_cursor(text)
        elif image != None:
            image_rel_path = 'imgs'
            if self.name == 'Untitled':
                # File not yet saved (i.e. we do not have path for the file)
                self.save(widget)
                assert self.name != 'Untitled'

            image_dir = os.path.join(os.path.dirname(self.name), image_rel_path)
            image_fname = datetime.datetime.now().strftime('%Y%m%d-%H%M%S.png')
            image_path = os.path.join(image_dir, image_fname)
            text = '![](%s/%s)' % (image_rel_path, image_fname)

            if not os.path.exists(image_dir):
                os.makedirs(image_dir)
            image.savev(image_path, 'png', [], [])

            if self.text_buffer.get_has_selection():
                start, end = self.text_buffer.get_selection_bounds()
                self.text_buffer.delete(start, end)

            self.text_buffer.insert_at_cursor(text)

    def on_menuitem_lower_activate(self, widget):
        if self.text_buffer.get_has_selection():
            start, end = self.text_buffer.get_selection_bounds()
            text = self.text_buffer.get_text(start, end, True)
            text = text.lower()
            self.text_buffer.delete(start, end)
            self.text_buffer.insert_at_cursor(text)

    def on_menuitem_title_activate(self, widget):
        if self.text_buffer.get_has_selection():
            start, end = self.text_buffer.get_selection_bounds()
            text = self.text_buffer.get_text(start, end, True)
            text = text.title()
            self.text_buffer.delete(start, end)
            self.text_buffer.insert_at_cursor(text)

    def on_menuitem_upper_activate(self, widget):
        if self.text_buffer.get_has_selection():
            start, end = self.text_buffer.get_selection_bounds()
            text = self.text_buffer.get_text(start, end, True)
            text = text.upper()
            self.text_buffer.delete(start, end)
            self.text_buffer.insert_at_cursor(text)
            
    def on_menuitem_join_lines_activate(self, widget):
        if self.text_buffer.get_has_selection():
            start, end = self.text_buffer.get_selection_bounds()
            self.text_buffer.join_lines(start, end)
        
    def on_menuitem_sort_lines_activate(self, widget):
        if self.text_buffer.get_has_selection():
            # Sort the selected lines
            start, end = self.text_buffer.get_selection_bounds()
            self.text_buffer.sort_lines(start, end, GtkSource.SortFlags.CASE_SENSITIVE, 0)
        else:
            # No selection active, sort all lines
            start, end = self.text_buffer.get_bounds()
            self.text_buffer.sort_lines(start, end, GtkSource.SortFlags.CASE_SENSITIVE, 0)

    def on_menuitem_sort_lines_reverse_activate(self, widget):
        if self.text_buffer.get_has_selection():
            # Sort the selected lines in reverse
            start, end = self.text_buffer.get_selection_bounds()
            self.text_buffer.sort_lines(start, end, GtkSource.SortFlags.REVERSE_ORDER, 0)
        else:
            # No selection active, sort all lines in reverse
            start, end = self.text_buffer.get_bounds()
            self.text_buffer.sort_lines(start, end, GtkSource.SortFlags.REVERSE_ORDER, 0)
    
    # Copy all text from the editor pane and format it as HTML in the clipboard
    def on_menuitem_copy_all_activate(self, widget):
        text = self.text_buffer.get_text(self.text_buffer.get_start_iter(), self.text_buffer.get_end_iter(), False)
        try:
            text = markdown.markdown(text, self.default_extensions)
        except:
            try:
                html_middle = markdown.markdown(text, extensions = self.safe_extensions)
            except:
                html_middle = markdown.markdown(text)
        self.clipboard.set_text(text, -1)

    # Copy selected text from the editor pane and format as HTML in the clipboard
    def on_menuitem_copy_selection_activate(self, widget):
        if self.text_buffer.get_has_selection():
            start, end = self.text_buffer.get_selection_bounds()
            text = self.text_buffer.get_text(start, end, True)
            try:
                text = markdown.markdown(text, self.default_extensions)
            except:
                try:
                    html_middle = markdown.markdown(text, extensions =self.safe_extensions)
                except:
                    html_middle = markdown.markdown(text)
            self.clipboard.set_text(text, -1)

    def on_menuitem_vertical_layout_activate(self, widget):
        if self.builder.get_object("menuitem_vertical_layout").get_active():
            # Switch to vertical layout and need to reset position
            self.paned.set_orientation(Gtk.Orientation.VERTICAL)
            self.paned.set_orientation(Gtk.Orientation.HORIZONTAL)
            self.paned.set_orientation(Gtk.Orientation.VERTICAL)
            self.paned.set_position(self.paned.get_allocation().height/2) 
            self.remarkable_settings['vertical'] = True
        else:   
            self.paned.set_orientation(Gtk.Orientation.HORIZONTAL)
            self.paned.set_position(self.paned.get_allocation().width/2)
            self.remarkable_settings['vertical'] = False
        self.write_settings()

    def on_menuitem_word_wrap_activate(self, widget):
        if self.builder.get_object("menuitem_word_wrap").get_active():
            self.text_view.set_wrap_mode(Gtk.WrapMode.WORD)
            self.remarkable_settings['word-wrap'] = True
        else:
            self.text_view.set_wrap_mode(Gtk.WrapMode.NONE)
            self.remarkable_settings['word-wrap'] = False   
        self.write_settings()


    def on_menuitem_line_numbers_activate(self, widget):
        if self.builder.get_object("menuitem_line_numbers").get_active():
            self.text_view.set_show_line_numbers(True)
            self.remarkable_settings['line-numbers'] = True
        else:
            self.text_view.set_show_line_numbers(False)
            self.remarkable_settings['line-numbers'] = False
        self.write_settings()
            
    def on_menuitem_live_preview_activate(self, widget):
        self.toggle_live_preview(self)

    def toggle_live_preview(self, widget):
        if self.live_preview.get_visible():
                # Hide the live preview
                self.paned.remove(self.scrolledwindow_live_preview)
                self.live_preview.set_visible(False)
                self.builder.get_object("menuitem_swap").set_sensitive(False)
                self.builder.get_object("menuitem_swap").set_tooltip_text("Enable Live Preview First")
                self.builder.get_object("toolbar1").set_visible(False)
                self.remarkable_settings['live-preview'] = False
        else:  # Show the live preview
            if self.editor_position == 0:
                self.paned.add(self.scrolledwindow_live_preview)
            else:
                self.paned.remove(self.scrolledwindow_text_view)
                self.paned.add(self.scrolledwindow_live_preview)
                self.paned.add(self.scrolledwindow_text_view)
            self.live_preview.set_visible(True)
            self.remarkable_settings['live-preview'] = True
            self.builder.get_object("menuitem_swap").set_sensitive(True)
            self.builder.get_object("menuitem_swap").set_tooltip_text("")
            self.builder.get_object("toolbar1").set_visible(True)
            self.update_live_preview(self)
        self.write_settings()


    def on_menuitem_swap_activate(self, widget):
        if self.live_preview.get_visible():
            self.paned.remove(self.scrolledwindow_live_preview)
            self.paned.remove(self.scrolledwindow_text_view)
            if self.editor_position == 0:
                self.paned.add(self.scrolledwindow_live_preview)
                self.paned.add(self.scrolledwindow_text_view)
                self.editor_position = 1
            else:
                self.paned.add(self.scrolledwindow_text_view)
                self.paned.add(self.scrolledwindow_live_preview)
                self.editor_position = 0
        else:
            pass # Do nothing as live preview is not visible

    def on_menuitem_zoom_in_activate(self, widget):
        self.zoom_in()

    def on_menuitem_zoom_out_activate(self, widget):
        self.zoom_out()

    def on_menuitem_editor_font_activate(self, widget):
        self.font_chooser = Gtk.FontSelectionDialog()
        self.font_chooser.set_preview_text("Remarkable is the best markdown editor for Linux")
        try:
            self.font_chooser.set_font_name(self.font)
        except:
            pass # Font not initialized, do nothing, continue
        self.font_chooser.connect("destroy", self.font_dialog_destroyed)
        self.font_ok_button = self.font_chooser.get_ok_button()
        self.font_ok_button.connect("clicked", self.font_dialog_ok)
        self.font_cancel_button = self.font_chooser.get_cancel_button()
        self.font_cancel_button.connect("clicked", self.font_dialog_cancel)
        self.font_chooser.show()

    def font_dialog_destroyed(self, widget):
        self.font_chooser.destroy()

    def font_dialog_cancel(self, widget):
        self.font_chooser.destroy()

    def font_dialog_ok(self, widget):
        self.font = self.font_chooser.get_font_name()
        self.remarkable_settings['font'] = self.font # Save prefs
        self.write_settings()
        self._apply_editor_font_to_all()

        # Preserve the current editor zoom relative to the newly selected font.
        self.font_dialog_destroyed(self)

    def on_menuitem_statusbar_activate(self, widget):
        if self.statusbar.get_visible():
            self.statusbar.set_visible(False)
            self.builder.get_object("menuitem_statusbar").set_label("Show Statusbar")
            self.remarkable_settings['statusbar'] = False
        else:
            self.statusbar.set_visible(True)
            self.update_status_bar(self)
            self.builder.get_object("menuitem_statusbar").set_label("Hide Statusbar")
            self.remarkable_settings['statusbar'] = True
        self.write_settings()

    def on_menuitem_toolbar_activate(self, widget):
        if self.toolbar.get_visible():
            self.toolbar.set_visible(False)
            self.builder.get_object("menuitem_toolbar").set_label("Show Toolbar")
            self.builder.get_object("toolbar1").set_visible(False)
            self.remarkable_settings['toolbar'] = False
        else:
            self.toolbar.set_visible(True)
            self.builder.get_object("menuitem_toolbar").set_label("Hide Toolbar")
            self.builder.get_object("toolbar1").set_visible(True)
            self.remarkable_settings['toolbar'] = True
        self.write_settings()

    def on_menuitem_preview_browser_activate(self, widget):
        # Create a temporary HTML file
        tf = tempfile.NamedTemporaryFile(delete = False)
        self.temp_file_list.append(tf)
        tf_name = tf.name

        text = self.text_buffer.get_text(self.text_buffer.get_start_iter(), self.text_buffer.get_end_iter(), False)
        dirname = os.path.dirname(self.name)
        text = re.sub(r'(\!\[.*?\]\()([^/][^:]*?\))', lambda m, dirname=dirname: m.group(1) + os.path.join(dirname, m.group(2)), text)
        try:
            html_middle = markdown.markdown(text, self.default_extensions)
        except:
            try:
                html_middle = markdown.markdown(text, extensions =self.safe_extensions)
            except:
                html_middle = markdown.markdown(text)
        html = self.default_html_start + html_middle + self.default_html_end
        tf.write(html.encode())
        tf.flush()
        
        # Load the temporary HTML file in the user's default browser
        webbrowser.open_new_tab(tf_name)

    def on_menuitem_night_mode_activate(self, widget):
        if self.builder.get_object("menuitem_night_mode").get_active():
            self.settings.set_property("gtk-application-prefer-dark-theme", True)
            self.remarkable_settings['nightmode'] = True
        else:
            self.settings.set_property("gtk-application-prefer-dark-theme", False)
            self.remarkable_settings['nightmode'] = False
        self.write_settings()

    def on_menuitem_fullscreen_activate(self, widget):
        if self.is_fullscreen:
            self.window.unfullscreen()
            self.is_fullscreen = False
            self.builder.get_object("menuitem_fullscreen").set_label("Fullscreen")
        else:
            self.window.fullscreen()
            self.is_fullscreen = True
            self.builder.get_object("menuitem_fullscreen").set_label("Exit fullscreen")

    def on_menuitem_bold_activate(self, widget):
        self.bold(self)

    def on_toolbutton_bold_clicked(self, widget):
        self.bold(self)

    def bold(self, widget):
        if not self.text_buffer.get_has_selection():  # Nothing has been selected, add **** and place cursor in middle
            self.text_buffer.insert_at_cursor("****")
            loc = self.text_buffer.get_iter_at_mark(self.text_buffer.get_insert())
            loc.backward_chars(2)
            self.text_buffer.place_cursor(loc)
        else:  # Turn selection bold
            selection_bounds = self.text_buffer.get_selection_bounds()
            mark1 = self.text_buffer.create_mark(None, selection_bounds[0], False)
            mark2 = self.text_buffer.create_mark(None, selection_bounds[1], False)
            self.text_buffer.insert(self.text_buffer.get_iter_at_mark(mark1), "**")
            self.text_buffer.insert(self.text_buffer.get_iter_at_mark(mark2), "**")

    def on_menuitem_italic_activate(self, widget):
        self.italic(self)

    def on_toolbutton_italic_clicked(self, widget):
        self.italic(self)

    def italic(self, widget):
        if not self.text_buffer.get_has_selection():  # Nothing has been selected, add ** and place cursor in middle
            self.text_buffer.insert_at_cursor("**")
            loc = self.text_buffer.get_iter_at_mark(self.text_buffer.get_insert())
            loc.backward_chars(1)
            self.text_buffer.place_cursor(loc)
        else:  # Turn selection italic
            selection_bounds = self.text_buffer.get_selection_bounds()
            mark1 = self.text_buffer.create_mark(None, selection_bounds[0], False)
            mark2 = self.text_buffer.create_mark(None, selection_bounds[1], False)
            self.text_buffer.insert(self.text_buffer.get_iter_at_mark(mark1), "*")
            self.text_buffer.insert(self.text_buffer.get_iter_at_mark(mark2), "*")

    def on_menuitem_strikethrough_activate(self, widget):
        self.strikethrough(self)

    def on_toolbutton_strikethrough_clicked(self, widget):
        self.strikethrough(self)

    def strikethrough(self, widget):
        if not self.text_buffer.get_has_selection():  # Nothing has been selected, add **** and place cursor in middle
            self.text_buffer.insert_at_cursor("~~~~")
            loc = self.text_buffer.get_iter_at_mark(self.text_buffer.get_insert())
            loc.backward_chars(2)
            self.text_buffer.place_cursor(loc)
        else:  # Strikethrough selection
            selection_bounds = self.text_buffer.get_selection_bounds()
            mark1 = self.text_buffer.create_mark(None, selection_bounds[0], False)
            mark2 = self.text_buffer.create_mark(None, selection_bounds[1], False)
            self.text_buffer.insert(self.text_buffer.get_iter_at_mark(mark1), "~~")
            self.text_buffer.insert(self.text_buffer.get_iter_at_mark(mark2), "~~")

    def on_menuitem_highlight_activate(self, widget):
        if not self.text_buffer.get_has_selection():  # Nothing has been selected, add ==== and place cursor in middle
            self.text_buffer.insert_at_cursor("====")
            loc = self.text_buffer.get_iter_at_mark(self.text_buffer.get_insert())
            loc.backward_chars(2)
            self.text_buffer.place_cursor(loc)
        else:  # Highlight the selected text
            selection_bounds = self.text_buffer.get_selection_bounds()
            mark1 = self.text_buffer.create_mark(None, selection_bounds[0], False)
            mark2 = self.text_buffer.create_mark(None, selection_bounds[1], False)
            self.text_buffer.insert(self.text_buffer.get_iter_at_mark(mark1), "==")
            self.text_buffer.insert(self.text_buffer.get_iter_at_mark(mark2), "==")

    def on_menuitem_superscript_activate(self, widget):
        if not self.text_buffer.get_has_selection():  # Nothing has been selected, add ^^ and place cursor in middle
            self.text_buffer.insert_at_cursor("^^")
            loc = self.text_buffer.get_iter_at_mark(self.text_buffer.get_insert())
            loc.backward_chars(1)
            self.text_buffer.place_cursor(loc)
        else:  # Convert selection to superscript
            selection_bounds = self.text_buffer.get_selection_bounds()
            mark1 = self.text_buffer.create_mark(None, selection_bounds[0], False)
            mark2 = self.text_buffer.create_mark(None, selection_bounds[1], False)
            self.text_buffer.insert(self.text_buffer.get_iter_at_mark(mark1), "^")
            self.text_buffer.insert(self.text_buffer.get_iter_at_mark(mark2), "^")

    def on_menuitem_subscript_activate(self, widget):
        if not self.text_buffer.get_has_selection():  # Nothing has been selected, add ~~ and place cursor in middle
            self.text_buffer.insert_at_cursor("~~")
            loc = self.text_buffer.get_iter_at_mark(self.text_buffer.get_insert())
            loc.backward_chars(1)
            self.text_buffer.place_cursor(loc)
        else:  # Convert selection to subscript
            selection_bounds = self.text_buffer.get_selection_bounds()
            mark1 = self.text_buffer.create_mark(None, selection_bounds[0], False)
            mark2 = self.text_buffer.create_mark(None, selection_bounds[1], False)
            self.text_buffer.insert(self.text_buffer.get_iter_at_mark(mark1), "~")
            self.text_buffer.insert(self.text_buffer.get_iter_at_mark(mark2), "~")

    def on_menuitem_block_quote_activate(self, widget):
        if self.text_buffer.get_has_selection():
            start, end = self.text_buffer.get_selection_bounds()

            start_line = start.get_line()
            end_line = end.get_line()

            while start_line <= end_line:
                temp_iter = self.text_buffer.get_iter_at_line(start_line)
                self.text_buffer.insert(temp_iter, ">")
                start_line += 1
        else:
            temp_iter = self.text_buffer.get_iter_at_mark(self.text_buffer.get_insert())
            line_number = temp_iter.get_line()
            start_iter = self.text_buffer.get_iter_at_line(line_number)
            self.text_buffer.insert(start_iter, ">")

    def on_menuitem_code_activate(self, widget):
        if self.text_buffer.get_has_selection():
            start, end = self.text_buffer.get_selection_bounds()

            start_line = start.get_line()
            end_line = end.get_line()

            while (start_line <= end_line):
                temp_iter = self.text_buffer.get_iter_at_line(start_line)
                self.text_buffer.insert(temp_iter, "\t")
                start_line += 1
        else:
            temp_iter = self.text_buffer.get_iter_at_mark(self.text_buffer.get_insert())
            line_number = temp_iter.get_line()
            start_iter = self.text_buffer.get_iter_at_line(line_number)
            self.text_buffer.insert(start_iter, "\t")

    def on_menuitem_bullet_list_activate(self, widget):
        if self.text_buffer.get_has_selection():
            start, end = self.text_buffer.get_selection_bounds()
            start_line = start.get_line()
            end_line = end.get_line()

            while (start_line <= end_line):
                temp_iter = self.text_buffer.get_iter_at_line(start_line)
                self.text_buffer.insert(temp_iter, "- ")
                start_line += 1

        else:
            temp_iter = self.text_buffer.get_iter_at_mark(self.text_buffer.get_insert())
            line_number = temp_iter.get_line()
            start_iter = self.text_buffer.get_iter_at_line(line_number)
            self.text_buffer.insert(start_iter, "- ")

    def add_heading(self, heading_size):
        # Get iters for start and end of line at cursor
        temp_iter = self.text_buffer.get_iter_at_mark(self.text_buffer.get_insert())
        line_number = temp_iter.get_line()
        start_iter = self.text_buffer.get_iter_at_line(line_number)
        end_iter = self.text_buffer.get_iter_at_line(line_number)
        end_iter.forward_to_line_end()

        # Get the text on the current line and check if there is already a heading
        text = self.text_buffer.get_text(start_iter, end_iter, True)

        if len(text) == 0:
            # This line is empty, add the #'s
            text = ("#") * heading_size + " "
        
        elif text.lstrip()[0] == "#":
            # This line is already a heading. Remove #'s and replace with new #'s
            # Issue, this uses lstrip() to remove whitespace, which user may wish to preserve
            text_without_heading = "".join(re.split("^#+", text)).lstrip()
            text = ("#" * heading_size) + " " + text_without_heading
        else:
            # This line doesn't already have a heading, simple prepend #'s
            text = ("#" * heading_size) + " " + text

        # Replace text with new heading character(s)
        self.text_buffer.delete(start_iter, end_iter)
        self.text_buffer.insert(start_iter, text)

    def on_menuitem_heading_1_activate(self, widget):
        self.add_heading(1)

    def on_menuitem_heading_2_activate(self, widget):
        self.add_heading(2)

    def on_menuitem_heading_3_activate(self, widget):
        self.add_heading(3)

    def on_menuitem_heading_4_activate(self, widget):
        self.add_heading(4)

    def on_menuitem_horizonatal_rule_activate(self, widget):
        if not self.text_buffer.get_has_selection():
            self.text_buffer.insert_at_cursor("\n***\n")
        else:  # Turn selection bold
            selection_bounds = self.text_buffer.get_selection_bounds()
            markR = self.text_buffer.create_mark(None, selection_bounds[1], False)
            self.text_buffer.insert(self.text_buffer.get_iter_at_mark(markR), "\n***\n")

    def on_menuitem_timestamp_activate(self, widget):
        self.insert_timestamp(self)

    def on_toolbutton_timestamp_clicked(self, widget):
        self.insert_timestamp(self)

    def insert_timestamp(self, widget):
        text = datetime.datetime.now().strftime("%A, %d. %B %Y %I:%M%p") + " "
        self.text_buffer.insert_at_cursor(text + "\n")
        self.text_view.grab_focus()

    def on_menuitem_image_activate(self, widget):
        self.insert_image(self)

    def on_toolbutton_image_clicked(self, widget):
        self.insert_image(self)

    def on_menuitem_table_activate(self, widget):
        self.insert_table(self)

    def insert_table(self, widget):
        self.insert_window_table = Gtk.Window()
        self.insert_window_table.set_title("Insert Table")
        self.insert_window_table.set_resizable(True)
        self.insert_window_table.set_border_width(6)
        self.insert_window_table.set_default_size(300, 250)
        self.insert_window_table.set_position(Gtk.WindowPosition.CENTER)
        vbox = Gtk.VBox()
        label_n_rows = Gtk.Label("Number of Rows:")
        self.entry_n_rows = Gtk.Entry()
        label_n_columns = Gtk.Label("Number of Columns")
        self.entry_n_columns = Gtk.Entry()
        vbox.pack_start(label_n_rows, self, False, False)
        vbox.pack_start(self.entry_n_rows, self, False, False)
        vbox.pack_start(label_n_columns, self, False, False)
        vbox.pack_start(self.entry_n_columns, self, False, False)
        button = Gtk.Button("Insert Table")
        vbox.pack_end(button, self, False, False)
        self.insert_window_table.add(vbox)
        self.insert_window_table.show_all()
        button.connect("clicked", self.insert_table_cmd, self.insert_window_table)
    
    def insert_table_cmd(self, widget, window):
        # if self.entry_url_i.get_text():
        n_rows = self.entry_n_rows.get_text()
        n_columns = self.entry_n_columns.get_text()

        if n_rows and n_columns:
            try:
                n_rows = int(n_rows)
            except:
                return
            try:
                n_columns = int(n_columns)
            except:
                return
                
            if n_rows > 0 and n_columns > 0:
                table_str = ""
                line = ("|  "  * n_columns) + "|"
                header_line = ("|--" * n_columns) + "|"

                table_str = line + "\n" + header_line + "\n"
                if n_rows > 1:
                    n_rows -= 1
                    while n_rows > 0:                     
                        table_str += line + "\n"
                        n_rows -= 1

                self.text_buffer.insert_at_cursor(table_str)
        self.insert_window_table.hide()

    def insert_image(self, widget):
        self.insert_window_image = Gtk.Window()
        self.insert_window_image.set_title("Insert Image")
        self.insert_window_image.set_resizable(True)
        self.insert_window_image.set_border_width(6)
        self.insert_window_image.set_default_size(300, 250)
        self.insert_window_image.set_position(Gtk.WindowPosition.CENTER)
        vbox = Gtk.VBox()
        label_alt_text = Gtk.Label("Alt Text:")
        self.entry_alt_text_i = Gtk.Entry()
        label_title = Gtk.Label("Title:")
        self.entry_title_i = Gtk.Entry()
        label_url = Gtk.Label("Path/Url:")
        self.entry_url_i = Gtk.Entry()
        vbox.pack_start(label_alt_text, self, False, False)
        vbox.pack_start(self.entry_alt_text_i, self, False, False)
        vbox.pack_start(label_title, self, False, False)
        vbox.pack_start(self.entry_title_i, self, False, False)
        vbox.pack_start(label_url, self, False, False)
        self.hbox_url = Gtk.HBox()
        self.hbox_url.pack_start(self.entry_url_i, self, True, False)
        self.path_file_button = Gtk.FileChooserButton(title= "Select an image")
        self.path_file_button.connect("file-set", self.file_chooser_button_clicked)
        self.hbox_url.pack_start(self.path_file_button, self, False, False)
        vbox.pack_start(self.hbox_url, self, False, False)
        button = Gtk.Button("Insert Image")
        vbox.pack_end(button, self, False, False)
        self.insert_window_image.add(vbox)
        self.insert_window_image.show_all()
        button.connect("clicked", self.insert_image_cmd, self.insert_window_image)

    def file_chooser_button_clicked(self, widget):
        filePath = widget.get_filename()
        self.entry_url_i.set_text(filePath)

    def insert_image_cmd(self, widget, window):
        if self.entry_url_i.get_text():
            if self.entry_title_i.get_text():
                if self.entry_alt_text_i.get_text():  # Fill alt_text with a space ( > 1 char required)
                    link = "![" + self.entry_alt_text_i.get_text() + "](" + self.entry_url_i.get_text()
                    link += '  "' + self.entry_title_i.get_text() + '")'
                    self.text_buffer.insert_at_cursor(link)
                else:
                    link = "![ ](" + self.entry_url_i.get_text()
                    link += '  "' + self.entry_title_i.get_text() + '")'
                    self.text_buffer.insert_at_cursor(link)
            else:
                link = "![" + self.entry_alt_text_i.get_text() + "](" + self.entry_url_i.get_text() + ") "
                self.text_buffer.insert_at_cursor(link)
        else:
            pass
        self.insert_window_image.hide()

    def on_menuitem_link_activate(self, widget):
        self.insert_link(self)

    def on_toolbutton_link_clicked(self, widget):
        self.insert_link(self)

    def insert_link(self, widget):
        self.insert_window_link = Gtk.Window()
        self.insert_window_link.set_title("Insert Link")
        self.insert_window_link.set_resizable(True)
        self.insert_window_link.set_border_width(6)
        self.insert_window_link.set_default_size(350, 250)
        self.insert_window_link.set_position(Gtk.WindowPosition.CENTER)
        vbox = Gtk.VBox()
        label_alt_text = Gtk.Label("Alt Text:")
        self.entry_alt_text = Gtk.Entry()
        label_url = Gtk.Label("Url:")
        self.entry_url = Gtk.Entry()
        vbox.pack_start(label_alt_text, self, False, False)
        vbox.pack_start(self.entry_alt_text, self, False, False)
        vbox.pack_start(label_url, self, False, False)
        vbox.pack_start(self.entry_url, self, False, False)
        button = Gtk.Button("Insert Link")
        vbox.pack_end(button, self, False, False)

        # Use highligted text as the default "alt text"
        if self.text_buffer.get_has_selection():
            start, end = self.text_buffer.get_selection_bounds()
            text = self.text_buffer.get_text(start, end, True)
            self.entry_alt_text.set_text(text)

        self.insert_window_link.add(vbox)
        self.insert_window_link.show_all()
        button.connect("clicked", self.insert_link_cmd, self.insert_window_link)

    def insert_link_cmd(self, widget, window):
        if self.entry_url.get_text():
            link = "[" + self.entry_alt_text.get_text() + "](" + self.entry_url.get_text() + ") "
            # Delete highlighted text before inserting the link
            if self.text_buffer.get_has_selection():
                start, end = self.text_buffer.get_selection_bounds()
                self.text_buffer.delete(start, end)
            self.text_buffer.insert_at_cursor(link)
        else:
            pass
        self.insert_window_link.hide()


    # Styles
    def update_style(self, widget):
        self.default_html_start = '<!doctype HTML><html><head><meta charset="utf-8"><title>Made with Remarkable!</title><link rel="stylesheet" href="' + self.media_path + 'highlightjs.default.min.css">'
        self.default_html_start += "<style type='text/css'>" + styles.get() + "</style>"
        self.default_html_start += "</head><body>"
        for document in self.documents:
            document.preview_dirty = True

    def on_menuitem_dark_activate(self, widget):
        styles.set(styles.dark)
        self.update_style(self)
        self.update_live_preview(self)
        self.remarkable_settings['style'] = "dark"
        self.write_settings()

    def on_menuitem_foghorn_activate(self, widget):
        styles.set(styles.foghorn)
        self.update_style(self)
        self.update_live_preview(self)
        self.remarkable_settings['style'] = "foghorn"
        self.write_settings()

    def on_menuitem_github_activate(self, widget):
        styles.set(styles.github)
        self.update_style(self)
        self.update_live_preview(self)
        self.remarkable_settings['style'] = "github"
        self.write_settings()

    def on_menuitem_handwritten_activate(self, widget):
        styles.set(styles.handwriting_css)
        self.update_style(self)
        self.update_live_preview(self)
        self.remarkable_settings['style'] = "handwriting_css"
        self.write_settings()

    def on_menuitem_markdown_activate(self, widget):
        styles.set(styles.markdown)
        self.update_style(self)
        self.update_live_preview(self)
        self.remarkable_settings['style'] = "markdown"
        self.write_settings()

    def on_menuitem_metro_vibes_activate(self, widget):
        styles.set(styles.metro_vibes)
        self.update_style(self)
        self.update_live_preview(self)
        self.remarkable_settings['style'] = "metro_vibes"
        self.write_settings()

    def on_menuitem_metro_vibes_dark_activate(self, widget):
        styles.set(styles.metro_vibes_dark)
        self.update_style(self)
        self.update_live_preview(self)
        self.remarkable_settings['style'] = "metro_vibes_dark"
        self.write_settings()


    def on_menuitem_modern_activate(self, widget):
        styles.set(styles.modern_css)
        self.update_style(self)
        self.update_live_preview(self)
        self.remarkable_settings['style'] = "modern_css"
        self.write_settings()

    def on_menuitem_screen_activate(self, widget):
        styles.set(styles.screen)
        self.update_style(self)
        self.update_live_preview(self)
        self.remarkable_settings['style'] = "screen"
        self.write_settings()
    
    def on_menuitem_solarized_dark_activate(self, widget):
        styles.set(styles.solarized_dark)
        self.update_style(self)
        self.update_live_preview(self)
        self.remarkable_settings['style'] = "solarized_dark"
        self.write_settings()

    def on_menuitem_solarized_light_activate(self, widget):
        styles.set(styles.solarized_light)
        self.update_style(self)
        self.update_live_preview(self)
        self.remarkable_settings['style'] = "solarized_light"
        self.write_settings()

    # Custom CSS
    def on_menuitem_custom_activate(self, widget):
        self.custom_window = Gtk.Window()
        self.custom_window.set_default_size(640, 480)
        self.custom_window.set_position(Gtk.WindowPosition.CENTER)
        self.custom_window.set_title("Custom CSS")

        self.custom_vbox = Gtk.VBox()
        self.custom_scroller = Gtk.ScrolledWindow()
        self.custom_button = Gtk.Button("Apply")
        self.custom_vbox.pack_end(self.custom_button, False, False, 0)
        self.custom_text_view = Gtk.TextView()
        self.custom_text_buffer = Gtk.TextBuffer()
        self.custom_text_buffer.set_text(self.custom_css)
        self.custom_text_view.set_buffer(self.custom_text_buffer)
        self.custom_scroller.add(self.custom_text_view)
        self.custom_vbox.pack_start(self.custom_scroller, True, True, 0)
        self.custom_window.add(self.custom_vbox)
        self.custom_window.show_all()
        self.custom_button.connect("clicked", self.apply_custom_css, self.custom_window, self.custom_text_buffer)

    def apply_custom_css(self, widget, window, tb):
        start, end = tb.get_bounds()
        self.custom_css = tb.get_text(start, end, False).replace("'", '"')
        styles.set(self.custom_css)
        self.remarkable_settings['css'] = styles.get()
        window.hide()
        self.update_style(self)
        self.update_live_preview(self)
        self.remarkable_settings['style'] = "custom"
        self.write_settings()
    ## End Custom CSS

    def on_menuitem_github_page_activate(self, widget):
        webbrowser.open_new_tab("https://github.com/jamiemcg/remarkable")
    
    def on_menuitem_reportbug_activate(self, widget):
        webbrowser.open_new_tab("https://github.com/jamiemcg/remarkable/issues")

    def on_menuitem_about_activate(self, widget):
        self.AboutDialog.show(self)

    def on_menuitem_markdown_tutorial_activate(self, widget):
        self.open_path(self.media_path + "MarkdownTutorial.md")

    def on_menuitem_homepage_activate(self, widget):
        webbrowser.open_new_tab("http://remarkableapp.github.io")

    def on_menuitem_donate_activate(self, widget):
        webbrowser.open_new_tab("http://remarkableapp.github.io/linux/donate")
 
    # Have disabled the check for updates function and also removed this choice from the About menu

    # def on_menuitem_check_for_updates_activate(self, widget):
    #     _thread.start_new_thread(self.check_for_updates, (True,))

    # def check_for_updates(self, show = False):
    #     try:
    #         update_check = urlopen("http://remarkableapp.github.io/latest")
    #         latest_version = float(update_check.readline())
    #         if app_version < latest_version:
    #             print("There is a new version avaiable")
    #             subprocess.Popen(['notify-send', "Remarkable: A new version of this app is avaiable"])
    #             update_check = urlopen("http://remarkableapp.github.io/change_log")
    #             md = update_check.read()
    #             html = markdown.markdown(md)
    #             if show:
    #                 webbrowser.open_new_tab("http://remarkableapp.github.io")
    #         else:
    #             if show:
    #                 subprocess.Popen(['notify-send', "Remarkable: You already have the latest version of this app available"])
    #                 print("You have the latest version of this app available")
    #     except:
    #         print("Warning: Remarkable could not connect to the internet to check for updates")

    def on_text_view_changed(self, widget):
        # Kept for compatibility with older UI signal files; document buffers use
        # _document_changed so inactive tabs do not render previews.
        self._document_changed(self.active_document)

    """
        GtkTextView simply does not seem to handle visual word
        movements correctly in bi-directional move.
        This is a hack for going the opposite of logical order
        in case RTL mode was selected in the editor.
        It's not perfect, but at least for people who are mostly
        working in RTL mode the cursor will behave as expected
        more frequently.

        The inherent bug here, of course, is that if there
        is an English paragraph in an RTL document, the cursor
        will go backwards on that specific paragraph.
        This might be fixed if we look at the current
        paragraph and infer how to act based on its type.
        But I didn't bother for now, as this, admittedly,
        is a double edge case: 1) RTL users; and 2) Having
        English paragraphs and caring about Ctrl+Arrows behavior
        in them to the point where it gets irritating.

        In short, this is a quick, but useful, hack.
    """
    def cursor_ctrl_arrow_rtl_fix(self, widget, event):
        if event.keyval in [Gdk.KEY_Left, Gdk.KEY_Right]:
            if event.state & Gdk.ModifierType.CONTROL_MASK:
                is_rtl = self.remarkable_settings['rtl']

                dirs = {
                    Gdk.KEY_Left: is_rtl and 1 or -1,
                    Gdk.KEY_Right: is_rtl and -1 or 1,
                }

                widget.emit('move-cursor',
                            Gtk.MovementStep.WORDS,
                            dirs[event.keyval],
                            event.state & Gdk.ModifierType.SHIFT_MASK != 0)

                return True

        return False

    """
        Update the text in the status bar. Displays the number of lines,
        words and characters. This approach is possible inefficient.
    """
    def update_status_bar(self, widget):
        self.statusbar.pop(self.context_id)
        lines = self.text_buffer.get_line_count()
        chars = self.text_buffer.get_char_count()
        words = self.text_buffer.get_text(self.text_buffer.get_start_iter(), self.text_buffer.get_end_iter(), False).split()
        word_count = 0
        word_exceptions = ["#", "##", "###", "####", "#####", "######", "*", "**", "-", "+", "_", "/", "\\", "/", ":",
                           ";", "@", "'", "~", "(", ")", "[", "]", "{", "}", "((", "))", "+-", "-+", "/=", ".", "|",
                           "!", "!!", "!!!", "$", "", "%", "^", "&"]  # Exclude these from word count
        for w in words:
            if w not in word_exceptions:
                if not re.match('^[0-9]{1,3}$', w):
                    word_count += 1
        self.status_message = "Lines: " + str(lines) + ", " + "Words: " + str(word_count) + ", Characters: " + str(chars)
        self.statusbar.push(self.context_id, self.status_message)

    def update_live_preview(self, widget):
        document = self.active_document
        text = document.text_buffer.get_text(
            document.text_buffer.get_start_iter(), document.text_buffer.get_end_iter(), False)
        document.render_generation += 1
        generation = document.render_generation
        if is_full_html_document(text):
            # Complete HTML is rendered directly. The position-aware injection
            # pass alters only body start tags and preserves head/CSS/script text.
            html = annotate_html_document(text, generation)
        else:
            render_source = markdown_render_source(text)
            try:
                html_middle = markdown.markdown(
                    render_source, extensions=self.default_extensions)
            except Exception as error:
                logger.warning("Preview rendering with full extensions failed: %s", error)
                try:
                    html_middle = markdown.markdown(
                        render_source, extensions=self.safe_extensions)
                except Exception as fallback_error:
                    logger.warning("Preview rendering with safe extensions failed: %s", fallback_error)
                    html_middle = markdown.markdown(render_source)
            html_middle = annotate_markdown_html(html_middle, text, generation)
            html_start = self.default_html_start.replace(
                "<html", '<html data-remarkable-generation="{}"'.format(generation), 1)
            html = html_start + html_middle + self.default_html_end
        document.preview_ready = False
        document.preview_dirty = False
        document.pending_source_line = self._top_visible_source_line(document)

        # Update the display, supporting relative paths to local images.
        document.live_preview.load_html(
            html, "file://{}".format(os.path.abspath(document.name)))

    """
        This function suppresses the messages from the WebKit (live preview) console
    """
    def _javascript_console_message(self, view, message, line, sourceid):
        return True


    """
        This function deletes any temporary files that were created during execution
    """
    def clean_up(self):
        i = len(self.temp_file_list) - 1
        while i >= 0:
            os.remove(self.temp_file_list[0].name)
            del self.temp_file_list[0]
            i -= 1

    def set_file_chooser_path(self, chooser):
        chooser.set_current_folder(os.path.dirname(self.name))
