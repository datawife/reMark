"""Safe XDG settings and recent-file persistence for Remarkable."""

import ast
import json
import os
from pathlib import Path

DEFAULT_SETTINGS = {
    "css": "",
    "font": "Sans 10",
    "line-numbers": True,
    "live-preview": True,
    "nightmode": False,
    "statusbar": True,
    "style": "github",
    "toolbar": True,
    "vertical": False,
    "word-wrap": True,
    "zoom-level": 1,
    "editor-zoom": 1.0,
    "rtl": False,
    "recent-files": [],
}


def normalize_path(path):
    """Return a normalized absolute path, resolving symlinks where possible."""
    return os.path.realpath(os.path.abspath(os.path.expanduser(os.fspath(path))))


class SettingsStore:
    """JSON settings stored below XDG_CONFIG_HOME, with legacy migration."""

    def __init__(self, config_home=None, legacy_path=None):
        root = config_home or os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
        self.path = Path(root) / "remarkable" / "settings.json"
        self.legacy_path = Path(legacy_path or Path.home() / ".remarkable" / "remarkable.settings")
        self.data = dict(DEFAULT_SETTINGS)

    def load(self):
        loaded = {}
        migrated = False
        rewrite = False
        if self.path.is_file():
            try:
                with self.path.open(encoding="utf-8") as stream:
                    value = json.load(stream)
                if isinstance(value, dict):
                    loaded = value
                else:
                    rewrite = True
            except (OSError, ValueError, TypeError):
                loaded = {}
                rewrite = True
        elif self.legacy_path.is_file():
            try:
                with self.legacy_path.open(encoding="utf-8") as stream:
                    value = ast.literal_eval(stream.read())
                if isinstance(value, dict):
                    loaded = value
                    migrated = True
            except (OSError, ValueError, SyntaxError, TypeError):
                loaded = {}

        self.data = dict(DEFAULT_SETTINGS)
        self.data.update(loaded)
        self.data["recent-files"] = self._clean_recent(self.data.get("recent-files", []))
        if migrated or rewrite or not self.path.exists():
            self.save()
        return self.data

    @staticmethod
    def _clean_recent(paths):
        result = []
        if not isinstance(paths, list):
            return result
        for path in paths:
            if not isinstance(path, str):
                continue
            normalized = normalize_path(path)
            if normalized not in result:
                result.append(normalized)
            if len(result) == 10:
                break
        return result

    def save(self):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(self.data, stream, indent=2, sort_keys=True)
            stream.write("\n")
        os.replace(temporary, self.path)

    @property
    def recent_files(self):
        return self.data["recent-files"]

    def add_recent(self, path):
        path = normalize_path(path)
        self.data["recent-files"] = [path] + [item for item in self.recent_files if item != path]
        del self.data["recent-files"][10:]
        self.save()

    def remove_recent(self, path):
        path = normalize_path(path)
        self.data["recent-files"] = [item for item in self.recent_files if item != path]
        self.save()

    def clear_recent(self):
        self.data["recent-files"] = []
        self.save()
