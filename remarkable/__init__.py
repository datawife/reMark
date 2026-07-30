# -*- Mode: Python; coding: utf-8; indent-tabs-mode: nil; tab-width: 4 -*-
"""Remarkable GTK application entry point."""

import optparse
import sys
from locale import gettext as _

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gio, Gtk

from remarkable import RemarkableWindow
from remarkable_lib import get_version, set_up_logging


def parse_options(arguments=None):
    """Parse Remarkable options while leaving document paths for Gtk.Application."""
    parser = optparse.OptionParser(version="%%prog %s" % get_version())
    parser.add_option("-v", "--verbose", action="count", dest="verbose",
                      help=_("Show debug messages (-vv debugs remarkable_lib also)"))
    options, paths = parser.parse_args(arguments)
    set_up_logging(options)
    return paths


class RemarkableApplication(Gtk.Application):
    """Single-instance application which forwards files through GApplication."""

    def __init__(self):
        super().__init__(application_id="io.github.remarkableapp.Remarkable",
                         flags=Gio.ApplicationFlags.HANDLES_OPEN)
        self.window = None

    def _ensure_window(self):
        if self.window is None:
            self.window = RemarkableWindow.RemarkableWindow()
            self.window.set_application(self)
            self.window.connect("destroy", self._window_destroyed)
            self.window.show_all()
            self.window.check_settings()
        return self.window

    def _window_destroyed(self, window):
        self.window = None

    def do_activate(self):
        self._ensure_window().present()

    def do_open(self, files, count, hint):
        window = self._ensure_window()
        window.open_paths([item.get_path() for item in files if item.get_path()])
        window.present()


def main():
    paths = parse_options()
    application = RemarkableApplication()
    arguments = [sys.argv[0]] + paths
    raise SystemExit(application.run(arguments))
